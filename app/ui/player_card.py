"""播放器卡片：封面、曲目信息、进度条与播放控制。"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..theme import Palette
from .icons import pause_icon, play_icon, stop_icon
from .widgets import Card, CoverArt, SeekSlider, StatusPill, VolumeControl, hbox, label, vbox


def _format_time(seconds: float) -> str:
    seconds = max(0, int(seconds or 0))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


class PlayerCard(Card):
    """主播放器卡片。对外只暴露信号与 set_* 方法。"""

    playPauseClicked = Signal()
    stopClicked = Signal()
    seekRequested = Signal(float)  # 秒
    volumeChanged = Signal(int)
    muteToggled = Signal(bool)

    def __init__(self, parent=None):
        super().__init__("Card", parent)
        self._duration = 0.0
        self._position = 0.0
        self._dragging = False
        self._state = "IDLE"

        self.cover = CoverArt(132)

        self.title_label = label("等待手机推送音乐…", "SongTitle")
        self.title_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.title_label.setWordWrap(False)
        self.artist_label = label("在手机音乐 App 里选择本设备即可开始播放", "SongArtist")
        self.artist_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.status_pill = StatusPill("等待投送", "idle")
        self.source_label = label("", "Faint")
        self.source_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(10)
        title_row.addWidget(self.title_label, 1)
        title_row.addWidget(self.status_pill, 0, Qt.AlignmentFlag.AlignTop)

        title_box = vbox(
            title_row,
            self.artist_label,
            self.source_label,
            spacing=4,
        )

        self.seek = SeekSlider()
        self.time_current = label("00:00", "Faint")
        self.time_current.setFixedWidth(40)
        self.time_current.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.time_total = label("00:00", "Faint")
        self.time_total.setFixedWidth(40)

        self.play_button = QPushButton()
        self.play_button.setObjectName("RoundPlayButton")
        self.play_button.setFixedSize(60, 60)
        self.play_button.setIconSize(QSize(26, 26))
        self.play_button.setIcon(play_icon(Palette.text_faint, 64))
        self.play_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_button.setToolTip("播放 / 暂停")
        self.play_button.clicked.connect(self.playPauseClicked)

        self.stop_button = QPushButton()
        self.stop_button.setObjectName("IconButton")
        self.stop_button.setFixedSize(40, 40)
        self.stop_button.setIconSize(QSize(18, 18))
        self.stop_button.setIcon(stop_icon(Palette.text_dim, 64))
        self.stop_button.setToolTip("停止")
        self.stop_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_button.clicked.connect(self.stopClicked)

        self.volume = VolumeControl()
        self.volume.volumeChanged.connect(self.volumeChanged)
        self.volume.muteToggled.connect(self.muteToggled)

        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(10)
        controls.addStretch(1)
        controls.addWidget(self.stop_button, 0, Qt.AlignmentFlag.AlignVCenter)
        controls.addWidget(self.play_button, 0, Qt.AlignmentFlag.AlignVCenter)
        controls.addSpacing(40)  # 让播放按钮视觉居中
        controls.addStretch(1)
        controls.addWidget(self.volume, 0, Qt.AlignmentFlag.AlignVCenter)

        self.seek_block = QHBoxLayout()
        self.seek_block.setContentsMargins(0, 0, 0, 0)
        self.seek_block.setSpacing(10)
        self.seek_block.addWidget(self.time_current)
        self.seek_block.addWidget(self.seek, 1)
        self.seek_block.addWidget(self.time_total)

        info_col = vbox(
            self.seek_block,
            controls,
            spacing=14,
        )
        info_col.setContentsMargins(4, 8, 0, 0)

        top = hbox(self.cover, title_box, spacing=18)
        top.setAlignment(Qt.AlignmentFlag.AlignTop)
        root = vbox(top, info_col, spacing=18)
        root.setContentsMargins(22, 22, 22, 20)
        self.setLayout(root)

        self.seek.valueChanged.connect(self._on_slider_value)
        self.seek.userDragStarted.connect(self._on_drag_start)
        self.seek.userDragEnded.connect(self._on_drag_end)
        self.seek.seekRequested.connect(self._on_seek_commit)

    def stop_button_spacer(self) -> QWidget:
        """占位，使播放/停止按钮组居中。"""
        spacer = QWidget()
        spacer.setFixedSize(40, 40)
        return spacer

    # -- 外部更新 ----------------------------------------------------------
    def set_track(self, title: str, artist: str, album: str = "", source: str = "") -> None:
        self.title_label.setText(title or "等待手机推送音乐…")
        secondary = " · ".join(part for part in (artist, album) if part)
        self.artist_label.setText(secondary or "在手机音乐 App 里选择本设备即可开始播放")
        self.source_label.setText(source)

    def set_state(self, state: str, error_text: str = "") -> None:
        """state: IDLE / CONNECTING / PLAYING / PAUSED / STOPPED / ERROR"""
        if state == self._state and error_text == getattr(self, "_last_error", ""):
            return
        self._state = state
        self._last_error = error_text
        mapping = {
            "IDLE": ("等待投送", "idle"),
            "CONNECTING": ("连接中…", "idle"),
            "PLAYING": ("正在播放", "playing"),
            "PAUSED": ("已暂停", "paused"),
            "STOPPED": ("已停止", "idle"),
            "ERROR": ("播放出错", "error"),
        }
        text, pill = mapping.get(state, ("", "idle"))
        self.status_pill.set_status(text, pill)

        if state == "PLAYING":
            self.play_button.setIcon(pause_icon("#ffffff", 64))
            self.play_button.setEnabled(True)
            self.play_button.setToolTip("暂停")
        elif state == "PAUSED":
            self.play_button.setIcon(play_icon("#ffffff", 64))
            self.play_button.setEnabled(True)
            self.play_button.setToolTip("继续播放")
        elif state == "STOPPED":
            self.play_button.setIcon(play_icon(Palette.text_dim, 64))
            self.play_button.setEnabled(True)
            self.play_button.setToolTip("播放")
        else:
            self.play_button.setIcon(play_icon(Palette.text_faint, 64))
            self.play_button.setEnabled(state not in ("IDLE", "ERROR"))
            self.play_button.setToolTip("播放 / 暂停")
        self.stop_button.setEnabled(state in ("PLAYING", "PAUSED", "CONNECTING"))

    def set_times(self, position: float, duration: float) -> None:
        self._position = max(0.0, float(position or 0))
        self._duration = max(0.0, float(duration or 0))
        if not self._dragging:
            self._refresh_slider()
        self.time_current.setText(_format_time(self._position))
        self.time_total.setText(_format_time(self._duration))

    def set_volume(self, volume: int, muted: bool) -> None:
        self.volume.set_volume(volume, muted)

    def show_cover(self, image) -> None:
        self.cover.set_image(image)

    # -- 内部 --------------------------------------------------------------
    def _refresh_slider(self) -> None:
        if self._duration > 0.05:
            ratio = max(0.0, min(1.0, self._position / self._duration))
            self.seek.blockSignals(True)
            self.seek.setValue(int(round(ratio * self.seek.maximum())))
            self.seek.blockSignals(False)
        else:
            self.seek.blockSignals(True)
            self.seek.setValue(0)
            self.seek.blockSignals(False)

    def _on_slider_value(self, value: int) -> None:
        if self._dragging and self._duration > 0.05:
            seconds = value / self.seek.maximum() * self._duration
            self.time_current.setText(_format_time(seconds))

    def _on_drag_start(self) -> None:
        self._dragging = True

    def _on_drag_end(self) -> None:
        self._dragging = False

    def _on_seek_commit(self, value: int) -> None:
        self._dragging = False
        if self._duration > 0.05:
            self._position = value / self.seek.maximum() * self._duration
            self.time_current.setText(_format_time(self._position))
            self.seekRequested.emit(self._position)
