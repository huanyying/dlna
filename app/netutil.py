"""网卡/IP 检测：枚举本机可用的局域网地址并推荐一个。"""
from __future__ import annotations

import json
import logging
import socket
import subprocess
import sys
from dataclasses import dataclass

log = logging.getLogger(__name__)

_VIRTUAL_HINTS = (
    "vmware", "virtual", "vmnet", "vbox", "hyper-v", "vethernet", "tailscale",
    "zerotier", "bluetooth", "蓝牙", "loopback", "wsl", "docker", "npcap", "tap-",
)


@dataclass(frozen=True)
class Adapter:
    name: str
    ip: str
    prefix: int = 24
    gateway: str = ""

    @property
    def is_link_local(self) -> bool:
        return self.ip.startswith("169.254.")

    @property
    def is_virtual(self) -> bool:
        low = self.name.lower()
        return any(hint in low for hint in _VIRTUAL_HINTS)

    @property
    def label(self) -> str:
        return f"{self.name}  ·  {self.ip}"


def _run_powershell(script: str, timeout: float = 8.0) -> str:
    creation = 0
    if sys.platform == "win32":
        creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        timeout=timeout,
        creationflags=creation,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.decode("utf-8", "replace")[:300])
    return completed.stdout.decode("utf-8", "replace")


_PS_SCRIPT = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$gw = @()
$routes = Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue
$addresses = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object {
    $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*'
}
$rows = @()
foreach ($a in $addresses) {
    $ifIndex = $a.InterfaceIndex
    $gateway = ($routes | Where-Object { $_.InterfaceIndex -eq $ifIndex } | Select-Object -First 1).NextHop
    $alias = $a.InterfaceAlias
    $rows += [pscustomobject]@{
        name = $alias
        ip = $a.IPAddress
        prefix = [int]$a.PrefixLength
        gateway = [string]$gateway
    }
}
$rows | ConvertTo-Json -Compress
"""


def parse_adapter_json(payload: str) -> list[Adapter]:
    payload = (payload or "").strip()
    if not payload:
        return []
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return []
    if isinstance(data, dict):
        data = [data]
    result: list[Adapter] = []
    seen: set[str] = set()
    for row in data or []:
        try:
            ip = str(row.get("ip") or "").strip()
            if not ip or ip in seen:
                continue
            seen.add(ip)
            gateway = row.get("gateway")
            if gateway and str(gateway).strip() in ("0.0.0.0", ""):
                gateway = ""
            result.append(
                Adapter(
                    name=str(row.get("name") or "未知网卡").strip() or "未知网卡",
                    ip=ip,
                    prefix=int(row.get("prefix") or 24),
                    gateway=str(gateway or ""),
                )
            )
        except (TypeError, ValueError):
            continue
    return result


def list_adapters(use_powershell: bool = True) -> list[Adapter]:
    """返回本机可用的 IPv4 网卡地址（不含回环与链路本地）。"""
    if use_powershell and sys.platform == "win32":
        try:
            adapters = parse_adapter_json(_run_powershell(_PS_SCRIPT))
            if adapters:
                return adapters
        except Exception as exc:
            log.warning("PowerShell 网卡枚举失败，改用 socket 回退: %s", exc)
    return _fallback_adapters()


def _fallback_adapters() -> list[Adapter]:
    result: list[Adapter] = []
    seen: set[str] = set()
    try:
        host = socket.gethostname()
        infos = socket.getaddrinfo(host, None, socket.AF_INET)
    except OSError:
        infos = []
    for info in infos:
        ip = info[4][0]
        if ip.startswith("127.") or ip.startswith("169.254.") or ip in seen:
            continue
        seen.add(ip)
        result.append(Adapter(name="本机", ip=ip, prefix=24))
    return result


def rank_adapters(adapters: list[Adapter]) -> list[Adapter]:
    """按“更可能被手机访问”的顺序排序。"""
    def score(adapter: Adapter) -> tuple:
        return (
            0 if adapter.gateway else 1,
            1 if adapter.is_virtual else 0,
            0 if adapter.ip.startswith("192.168.") else (1 if adapter.ip.startswith("10.") else 2),
            adapter.name,
        )
    return sorted(adapters, key=score)


def recommend_adapter(adapters: list[Adapter], preferred_ip: str = "") -> Adapter | None:
    if not adapters:
        return None
    if preferred_ip:
        for adapter in adapters:
            if adapter.ip == preferred_ip:
                return adapter
    return rank_adapters(adapters)[0]


def detect_local_ip() -> str:
    """不发送数据包地探测本机出站网卡 IP。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("223.5.5.5", 80))
            return sock.getsockname()[0]
    except OSError:
        return ""
