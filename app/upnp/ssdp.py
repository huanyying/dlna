"""SSDP 设备发现：应答 M-SEARCH 并周期发送 NOTIFY alive。"""
from __future__ import annotations

import logging
import select
import socket
import threading
import time
from typing import Callable

log = logging.getLogger(__name__)

SSDP_ADDR = "239.255.255.250"
SSDP_PORT = 1900
MAX_AGE = 1800
NOTIFY_INTERVAL = 900  # 每 15 分钟重发一次 alive（max-age 1800 秒）
M_SEARCH_REPEAT = 2  # UPnP 要求对 M-SEARCH 单播回应，多次提高到达率

DEVICE_TYPE = "urn:schemas-upnp-org:device:MediaRenderer:1"

SERVICE_TYPES = [
    "urn:schemas-upnp-org:service:AVTransport:1",
    "urn:schemas-upnp-org:service:RenderingControl:1",
    "urn:schemas-upnp-org:service:ConnectionManager:1",
]


def _targets(uuid: str) -> list[tuple[str, str]]:
    """返回 (ST/NT, USN) 列表。"""
    base = f"uuid:{uuid}"
    targets = [
        ("upnp:rootdevice", f"{base}::upnp:rootdevice"),
        (base, base),
        (DEVICE_TYPE, f"{base}::{DEVICE_TYPE}"),
    ]
    for st in SERVICE_TYPES:
        targets.append((st, f"{base}::{st}"))
    return targets


class SsdpService:
    """单网卡 SSDP 服务：监听 1900 端口的组播，并为所选网卡宣告设备。"""

    def __init__(
        self,
        ip: str,
        uuid: str,
        friendly_name: str,
        port: int,
        on_search: Callable[[str, str], None] | None = None,
    ):
        self.ip = ip
        self.uuid = uuid
        self.friendly_name = friendly_name
        self.port = port
        self.on_search = on_search
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._notify_thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._running = False
        self.error = ""

    # -- 生命周期 ---------------------------------------------------------
    def start(self) -> bool:
        if self._running:
            return True
        self.error = ""
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            # Windows 上 SO_REUSEADDR 允许多个程序绑定 1900；Linux 需要 SO_REUSEPORT
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            sock.bind(("", SSDP_PORT))
            mreq = socket.inet_aton(SSDP_ADDR) + socket.inet_aton(self.ip)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            # 多网卡时需要指定组播出口，否则 M-SEARCH 可能从错误网卡出去
            try:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(self.ip))
            except OSError:
                pass
            try:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
            except OSError:
                pass
            # 保留组播回环（默认开启）：同一台机器上的客户端（本机测试/浏览器）也能发现
        except OSError as exc:
            self.error = f"SSDP 绑定失败: {exc}"
            log.error(self.error)
            try:
                sock.close()
            except OSError:
                pass
            return False

        self._sock = sock
        self._stop.clear()
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="ssdp-recv", daemon=True)
        self._thread.start()
        self._notify_thread = threading.Thread(target=self._notify_loop, name="ssdp-notify", daemon=True)
        self._notify_thread.start()
        # 启动时连发几次 alive，确保客户端能尽快发现
        threading.Thread(target=self._send_alive_burst, daemon=True).start()
        return True

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        self._stop.set()
        self._wake.set()
        try:
            self._send_byebye()
        except Exception:
            pass
        sock, self._sock = self._sock, None
        if sock:
            try:
                sock.close()
            except OSError:
                pass
        for t in (self._thread, self._notify_thread):
            if t and t.is_alive() and t is not threading.current_thread():
                t.join(timeout=1.0)
        self._thread = None
        self._notify_thread = None

    def update(self, friendly_name: str | None = None, port: int | None = None) -> None:
        """设备名/端口变化后发送新的 alive 宣告（LOCATION 随之更新）。"""
        if friendly_name:
            self.friendly_name = friendly_name
        if port:
            self.port = port
        self._wake.set()

    @property
    def running(self) -> bool:
        return self._running

    @property
    def location(self) -> str:
        return f"http://{self.ip}:{self.port}/description.xml"

    # -- 报文 -------------------------------------------------------------
    def _server_header(self) -> str:
        return "Windows/10 UPnP/1.0 MiniDLNA/1.0"

    def _notify_packet(self, nt: str, usn: str, nts: str = "ssdp:alive") -> bytes:
        lines = [
            "NOTIFY * HTTP/1.1",
            f"HOST: {SSDP_ADDR}:{SSDP_PORT}",
        ]
        if nts == "ssdp:alive":
            lines += [
                f"CACHE-CONTROL: max-age={MAX_AGE}",
                f"LOCATION: {self.location}",
                f"SERVER: {self._server_header()}",
                "CONTENT-LENGTH: 0",
            ]
        lines += [
            f"NT: {nt}",
            f"NTS: {nts}",
            f"USN: {usn}",
            f"BOOTID.UPNP.ORG: {self._boot_id}",
            f"CONFIGID.UPNP.ORG: 1",
            "",
            "",
        ]
        return "\r\n".join(lines).encode("utf-8")

    _boot_id = int(time.time()) & 0x7FFFFFFF

    def _sendto(self, data: bytes, addr: tuple) -> None:
        sock = self._sock
        if not sock:
            return
        try:
            sock.sendto(data, addr)
        except OSError as exc:
            log.debug("SSDP send failed: %s", exc)

    def _multicast(self, data: bytes) -> None:
        self._sendto(data, (SSDP_ADDR, SSDP_PORT))

    def _send_alive(self) -> None:
        for target, usn in _targets(self.uuid):
            self._multicast(self._notify_packet(target, usn))

    def _send_alive_burst(self) -> None:
        for _ in range(3):
            if self._stop.is_set():
                return
            self._send_alive()
            self._stop.wait(0.05)

    def _send_byebye(self) -> None:
        for target, usn in _targets(self.uuid):
            self._multicast(self._notify_packet(target, usn, "ssdp:byebye"))

    def _notify_loop(self) -> None:
        next_at = time.time() + NOTIFY_INTERVAL
        while not self._stop.is_set():
            if self._wake.wait(1.0):
                self._wake.clear()
                if self._stop.is_set():
                    return
                self._send_alive_burst()
                next_at = time.time() + NOTIFY_INTERVAL
            elif time.time() >= next_at:
                self._send_alive()
                next_at = time.time() + NOTIFY_INTERVAL

    # -- 接收 -------------------------------------------------------------
    def _loop(self) -> None:
        targets = _targets(self.uuid)
        while not self._stop.is_set():
            sock = self._sock
            if not sock:
                return
            try:
                readable, _, _ = select.select([sock], [], [], 0.5)
            except (OSError, ValueError):
                return
            if not readable:
                continue
            try:
                data, addr = sock.recvfrom(8192)
            except OSError:
                if self._stop.is_set():
                    return
                continue
            try:
                self._handle_packet(data, addr, targets)
            except Exception:
                log.exception("SSDP 处理报文出错")

    def _handle_packet(self, data: bytes, addr, targets) -> None:
        text = data.decode("utf-8", "replace")
        first_line = text.split("\r\n", 1)[0]
        if not first_line.upper().startswith("M-SEARCH"):
            return
        headers = {}
        for line in text.split("\r\n")[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        st = headers.get("st", "")
        if not st:
            return
        if self.on_search:
            try:
                self.on_search(addr[0], st)
            except Exception:
                pass

        sock = self._sock
        matches = []
        if st == "ssdp:all":
            matches = targets
        else:
            for target, usn in targets:
                if target == st:
                    matches.append((target, usn))
        if not matches:
            return
        for target, usn in matches:
            resp = (
                "HTTP/1.1 200 OK\r\n"
                f"CACHE-CONTROL: max-age={MAX_AGE}\r\n"
                "EXT:\r\n"
                f"LOCATION: {self.location}\r\n"
                f"SERVER: {self._server_header()}\r\n"
                f"ST: {target}\r\n"
                f"USN: {usn}\r\n"
                f"BOOTID.UPNP.ORG: {self._boot_id}\r\n"
                "CONTENT-LENGTH: 0\r\n"
                "\r\n"
            ).encode("utf-8")
            for _ in range(M_SEARCH_REPEAT):
                self._sendto(resp, addr)
                time.sleep(0.005)
