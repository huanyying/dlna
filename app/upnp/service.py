"""Service facade that owns the HTTP + SSDP servers and ties them to the engine."""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

from .dispatcher import SoapDispatcher
from .engine import RendererEngine
from .server import UpnpHttpService
from .ssdp import SsdpService
from .state import RendererState

log = logging.getLogger(__name__)


class RendererService:
    """Lifecycle-managed DLNA renderer: SSDP discovery + HTTP control."""

    def __init__(self, settings, engine: RendererEngine | None = None):
        self.settings = settings
        if engine is None:
            self.state = RendererState()
            self.engine = RendererEngine(self.state)
        else:
            # 关键：重启时必须复用引擎自己的状态对象，否则 SOAP 读写的是新状态
            self.state = engine.state
            self.engine = engine
        self.dispatcher = SoapDispatcher(self.engine, self.state)
        self.dispatcher.on_action = self._handle_action
        self.http: UpnpHttpService | None = None
        self.ssdp: SsdpService | None = None
        self.last_error = ""
        self.on_log: Callable[[str], None] | None = None
        self.on_search: Callable[[str, str], None] | None = None
        self.control_api = None
        self._started = False

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> bool:
        if self._started:
            return True
        self.last_error = ""
        settings = self.settings
        ip, port, name, uuid = settings.bind_ip, settings.port, settings.friendly_name, settings.uuid

        self.http = UpnpHttpService(ip, port, uuid, name, self.dispatcher, control_api=self.control_api)
        if not self.http.start():
            self.last_error = self.http.error
            self.http = None
            self.dispatcher.close()
            return False

        self.ssdp = SsdpService(
            ip, uuid, name, port,
            on_search=self._handle_search,
        )
        if not self.ssdp.start():
            self.last_error = self.ssdp.error
            try:
                self.http.stop()
            except Exception:
                pass
            self.http = None
            self.ssdp = None
            self.dispatcher.close()
            return False

        self._started = True
        self.dispatcher.open()
        self._log(f"DLNA 接收端已启动：http://{ip}:{port}/description.xml")
        return True

    def stop(self) -> None:
        if not self._started:
            return
        self._started = False
        try:
            self.dispatcher.close()
        except Exception:
            pass
        if self.ssdp:
            try:
                self.ssdp.stop()
            except Exception:
                log.exception("停止 SSDP 失败")
            self.ssdp = None
        if self.http:
            try:
                self.http.stop()
            except Exception:
                log.exception("停止 HTTP 失败")
            self.http = None
        # 网络服务与播放后端有不同的所有者。停止/重启监听器不能销毁
        # RendererEngine 的 backend；最终释放由 RuntimeController.close() 负责。
        self._log("DLNA 接收端已停止")

    def restart(self) -> bool:
        self.stop()
        return self.start()

    @property
    def running(self) -> bool:
        return self._started and self.http is not None and self.ssdp is not None

    # -- runtime edits ----------------------------------------------------
    def update_friendly_name(self, name: str) -> None:
        self.settings.friendly_name = name
        if self.http:
            self.http.update_friendly_name(name)
        if self.ssdp:
            self.ssdp.update(friendly_name=name)

    def _handle_search(self, peer: str, st: str) -> None:
        # 手机一次发现会连续发多条 M-SEARCH，这里只记录一次搜索结果
        now = time.time()
        if peer == getattr(self, "_last_search_peer", "") and now - getattr(self, "_last_search_at", 0) < 3.0:
            return
        self._last_search_peer, self._last_search_at = peer, now
        self._log(f"手机搜索设备：{peer}")
        if self.on_search:
            try:
                self.on_search(peer, st)
            except Exception:
                pass

    def _handle_action(self, service: str, action: str, peer: str, detail: str) -> None:
        self._log(f"{detail}" + (f"  （来自 {peer}）" if peer else ""))

    def _log(self, message: str) -> None:
        log.info(message)
        if self.on_log:
            try:
                self.on_log(message)
            except Exception:
                pass
