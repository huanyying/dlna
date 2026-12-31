"""Qt 播放后端：把引擎调用转发到界面线程，驱动 QMediaPlayer。"""
from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Qt, QUrl, Signal, Slot
from PySide6.QtMultimedia import QAudioOutput, QMediaMetaData, QMediaPlayer

log = logging.getLogger(__name__)


def _meta_text(meta: QMediaMetaData, *keys) -> str:
    for key in keys:
        try:
            value = meta.value(key)
        except Exception:
            value = None
        if value:
            text = str(value).strip()
            if text:
                return text
    return ""


class QtPlaybackBackend(QObject):
    """QMediaPlayer 封装。所有公开方法均可从任意线程调用：

    方法只发出 Qt 信号，实际播放器操作在界面线程执行（队列连接）。
    """

    _open_requested = Signal(str, bool)
    _play_requested = Signal()
    _pause_requested = Signal()
    _stop_requested = Signal()
    _seek_requested = Signal(float)
    _volume_requested = Signal(int)
    _mute_requested = Signal(bool)
    # 回传给上层（界面线程内直接连接）
    cover_changed = Signal(object)  # QImage | None
    metadata_changed = Signal(str, str, str)  # title, artist, album

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        # 默认 50% 音量，与 UPnP 状态一致
        self.audio.setVolume(0.5)

        # 公开方法可能从 HTTP/SSDP 线程调用，显式使用队列连接把它送到界面线程
        queued = Qt.ConnectionType.QueuedConnection
        self._open_requested.connect(self._do_open, queued)
        self._play_requested.connect(self._do_play, queued)
        self._pause_requested.connect(self._do_pause, queued)
        self._stop_requested.connect(self._do_stop, queued)
        self._seek_requested.connect(self._do_seek, queued)
        self._volume_requested.connect(self._do_volume, queued)
        self._mute_requested.connect(self._do_mute, queued)

        self.player.playbackStateChanged.connect(self._on_playback_state)
        self.player.mediaStatusChanged.connect(self._on_media_status)
        self.player.errorOccurred.connect(self._on_error)
        self.player.positionChanged.connect(self._on_position)
        self.player.durationChanged.connect(self._on_duration)
        self.player.metaDataChanged.connect(self._on_metadata_changed)

        device = self.audio.device()
        log.info("音频输出设备: %s", device.description() if device else "无")

    # -- 来自引擎（任意线程） ---------------------------------------------
    def open(self, url: str, autoplay: bool = False) -> None:
        self._open_requested.emit(url, autoplay)

    def play(self) -> None:
        self._play_requested.emit()

    def pause(self) -> None:
        self._pause_requested.emit()

    def stop(self) -> None:
        self._stop_requested.emit()

    def seek(self, position: float) -> None:
        self._seek_requested.emit(float(position))

    def set_volume(self, volume: int) -> None:
        self._volume_requested.emit(int(volume))

    def set_mute(self, mute: bool) -> None:
        self._mute_requested.emit(bool(mute))

    def set_next(self, url: str) -> None:
        pass  # 下一首由引擎在曲终时打开

    def shutdown(self) -> None:
        self._stop_requested.emit()
        self.player.stop()
        self.player.setSource(QUrl())
        self.audio.setVolume(0.0)

    # -- 界面线程槽函数 ----------------------------------------------------
    @Slot(str, bool)
    def _do_open(self, url: str, autoplay: bool) -> None:
        logging.getLogger(__name__).info("打开媒体: %s", url)
        self.player.setSource(QUrl())
        self.player.setSource(QUrl(url))
        if autoplay:
            self.player.play()

    @Slot()
    def _do_play(self) -> None:
        self.player.play()

    @Slot()
    def _do_pause(self) -> None:
        self.player.pause()

    @Slot()
    def _do_stop(self) -> None:
        self.player.stop()

    @Slot(float)
    def _do_seek(self, seconds: float) -> None:
        self.player.setPosition(max(0, int(seconds * 1000)))

    @Slot(int)
    def _do_volume(self, volume: int) -> None:
        self.audio.setVolume(max(0, min(100, volume)) / 100.0)

    @Slot(bool)
    def _do_mute(self, mute: bool) -> None:
        self.audio.setMuted(bool(mute))

    # -- QMediaPlayer 信号 -------------------------------------------------
    def _on_playback_state(self, state) -> None:
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self.engine.on_backend_state("PLAYING")
        elif state == QMediaPlayer.PlaybackState.PausedState:
            self.engine.on_backend_state("PAUSED_PLAYBACK")
        elif state == QMediaPlayer.PlaybackState.StoppedState:
            # 自然播放结束由 mediaStatusChanged 处理，避免与自动下一首竞争
            if self.player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia:
                return
            self.engine.on_backend_state("STOPPED")

    def _on_media_status(self, status) -> None:
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.engine.on_end_of_media()
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            error = self.player.errorString() or "无法打开媒体"
            self.engine.on_backend_error(error)
        elif status == QMediaPlayer.MediaStatus.LoadedMedia:
            self._emit_metadata()

    def _on_error(self, error, message: str = "") -> None:
        if error == QMediaPlayer.Error.NoError:
            return
        self.engine.on_backend_error(message or self.player.errorString() or "播放出错")

    def _on_position(self, position_ms: int) -> None:
        duration = self.player.duration() / 1000.0 if self.player.duration() > 0 else None
        self.engine.on_backend_position(position_ms / 1000.0, duration)

    def _on_duration(self, duration_ms: int) -> None:
        if duration_ms > 0:
            self.engine.on_backend_duration(duration_ms / 1000.0)

    def _on_metadata_changed(self) -> None:
        self._emit_metadata()

    def _emit_metadata(self) -> None:
        meta = self.player.metaData()
        title = _meta_text(meta, QMediaMetaData.Key.Title)
        keys = [
            getattr(QMediaMetaData.Key, name)
            for name in ("AlbumArtist", "ContributingArtist", "LeadPerformer", "Author")
            if hasattr(QMediaMetaData.Key, name)
        ]
        artist = _meta_text(meta, *keys)
        album = _meta_text(meta, QMediaMetaData.Key.AlbumTitle)
        if title or artist or album:
            self.engine.on_backend_metadata(title, artist, album)
            self.metadata_changed.emit(title, artist, album)
        image = None
        for key_name in ("CoverArtImage", "ThumbnailImage"):
            key = getattr(QMediaMetaData.Key, key_name, None)
            if key is None:
                continue
            try:
                value = meta.value(key)
            except Exception:
                value = None
            if value is not None and hasattr(value, "isNull") and not value.isNull():
                image = value
                break
        if image is not None:
            self.cover_changed.emit(image)
