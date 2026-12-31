"""UPnP HTTP 服务：设备/服务描述、SOAP 控制与 GENA 事件。"""
from __future__ import annotations

import http.server
import json
import logging
import socketserver
import threading
import urllib.parse
from typing import Callable

from .constants import SCPD_MAP, SERVICE_PATHS, device_description
from .dispatcher import SoapDispatcher

log = logging.getLogger(__name__)

DEVICE_DESC_PATH = "/description.xml"
SCPD_PATHS = {path[0]: name for name, path in SERVICE_PATHS.items()}
CONTROL_PATHS = {"/control/" + name: name for name in ("AVTransport", "RenderingControl", "ConnectionManager")}
EVENT_PATHS = {"/event/" + name: name for name in ("AVTransport", "RenderingControl", "ConnectionManager")}


class _UPnPHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MiniDLNA/1.0"
    sys_version = ""

    def log_message(self, fmt, *args):
        log.debug("%s %s", self.address_string(), fmt % args)

    # -- 公共 --------------------------------------------------------------
    def _send(self, code: int, body: bytes = b"", ctype: str = "text/xml; charset=\"utf-8\"",
              extra: dict[str, str] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Server", "Windows/10 UPnP/1.0 MiniDLNA/1.0")
        self.send_header("Connection", "close")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if body and self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

    def _read_body(self) -> str:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        length = max(0, min(length, 4 * 1024 * 1024))
        if not length:
            return ""
        raw = self.rfile.read(length)
        return raw.decode("utf-8", "replace")

    # -- HTTP 方法 ---------------------------------------------------------
    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        app = self.server  # type: ignore[attr-defined]
        if path.startswith("/api/"):
            self._control_api("GET", path)
            return
        if path == DEVICE_DESC_PATH:
            body = device_description(app.friendly_name, app.uuid).encode("utf-8")
            self._send(200, body)
            return
        if path in SCPD_PATHS:
            body = SCPD_MAP[SCPD_PATHS[path]].encode("utf-8")
            self._send(200, body)
            return
        if path in ("/", "/index.html"):
            self._send(200, b"<html><body><h1>MiniDLNA Renderer</h1></body></html>",
                       "text/html; charset=utf-8")
            return
        self._send(404, b"not found", "text/plain; charset=utf-8")

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        app = self.server  # type: ignore[attr-defined]
        if path.startswith("/api/"):
            self._control_api("POST", path)
            return
        if path not in CONTROL_PATHS:
            self._read_body()
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        body = self._read_body()
        soapaction = self.headers.get("SOAPACTION")
        code, response, ctype = app.dispatcher.dispatch(
            path, soapaction, body, peer=self.client_address[0]
        )
        self._send(code, response, ctype)

    def _control_api(self, method: str, path: str) -> None:
        app = self.server  # type: ignore[attr-defined]
        control = getattr(app, "control_api", None)
        if control is None:
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        if method == "POST" and path == "/api/pair":
            try:
                payload = json.loads(self._read_body() or "{}")
                token = control.pair(str(payload.get("code", "")))
            except (ValueError, TypeError):
                token = None
            if token is None:
                result, status = {"error": "invalid pairing code"}, 403
            else:
                result, status = {"token": token}, 200
            self._send(status, json.dumps(result).encode(), "application/json; charset=utf-8")
            return
        auth = self.headers.get("Authorization", "")
        token = auth[7:] if auth.startswith("Bearer ") else ""
        if not control.authorized(token):
            self._send(401, json.dumps({"error": "pairing required"}).encode(), "application/json; charset=utf-8")
            return
        try:
            payload = json.loads(self._read_body() or "{}") if method == "POST" else {}
            parts = path.strip("/").split("/")
            if method == "GET" and path == "/api/status":
                result = control.command("status", {})
            elif method == "GET" and path == "/api/playlist":
                result = control.playlist.snapshot()
            elif method == "POST" and path == "/api/playlist":
                item = control.playlist.add(str(payload.get("url", "")), str(payload.get("title", "")), str(payload.get("artist", "")))
                result = {"item": item.__dict__, "playlist": control.playlist.snapshot()}
            elif method == "POST" and path == "/api/playlist/clear":
                control.playlist.clear()
                result = control.playlist.snapshot()
            elif method == "POST" and len(parts) == 4 and parts[1] == "playlist" and parts[3] == "remove":
                result = {"removed": control.playlist.remove(parts[2]), "playlist": control.playlist.snapshot()}
            elif method == "POST" and len(parts) == 4 and parts[1] == "playlist" and parts[3] == "select":
                item = control.playlist.select(parts[2])
                result = control.command("play_url", {"url": item.url, "title": item.title, "artist": item.artist}) if item else {"error": "item not found"}
            elif method == "POST" and path == "/api/control":
                result = control.command(str(payload.get("action", "")), payload)
            else:
                self._send(404, b"not found", "text/plain; charset=utf-8")
                return
            self._send(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
        except ValueError as exc:
            self._send(400, json.dumps({"error": str(exc)}).encode(), "application/json; charset=utf-8")
        except Exception:
            log.exception("Control API request failed")
            self._send(500, json.dumps({"error": "internal error"}).encode(), "application/json; charset=utf-8")
    # -- GENA --------------------------------------------------------------
    def do_SUBSCRIBE(self):
        path = urllib.parse.urlparse(self.path).path
        app = self.server  # type: ignore[attr-defined]
        if path not in EVENT_PATHS:
            self._send(412, b"", "text/plain; charset=utf-8")
            return
        service = EVENT_PATHS[path]
        callback = self.headers.get("CALLBACK", "")
        if not self.headers.get("SID"):
            log.debug("GENA 订阅 %s 来自 %s", service, self.client_address[0])
        try:
            timeout = int((self.headers.get("TIMEOUT", "Second-1800").split("-")[-1]))
        except ValueError:
            timeout = 1800
        sid = self.headers.get("SID")
        if sid:
            code, headers, _ = app.dispatcher.renew(service, sid, timeout)
        else:
            code, headers, _ = app.dispatcher.subscribe(service, callback, timeout)
        self._send(code, b"", "text/plain; charset=utf-8", headers)

    def do_UNSUBSCRIBE(self):
        path = urllib.parse.urlparse(self.path).path
        app = self.server  # type: ignore[attr-defined]
        if path not in EVENT_PATHS:
            self._send(412, b"", "text/plain; charset=utf-8")
            return
        service = EVENT_PATHS[path]
        sid = self.headers.get("SID", "")
        code, headers, _ = app.dispatcher.unsubscribe(service, sid)
        self._send(code, b"", "text/plain; charset=utf-8", headers)


class _ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    # 取消 request_queue_size 的默认值 5，手机端偶尔会并发很多描述请求
    request_queue_size = 64


class UpnpHttpService:
    """HTTP 服务封装：绑定到指定网卡的指定端口。"""

    def __init__(
        self,
        ip: str,
        port: int,
        uuid: str,
        friendly_name: str,
        dispatcher: SoapDispatcher,
        on_error: Callable[[str], None] | None = None,
        control_api=None,
    ):
        self.ip = ip
        self.port = port
        self.uuid = uuid
        self.friendly_name = friendly_name
        self.dispatcher = dispatcher
        self.control_api = control_api
        self.on_error = on_error
        self._server: _ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.error = ""

    @property
    def running(self) -> bool:
        return self._server is not None

    def start(self) -> bool:
        if self._server is not None:
            return True
        self.error = ""
        try:
            httpd = _ThreadingHTTPServer((self.ip, self.port), _UPnPHandler)
        except OSError as exc:
            self.error = f"HTTP 端口 {self.port} 启动失败: {exc}"
            log.error(self.error)
            return False
        httpd.uuid = self.uuid
        httpd.friendly_name = self.friendly_name
        httpd.dispatcher = self.dispatcher
        httpd.control_api = self.control_api
        self._server = httpd
        self._thread = threading.Thread(
            target=self._serve, args=(httpd,), name="upnp-http", daemon=True
        )
        self._thread.start()
        return True

    @staticmethod
    def _serve(httpd: _ThreadingHTTPServer) -> None:
        try:
            httpd.serve_forever(poll_interval=0.2)
        except Exception:
            log.exception("HTTP server loop exited")

    def stop(self) -> None:
        httpd, self._server = self._server, None
        if httpd:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass
        if self._thread and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.5)
        self._thread = None

    def update_friendly_name(self, name: str) -> None:
        self.friendly_name = name
        if self._server is not None:
            self._server.friendly_name = name  # type: ignore[attr-defined]
