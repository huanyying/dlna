"""渲染器运行时状态：传输控制、音量、播放位置，以及 GENA 事件订阅。

本模块与界面无关，可被 HTTP/SSDP 线程和 UI 线程同时访问。所有状态变更
通过 ``on_change`` 回调通知订阅者（界面 + GENA 订阅端）。

约定：回调一律在释放锁之后调用，避免持锁回调导致死锁。
"""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

NO_MEDIA_PRESENT = "NO_MEDIA_PRESENT"
STOPPED = "STOPPED"
PLAYING = "PLAYING"
PAUSED_PLAYBACK = "PAUSED_PLAYBACK"
TRANSITIONING = "TRANSITIONING"

VALID_TRANSPORT_STATES = {
    NO_MEDIA_PRESENT,
    STOPPED,
    PLAYING,
    PAUSED_PLAYBACK,
    TRANSITIONING,
}


def fmt_time(seconds: float) -> str:
    """UPnP 时间格式 HH:MM:SS。"""
    seconds = max(0.0, float(seconds or 0))
    total = int(seconds)
    return f"{total // 3600:02d}:{(total % 3600) // 60:02d}:{total % 60:02d}"


def parse_time(value: str) -> float | None:
    """解析 HH:MM:SS 或 MM:SS；无法解析返回 None。"""
    if not value:
        return None
    parts = value.strip().split(":")
    if not 2 <= len(parts) <= 3:
        return None
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None
    while len(nums) < 3:
        nums.insert(0, 0.0)
    return nums[0] * 3600 + nums[1] * 60 + nums[2]


@dataclass
class Subscription:
    sid: str
    service: str
    callback: str
    timeout: int
    created: float
    seq: int = 0
    event_keys: dict = field(default_factory=dict)
    expires_at: float = 0.0

    def expired(self) -> bool:
        return time.monotonic() >= self.expires_at


class RendererState:
    """线程安全的渲染器状态容器。"""

    def __init__(self, on_change: Callable[[str, dict], None] | None = None):
        self._lock = threading.RLock()
        self._listeners: list[Callable[[str, dict], None]] = []
        if on_change is not None:
            self._listeners.append(on_change)
        self.transport_state = NO_MEDIA_PRESENT
        self.transport_status = "OK"
        self.uri = ""
        self.uri_metadata = ""
        self.next_uri = ""
        self.next_metadata = ""
        self.track_uri = ""
        self.track_metadata = ""
        self.duration = 0.0
        self.position = 0.0
        self.volume = 50
        self.mute = False
        self.current_track = 1
        self.play_mode = "NORMAL"
        self.subscriptions: dict[str, Subscription] = {}

    # -- 读取 -------------------------------------------------------------
    @property
    def lock(self) -> threading.RLock:
        return self._lock

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "transport_state": self.transport_state,
                "transport_status": self.transport_status,
                "uri": self.uri,
                "uri_metadata": self.uri_metadata,
                "next_uri": self.next_uri,
                "next_metadata": self.next_metadata,
                "track_uri": self.track_uri,
                "track_metadata": self.track_metadata,
                "duration": self.duration,
                "position": self.position,
                "volume": self.volume,
                "mute": self.mute,
                "current_track": self.current_track,
                "play_mode": self.play_mode,
            }

    # -- 写入 -------------------------------------------------------------
    def add_listener(self, callback: Callable[[str, dict], None]) -> None:
        with self._lock:
            self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[str, dict], None]) -> None:
        with self._lock:
            try:
                self._listeners.remove(callback)
            except ValueError:
                pass

    def _emit(self, service: str, variables: dict) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for callback in listeners:
            try:
                callback(service, variables)
            except Exception:
                pass

    def set_transport_state(self, state: str, service: str = "AVTransport") -> None:
        if state not in VALID_TRANSPORT_STATES:
            state = STOPPED
        with self._lock:
            changed = self.transport_state != state
            self.transport_state = state
            status = self.transport_status
        if changed:
            self._emit(service, {"TransportState": state, "TransportStatus": status})

    def set_uri(self, uri: str, metadata: str = "") -> None:
        with self._lock:
            self.uri = uri or ""
            self.uri_metadata = metadata or ""
            self.track_uri = self.uri
            self.track_metadata = self.uri_metadata
            self.position = 0.0
            if not self.uri:
                self.transport_state = NO_MEDIA_PRESENT
            elif self.transport_state == NO_MEDIA_PRESENT:
                self.transport_state = STOPPED
            payload = {
                "AVTransportURI": self.uri,
                "AVTransportURIMetaData": self.uri_metadata,
                "CurrentTrackURI": self.track_uri,
                "CurrentTrackMetaData": self.track_metadata,
                "TransportState": self.transport_state,
            }
        self._emit("AVTransport", payload)

    def set_next_uri(self, uri: str, metadata: str = "") -> None:
        with self._lock:
            self.next_uri = uri or ""
            self.next_metadata = metadata or ""
            payload = {
                "NextAVTransportURI": self.next_uri,
                "NextAVTransportURIMetaData": self.next_metadata,
            }
        self._emit("AVTransport", payload)

    def set_position(self, position: float, duration: float | None = None) -> None:
        with self._lock:
            self.position = max(0.0, position)
            if duration is not None:
                self.duration = max(0.0, duration)

    def set_duration(self, duration: float) -> None:
        with self._lock:
            self.duration = max(0.0, duration or 0.0)
            payload = {
                "CurrentTrackDuration": fmt_time(self.duration),
                "CurrentMediaDuration": fmt_time(self.duration),
            }
        self._emit("AVTransport", payload)

    def set_volume(self, volume: int) -> None:
        with self._lock:
            volume = max(0, min(100, int(volume)))
            changed = self.volume != volume
            self.volume = volume
        if changed:
            self._emit("RenderingControl", {"Volume": volume})

    def set_mute(self, mute: bool) -> None:
        with self._lock:
            changed = self.mute != bool(mute)
            self.mute = bool(mute)
            value = "1" if self.mute else "0"
        if changed:
            self._emit("RenderingControl", {"Mute": value})

    def reset(self, clear_subscriptions: bool = True) -> None:
        """停止服务时清空媒体与会话。"""
        with self._lock:
            self.transport_state = NO_MEDIA_PRESENT
            self.transport_status = "OK"
            self.uri = ""
            self.uri_metadata = ""
            self.next_uri = ""
            self.next_metadata = ""
            self.track_uri = ""
            self.track_metadata = ""
            self.duration = 0.0
            self.position = 0.0
            self.current_track = 1
            if clear_subscriptions:
                self.subscriptions.clear()
            payload = {
                "AVTransportURI": "",
                "AVTransportURIMetaData": "",
                "CurrentTrackURI": "",
                "CurrentTrackMetaData": "",
                "NextAVTransportURI": "",
                "NextAVTransportURIMetaData": "",
                "TransportState": NO_MEDIA_PRESENT,
            }
        self._emit("AVTransport", payload)

    # -- 订阅 -------------------------------------------------------------
    def add_subscription(self, service: str, callback: str, timeout: int) -> Subscription:
        lifetime = max(60, min(int(timeout or 1800), 7200))
        sub = Subscription(
            sid=f"uuid:{uuid.uuid4()}",
            service=service,
            callback=callback,
            timeout=lifetime,
            created=time.time(),
            expires_at=time.monotonic() + lifetime,
        )
        with self._lock:
            self._prune_subscriptions()
            self.subscriptions[sub.sid] = sub
        return sub

    def renew_subscription(self, sid: str, timeout: int) -> Subscription | None:
        with self._lock:
            sub = self.subscriptions.get(sid)
            if not sub or sub.expired():
                self.subscriptions.pop(sid, None)
                return None
            sub.created = time.time()
            sub.timeout = max(60, min(int(timeout or 1800), 7200))
            sub.expires_at = time.monotonic() + sub.timeout
            return sub

    def remove_subscription(self, sid: str) -> bool:
        with self._lock:
            return self.subscriptions.pop(sid, None) is not None

    def clear_subscriptions(self) -> None:
        with self._lock:
            self.subscriptions.clear()

    def claim_notification(self, sub: Subscription, *, initial: bool = False) -> int | None:
        """Atomically validate a queued notification and allocate its sequence."""
        with self._lock:
            current = self.subscriptions.get(sub.sid)
            if current is not sub or sub.expired():
                if current is sub:
                    self.subscriptions.pop(sub.sid, None)
                return None
            if initial:
                return 0
            sub.seq += 1
            return sub.seq

    def get_subscription(self, sid: str) -> Subscription | None:
        with self._lock:
            sub = self.subscriptions.get(sid)
            if sub and sub.expired():
                self.subscriptions.pop(sid, None)
                return None
            return sub

    def _prune_subscriptions(self) -> None:
        for sid in [s.sid for s in self.subscriptions.values() if s.expired()]:
            self.subscriptions.pop(sid, None)

    def subscriptions_for(self, service: str) -> list[Subscription]:
        with self._lock:
            self._prune_subscriptions()
            return [s for s in self.subscriptions.values() if s.service == service]
