"""手机端模拟脚本：主动发送 SSDP M-SEARCH，如果收到本机渲染器的响应就触发一次播放。"""
from __future__ import annotations

import socket
import sys
import time
import urllib.request

MSEARCH = (
    "M-SEARCH * HTTP/1.1\r\n"
    "HOST: 239.255.255.250:1900\r\n"
    'MAN: "ssdp:discover"\r\n'
    "MX: 2\r\n"
    "ST: urn:schemas-upnp-org:device:MediaRenderer:1\r\n"
    "\r\n"
).encode("ascii")


def main() -> int:
    bind_ip = sys.argv[1] if len(sys.argv) > 1 else "0.0.0.0"
    target = sys.argv[2] if len(sys.argv) > 2 else "127.0.0.1"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(3)
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(bind_ip))
        except OSError:
            pass
        sock.sendto(MSEARCH, ("239.255.255.250", 1900))
        found = []
        deadline = time.time() + 3
        while time.time() < deadline and len(found) < 6:
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                break
            text = data.decode("utf-8", "replace")
            if "MiniDLNA" in text or target in addr[0] or addr[0] == target:
                location = ""
                for line in text.splitlines():
                    if line.lower().startswith("location:"):
                        location = line.split(":", 1)[1].strip()
                found.append((addr[0], location))
        if not found:
            print("未发现设备（3 秒内无响应）")
            return 1
        seen = set()
        for ip, location in found:
            key = (ip, location)
            if key in seen:
                continue
            seen.add(key)
            print(f"发现设备: {ip}  {location}")
            if location:
                with urllib.request.urlopen(location, timeout=3) as resp:
                    body = resp.read().decode("utf-8", "replace")
                start = body.find("<friendlyName>")
                end = body.find("</friendlyName>")
                if start >= 0 and end > start:
                    print("  名称:", body[start + len("<friendlyName>"):end])
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
