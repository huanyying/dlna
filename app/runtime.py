"""应用运行时编排。

RuntimeController owns the lifetime seam between settings, playback and the
DLNA service. The UI asks it to perform user intents and consumes snapshots;
it does not construct engines or manage server threads.
"""
from __future__ import annotations

import logging
import os
import threading
from xml.sax.saxutils import escape
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal

from .netutil import Adapter, list_adapters, rank_adapters, recommend_adapter
from .player import QtPlaybackBackend
from .settings import Settings, config_dir, load_settings, save_settings
from .playlist import PairingControl, Playlist
from .upnp.engine import RendererEngine
from .upnp.service import RendererService
from .upnp.state import PLAYING, RendererState

log = logging.getLogger(__name__)


class RuntimeController(QObject):
    """Own the playback engine, server lifecycle and persisted settings.

    Public interface:
      - ``start/stop/restart`` own DLNA service lifetime.
      - ``play_pause/stop_playback/seek/set_volume/set_mute`` own user intents.
      - ``snapshot`` is the read model for the UI.
      - signals marshal state/activity changes onto Qt's event loop.

    Factories and adapters are injectable so lifecycle behavior is testable
    without real audio devices or UDP multicast.
    """

    snapshot_changed = Signal(object)
    activity = Signal(str)
    service_changed = Signal(bool, str)
    error = Signal(str)
    adapters_ready = Signal(object)
    backend_ready = Signal(object)
    _adapter_results = Signal(object)
    _snapshot_requested = Signal()

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        engine_factory: Callable[[], tuple[RendererEngine, object]] | None = None,
        service_factory: Callable[[Settings, RendererEngine], object] | None = None,
        adapter_provider: Callable[[], list[Adapter]] | None = None,
        settings_writer: Callable[[Settings], bool] = save_settings,
        parent=None,
    ):
        super().__init__(parent)
        self.settings = settings or load_settings()
        self._engine_factory = engine_factory or self._make_engine
        self._service_factory = service_factory or RendererService
        self._adapter_provider = adapter_provider or list_adapters
        self._settings_writer = settings_writer
        self.engine: RendererEngine | None = None
        self.backend = None
        self.service = None
        self.adapters: list[Adapter] = []
        import os
        self.playlist = Playlist(os.path.join(config_dir(), "playlist.json"))
        self.control_api = PairingControl(self.playlist, self._remote_command)
        self._state_listener = self._on_state_changed
        self._adapter_scan_lock = threading.Lock()
        self._closed = False
        self._last_service_error = ""
        self._snapshot_timer = QTimer(self)
        self._snapshot_timer.setInterval(250)
        self._snapshot_timer.timeout.connect(self._publish_snapshot)
        self._adapter_results.connect(self._on_adapters_scanned)
        self._snapshot_requested.connect(self._on_snapshot_requested)

    # -- lifecycle ---------------------------------------------------------
    @staticmethod
    def _make_engine() -> tuple[RendererEngine, QtPlaybackBackend]:
        state = RendererState()
        engine = RendererEngine(state)
        backend = QtPlaybackBackend(engine)
        engine.attach_backend(backend)
        return engine, backend

    def _ensure_engine(self) -> RendererEngine:
        if self.engine is None:
            self.engine, self.backend = self._engine_factory()
            self.engine.state.add_listener(self._state_listener)
            self.engine.set_volume(self.settings.volume)
            self.engine.set_mute(self.settings.muted)
            self.backend_ready.emit(self.backend)
        return self.engine

    @property
    def running(self) -> bool:
        return bool(self.service and self.service.running)

    def start(self) -> bool:
        if self._closed:
            return False
        if self.running:
            return True
        if not self.settings.bind_ip:
            if not self.adapters:
                self.adapters = rank_adapters(self._adapter_provider())
            candidate = recommend_adapter(self.adapters)
            if candidate is None:
                message = "未检测到可用的局域网网卡，请在设置里手动选择"
                self._last_service_error = message
                self.error.emit(message)
                self.activity.emit(message)
                self._publish_snapshot()
                return False
            self.settings.bind_ip = candidate.ip
            self._settings_writer(self.settings)

        self._last_service_error = ""
        engine = self._ensure_engine()
        service = self._service_factory(self.settings, engine)
        service.control_api = self.control_api
        service.on_log = self.activity.emit
        if not service.start():
            # Preserve the failed host long enough for close() to dispose any
            # partially opened dispatcher/socket resources.
            self.service = service
            message = service.last_error or "无法启动 DLNA 接收端"
            self._last_service_error = message
            self._publish_snapshot()
            self.error.emit(message)
            self.service_changed.emit(False, message)
            return False
        self._last_service_error = ""
        self.service = service
        # A network restart keeps the Qt backend alive; restore the user volume
        # after the service's stop transition has reached the backend.
        engine.set_volume(self.settings.volume)
        engine.set_mute(self.settings.muted)
        self.service_changed.emit(True, "运行中")
        self._publish_snapshot()
        return True

    def stop(self) -> None:
        self._snapshot_timer.stop()
        service, self.service = self.service, None
        if service is not None:
            try:
                service.stop()
            except Exception:
                log.exception("停止 DLNA 服务失败")
        if service is None and self.engine is None:
            return
        # Network host no longer owns playback cleanup. The controller explicitly
        # ends the current media session while keeping the backend reusable.
        if self.engine:
            try:
                self.engine.stop()
            except Exception:
                log.exception("停止播放失败")
            self.engine.state.reset()
        self.service_changed.emit(False, "已停止")
        self._publish_snapshot()

    def restart(self) -> bool:
        was_running = self.running
        if not was_running:
            return self.start()
        self.stop()
        return self.start()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._snapshot_timer.stop()
        self.stop()
        if self.engine:
            self.engine.state.remove_listener(self._state_listener)
            try:
                self.engine.shutdown()
            except Exception:
                log.exception("关闭播放引擎失败")
            self.engine = None
            self.backend = None

    # -- settings ----------------------------------------------------------
    def apply_settings(self, settings: Settings) -> bool:
        old = self.settings
        was_running = self.running
        changed_endpoint = (
            old.friendly_name != settings.friendly_name
            or old.bind_ip != settings.bind_ip
            or old.port != settings.port
        )
        if not self._settings_writer(settings):
            message = "配置文件写入失败；原设置保持不变。"
            self.error.emit(message)
            return False
        self.settings = settings
        if self.engine:
            self.engine.set_volume(settings.volume)
            self.engine.set_mute(settings.muted)
        if was_running and changed_endpoint:
            self.stop()
            return self.start()
        self._publish_snapshot()
        return True

    def refresh_adapters(self) -> None:
        """Scan interfaces off the GUI thread; emit results on the Qt thread."""
        if self._closed:
            return
        if not self._adapter_scan_lock.acquire(blocking=False):
            return

        def work() -> None:
            try:
                result = rank_adapters(self._adapter_provider())
                # Worker only sends immutable scan results across the Qt seam.
                if not self._closed:
                    self._adapter_results.emit(result)
            except Exception:
                log.exception("网卡枚举失败")
            finally:
                self._adapter_scan_lock.release()

        threading.Thread(target=work, name="adapter-scan", daemon=True).start()

    def _on_adapters_scanned(self, adapters: list[Adapter]) -> None:
        # This slot runs on the controller's Qt thread, unlike the scan worker.
        if self._closed:
            return
        self.adapters = list(adapters or [])
        self.adapters_ready.emit(self.adapters)
        if self.adapters and not self.settings.bind_ip:
            self._auto_bind(self.adapters)

    def _auto_bind(self, adapters: list[Adapter]) -> None:
        if self._closed or self.settings.bind_ip:
            return
        candidate = recommend_adapter(adapters)
        if candidate is None:
            return
        # Auto-detection is a convenience; do not persist or restart from the
        # adapter worker's completion path. The next start consumes this IP.
        self.settings.bind_ip = candidate.ip
        self._publish_snapshot()

    def _remote_command(self, action: str, payload: dict) -> dict:
        if action == "status":
            return self.snapshot()
        if action == "play_url":
            item = self.playlist.current()
            if item is None:
                item = self.playlist.add(payload.get("url", ""), payload.get("title", ""), payload.get("artist", ""))
            self._play_item(item)
            return {"ok": True, "current_id": item.id}
        if action == "play_pause":
            self.play_pause()
        elif action == "stop":
            self.stop_playback()
        elif action == "next":
            item = self.playlist.next()
            if item is not None:
                self._play_item(item)
        elif action == "volume":
            self.set_volume(int(payload.get("value", self.settings.volume)))
        elif action == "mute":
            self.set_mute(bool(payload.get("value", False)))
        elif action == "seek":
            self.seek(float(payload.get("seconds", 0)))
        else:
            raise ValueError("unknown action")
        return {"ok": True, "status": self.snapshot()}

    def _play_item(self, item) -> None:
        if self.engine is None:
            self.start()
        if self.engine is not None:
            metadata = f'<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" xmlns:dc="http://purl.org/dc/elements/1.1/"><item id="{item.id}"><dc:title>{escape(item.title)}</dc:title><dc:creator>{escape(item.artist)}</dc:creator></item></DIDL-Lite>'
            self.engine.set_uri(item.url, metadata)
            self.engine.play()
            self._publish_snapshot()
    # -- user intents ------------------------------------------------------
    def play_pause(self) -> None:
        if self._closed or not self.engine:
            return
        try:
            if self.engine.state.transport_state == PLAYING:
                self.engine.pause()
            elif self.engine.state.uri:
                self.engine.play()
        except Exception as exc:
            log.warning("播放控制失败: %s", exc)
            self.error.emit(str(exc))
        self._publish_snapshot()

    def stop_playback(self) -> None:
        if self._closed:
            return
        if self.engine:
            try:
                self.engine.stop()
            except Exception as exc:
                log.exception("停止播放失败")
                self.error.emit(str(exc))
        self._publish_snapshot()

    def seek(self, seconds: float) -> None:
        if self._closed or not self.engine:
            return
        try:
            total = max(0, int(seconds))
            target = f"{total // 3600:02d}:{(total % 3600) // 60:02d}:{total % 60:02d}"
            self.engine.seek("REL_TIME", target)
        except Exception as exc:
            log.warning("跳转失败: %s", exc)
            self.error.emit(str(exc))
        self._publish_snapshot()

    def set_volume(self, value: int) -> None:
        if self._closed:
            return
        self.settings.volume = max(0, min(100, int(value)))
        if self.engine:
            self.engine.set_volume(self.settings.volume)
        self._settings_writer(self.settings)
        self._publish_snapshot()

    def set_mute(self, muted: bool) -> None:
        if self._closed:
            return
        self.settings.muted = bool(muted)
        if self.engine:
            self.engine.set_mute(self.settings.muted)
        self._settings_writer(self.settings)
        self._publish_snapshot()

    # -- read model --------------------------------------------------------
    def snapshot(self) -> dict:
        if self.engine is None:
            return {
                "running": self.running,
                "error": self._last_service_error,
                "device_name": self.settings.friendly_name,
                "bind_ip": self.settings.bind_ip,
                "port": self.settings.port,
                "transport_state": "NO_MEDIA_PRESENT",
                "display_state": "IDLE",
                "uri": "",
                "title": "",
                "artist": "",
                "album": "",
                "mime": "",
                "duration": 0.0,
                "position": 0.0,
                "volume": self.settings.volume,
                "mute": self.settings.muted,
            }
        engine = self.engine
        state = engine.state.snapshot()
        media = engine.describe_media()
        return {
            "error": engine.last_error or self._last_service_error,
            "running": self.running,
            "device_name": self.settings.friendly_name,
            "bind_ip": self.settings.bind_ip,
            "port": self.settings.port,
            "transport_state": state["transport_state"],
            "display_state": engine.display_state(),
            "uri": state["uri"],
            "title": media.title,
            "artist": media.artist,
            "album": media.album,
            "mime": media.mime,
            "item_class": media.item_class,
            "duration": state["duration"] or media.duration_seconds,
            "position": state["position"],
            "volume": state["volume"],
            "mute": state["mute"],
        }

    def _on_state_changed(self, _service: str, _variables: dict) -> None:
        if not self._closed:
            self._snapshot_requested.emit()

    def _on_snapshot_requested(self) -> None:
        if not self._closed:
            self._publish_snapshot()

    def _publish_snapshot(self) -> None:
        if self._closed:
            return
        try:
            snapshot = self.snapshot()
            if snapshot["transport_state"] == PLAYING:
                if not self._snapshot_timer.isActive():
                    self._snapshot_timer.start()
            else:
                self._snapshot_timer.stop()
            self.snapshot_changed.emit(snapshot)
        except RuntimeError:
            pass
