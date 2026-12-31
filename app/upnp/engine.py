"""播放引擎：把 UPnP 请求翻译成后端播放动作，并维护渲染器状态。"""
from __future__ import annotations

import logging
import threading
import time
import urllib.parse
from typing import Any, Protocol

from .constants import SINK_PROTOCOL_INFO
from .didl import MediaMetadata, guess_mime, parse_didl
from .state import (
    NO_MEDIA_PRESENT,
    PAUSED_PLAYBACK,
    PLAYING,
    STOPPED,
    TRANSITIONING,
    RendererState,
    fmt_time,
    parse_time,
)

log = logging.getLogger(__name__)

# UPnP AVTransport / RenderingControl 错误码
ERR_INVALID_ACTION = 401
ERR_INVALID_ARGS = 402
ERR_ACTION_FAILED = 501
ERR_TRANSITION_NOT_AVAILABLE = 701
ERR_NO_CONTENTS = 702
ERR_READ_ERROR = 704
ERR_SEEK_MODE_NOT_SUPPORTED = 710
ERR_ILLEGAL_SEEK_TARGET = 711


class UpnpError(Exception):
    def __init__(self, code: int, description: str):
        super().__init__(description)
        self.code = code
        self.description = description


class PlaybackBackend(Protocol):
    """播放后端的抽象接口（由 Qt 播放器实现，测试里用假实现）。"""

    def open(self, url: str, autoplay: bool = False) -> None: ...
    def play(self) -> None: ...
    def pause(self) -> None: ...
    def stop(self) -> None: ...
    def seek(self, position: float) -> None: ...
    def set_volume(self, volume: int) -> None: ...
    def set_mute(self, mute: bool) -> None: ...
    def set_next(self, url: str) -> None: ...
    def shutdown(self) -> None: ...


class RendererEngine:
    """渲染器核心：负责状态机与 UPnP 动作语义。

    HTTP/SSDP 线程与界面线程都可以调用；后端动作由实现了
    :class:`PlaybackBackend` 的对象在界面线程执行（Qt 后端内部用信号
    把调用转发到界面线程）。
    """

    def __init__(self, state: RendererState, backend: PlaybackBackend | None = None):
        self.state = state
        self.backend = backend
        self.lock = threading.RLock()
        self.last_error = ""
        self.media = MediaMetadata()
        self._backend_state = NO_MEDIA_PRESENT

    # ------------------------------------------------------------------ 后端
    def attach_backend(self, backend: PlaybackBackend) -> None:
        with self.lock:
            self.backend = backend

    def _call_backend(self, method: str, *args: Any) -> None:
        backend = self.backend
        if backend is None:
            return
        try:
            getattr(backend, method)(*args)
        except Exception:
            log.exception("backend.%s failed", method)

    # ------------------------------------------------------------- UPnP 动作
    def set_uri(self, uri: str, metadata: str = "") -> None:
        uri = (uri or "").strip()
        if not uri:
            raise UpnpError(ERR_INVALID_ARGS, "CurrentURI is empty")
        with self.lock:
            self.last_error = ""
            self.state.set_uri(uri, metadata)
            self.media = parse_didl(metadata)
            self.state.set_transport_state(STOPPED)
            self.state.set_position(0.0, 0.0)
        self._call_backend("open", uri, False)

    def set_next_uri(self, uri: str, metadata: str = "") -> None:
        uri = (uri or "").strip()
        with self.lock:
            self.state.set_next_uri(uri, metadata)
        self._call_backend("set_next", uri)

    def play(self, speed: str = "1") -> None:
        with self.lock:
            if not self.state.uri:
                raise UpnpError(ERR_TRANSITION_NOT_AVAILABLE, "No media loaded")
            self.last_error = ""
            self.state.set_transport_state(PLAYING)
        self._call_backend("play")

    def pause(self) -> None:
        with self.lock:
            if self.state.transport_state != PLAYING:
                raise UpnpError(ERR_TRANSITION_NOT_AVAILABLE, "Cannot pause in current state")
            self.state.set_transport_state(PAUSED_PLAYBACK)
        self._call_backend("pause")

    def stop(self) -> None:
        with self.lock:
            self.state.set_transport_state(STOPPED)
            self.state.set_position(0.0, 0.0)
        self._call_backend("stop")

    def seek(self, unit: str, target: str) -> None:
        unit = (unit or "").upper()
        with self.lock:
            if not self.state.uri:
                raise UpnpError(ERR_TRANSITION_NOT_AVAILABLE, "No media loaded")
        if unit in ("REL_TIME", "ABS_TIME"):
            seconds = parse_time(target or "")
            if seconds is None:
                raise UpnpError(ERR_ILLEGAL_SEEK_TARGET, f"Invalid seek target: {target!r}")
            with self.lock:
                self.state.set_position(seconds)
            self._call_backend("seek", seconds)
        elif unit == "TRACK_NR":
            if (target or "").strip() not in ("1", "0"):
                raise UpnpError(ERR_NO_CONTENTS, "Only one track is available")
        else:
            raise UpnpError(ERR_SEEK_MODE_NOT_SUPPORTED, f"Unsupported seek mode: {unit}")

    def next_track(self) -> None:
        with self.lock:
            if not self.state.next_uri:
                raise UpnpError(ERR_TRANSITION_NOT_AVAILABLE, "No next track queued")
        self.on_end_of_media()

    def previous_track(self) -> None:
        raise UpnpError(ERR_TRANSITION_NOT_AVAILABLE, "No previous track")

    def set_volume(self, volume: int) -> None:
        with self.lock:
            self.state.set_volume(volume)
            value = self.state.volume
        self._call_backend("set_volume", value)

    def set_mute(self, mute: bool) -> None:
        with self.lock:
            self.state.set_mute(bool(mute))
            value = self.state.mute
        self._call_backend("set_mute", value)

    # --------------------------------------------------------- 后端状态回调
    def on_backend_state(self, transport_state: str) -> None:
        if transport_state not in (PLAYING, PAUSED_PLAYBACK, STOPPED):
            return
        with self.lock:
            if self.state.transport_state == transport_state:
                return
            self.state.set_transport_state(transport_state)

    def on_backend_position(self, position: float, duration: float | None = None) -> None:
        with self.lock:
            self.state.set_position(position)
            if duration is not None and duration > 0:
                self.state.duration = duration

    def on_backend_duration(self, duration: float) -> None:
        with self.lock:
            if duration and duration > 0:
                self.state.set_duration(duration)

    def on_backend_error(self, message: str) -> None:
        self.last_error = message or "Unknown playback error"
        log.warning("playback error: %s", self.last_error)
        with self.lock:
            self.state.set_transport_state(STOPPED)

    def on_backend_metadata(self, title: str, artist: str, album: str) -> None:
        """用播放器读到的标签补全 DIDL 中缺失的信息。"""
        with self.lock:
            if title and not self.media.title:
                self.media.title = title
            if artist and not self.media.artist:
                self.media.artist = artist
            if album and not self.media.album:
                self.media.album = album

    def on_end_of_media(self) -> None:
        """当前曲目自然播放结束。若有下一首则自动播放。"""
        with self.lock:
            next_uri = self.state.next_uri
            if next_uri:
                meta = self.state.next_metadata
                self.state.set_uri(next_uri, meta)
                self.state.set_next_uri("", "")
                self.media = parse_didl(meta)
                self.state.set_transport_state(PLAYING)
                self.state.set_position(0.0, 0.0)
            else:
                self.state.set_transport_state(STOPPED)
                self.state.set_position(0.0)
                return
        self._call_backend("open", next_uri, True)

    # ------------------------------------------------------------ SOAP 处理
    def handle_soap(self, service: str, action: str, args: dict[str, str]) -> list[tuple[str, str]]:
        if service == "AVTransport":
            return self._handle_avtransport(action, args)
        if service == "RenderingControl":
            return self._handle_rendering_control(action, args)
        if service == "ConnectionManager":
            return self._handle_connection_manager(action, args)
        raise UpnpError(ERR_INVALID_ACTION, "Invalid Action")

    # AVTransport ------------------------------------------------------------
    def _handle_avtransport(self, action: str, args: dict[str, str]) -> list[tuple[str, str]]:
        if action == "SetAVTransportURI":
            self.set_uri(args.get("CurrentURI", ""), args.get("CurrentURIMetaData", ""))
            return []
        if action == "SetNextAVTransportURI":
            self.set_next_uri(args.get("NextURI", ""), args.get("NextURIMetaData", ""))
            return []
        if action == "Play":
            self.play(args.get("Speed", "1"))
            return []
        if action == "Pause":
            self.pause()
            return []
        if action == "Stop":
            self.stop()
            return []
        if action == "Seek":
            self.seek(args.get("Unit", ""), args.get("Target", ""))
            return []
        if action == "Next":
            self.next_track()
            return []
        if action == "Previous":
            self.previous_track()
            return []
        if action == "GetTransportInfo":
            snap = self.state.snapshot()
            return [
                ("CurrentTransportState", snap["transport_state"]),
                ("CurrentTransportStatus", snap["transport_status"]),
                ("CurrentSpeed", "1"),
            ]
        if action == "GetPositionInfo":
            snap = self.state.snapshot()
            duration = fmt_time(snap["duration"])
            position = fmt_time(snap["position"])
            return [
                ("Track", str(snap["current_track"])),
                ("TrackDuration", duration),
                ("TrackMetaData", snap["track_metadata"]),
                ("TrackURI", snap["track_uri"]),
                ("RelTime", position),
                ("AbsTime", position),
                ("RelCount", "0"),
                ("AbsCount", "0"),
            ]
        if action == "GetMediaInfo":
            snap = self.state.snapshot()
            return [
                ("NrTracks", "2" if snap["next_uri"] else "1"),
                ("MediaDuration", fmt_time(snap["duration"])),
                ("CurrentURI", snap["uri"]),
                ("CurrentURIMetaData", snap["uri_metadata"]),
                ("NextURI", snap["next_uri"]),
                ("NextURIMetaData", snap["next_metadata"]),
                ("PlayMedium", "NETWORK"),
                ("RecordMedium", "NOT_IMPLEMENTED"),
                ("WriteStatus", "NOT_IMPLEMENTED"),
            ]
        if action == "GetCurrentTransportActions":
            return [("Actions", "Play,Pause,Stop,Seek")]
        if action == "GetDeviceCapabilities":
            return [
                ("PlayMedia", "NETWORK"),
                ("RecMedia", "NOT_IMPLEMENTED"),
                ("RecQualityModes", "NOT_IMPLEMENTED"),
            ]
        if action == "GetTransportSettings":
            return [("PlayMode", "NORMAL"), ("RecQualityMode", "NOT_IMPLEMENTED")]
        raise UpnpError(ERR_INVALID_ACTION, f"Invalid Action: {action}")

    # RenderingControl ------------------------------------------------------
    def _handle_rendering_control(self, action: str, args: dict[str, str]) -> list[tuple[str, str]]:
        snap = self.state.snapshot()
        if action == "GetVolume":
            return [("CurrentVolume", str(snap["volume"]))]
        if action == "SetVolume":
            try:
                volume = int(float(args.get("DesiredVolume", "50")))
            except ValueError:
                raise UpnpError(ERR_INVALID_ARGS, "Invalid DesiredVolume")
            self.set_volume(volume)
            return []
        if action == "GetMute":
            return [("CurrentMute", "1" if snap["mute"] else "0")]
        if action == "SetMute":
            raw = (args.get("DesiredMute", "0") or "0").strip().lower()
            self.set_mute(raw in ("1", "true", "yes"))
            return []
        if action == "ListPresets":
            return [("CurrentPresetNameList", "FactoryDefaults")]
        if action == "GetVolumeDBRange":
            return [("MinValue", "-25600"), ("MaxValue", "0")]
        raise UpnpError(ERR_INVALID_ACTION, f"Invalid Action: {action}")

    # ConnectionManager -----------------------------------------------------
    def _handle_connection_manager(self, action: str, args: dict[str, str]) -> list[tuple[str, str]]:
        if action == "GetProtocolInfo":
            return [("Source", ""), ("Sink", SINK_PROTOCOL_INFO)]
        if action == "GetCurrentConnectionIDs":
            return [("ConnectionIDs", "0")]
        if action == "GetCurrentConnectionInfo":
            return [
                ("RcsID", "0"),
                ("AVTransportID", "0"),
                ("ProtocolInfo", ""),
                ("PeerConnectionManager", ""),
                ("PeerConnectionID", "-1"),
                ("Direction", "Input"),
                ("Status", "OK"),
            ]
        raise UpnpError(ERR_INVALID_ACTION, f"Invalid Action: {action}")

    # ------------------------------------------------------------------ 辅助
    def describe_media(self) -> MediaMetadata:
        """当前媒体的展示信息：优先 DIDL 元数据，其次从 URL 推断。"""
        meta = self.media
        if not meta.title and self.state.uri:
            path = urllib.parse.urlparse(self.state.uri).path
            name = urllib.parse.unquote(path.rsplit("/", 1)[-1])
            if name:
                meta.title = name
        if not meta.mime and self.state.uri:
            meta.mime = guess_mime(self.state.uri)
        return meta

    def display_state(self) -> str:
        state = self.state.transport_state
        if state == NO_MEDIA_PRESENT:
            return "IDLE"
        if state == TRANSITIONING:
            return "CONNECTING"
        if state == PLAYING:
            return "PLAYING"
        if state == PAUSED_PLAYBACK:
            return "PAUSED"
        return "STOPPED"

    def shutdown(self) -> None:
        try:
            self.stop()
        except Exception:
            pass
        if self.backend:
            try:
                self.backend.shutdown()
            except Exception:
                pass
