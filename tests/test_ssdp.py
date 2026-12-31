"""测试 SSDP 报文构造与设备发现逻辑。"""
from __future__ import annotations

import os
import socket
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.upnp.ssdp import DEVICE_TYPE, SsdpService, _targets  # noqa: E402

UUID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def test_targets_cover_required_st():
    targets = dict(_targets(UUID))
    # 返回的是 [(ST, USN)] 形式，转为 {ST: USN}
    listed = {st for st, _ in _targets(UUID)}
    assert "upnp:rootdevice" in listed
    assert f"uuid:{UUID}" in listed
    assert DEVICE_TYPE in listed
    assert "urn:schemas-upnp-org:service:AVTransport:1" in listed
    assert "urn:schemas-upnp-org:service:RenderingControl:1" in listed
    assert "urn:schemas-upnp-org:service:ConnectionManager:1" in listed
    assert "upnp:rootdevice" in targets


def test_usn_format():
    for st, usn in _targets(UUID):
        if st.startswith("uuid:"):
            assert usn == st
        else:
            assert usn == f"uuid:{UUID}::{st}"


def test_notify_packet_shape():
    svc = SsdpService("192.168.1.5", UUID, "Test", 8099)
    packet = svc._notify_packet("upnp:rootdevice", f"uuid:{UUID}::upnp:rootdevice").decode()
    lines = packet.split("\r\n")
    assert lines[0] == "NOTIFY * HTTP/1.1"
    assert any(l.startswith("LOCATION: http://192.168.1.5:8099/description.xml") for l in lines)
    assert any(l.startswith("NT: upnp:rootdevice") for l in lines)
    assert any(l.startswith("NTS: ssdp:alive") for l in lines)
    assert any(l.startswith("CACHE-CONTROL: max-age=") for l in lines)
    assert packet.endswith("\r\n\r\n")


def test_byebye_packet_shape():
    svc = SsdpService("192.168.1.5", UUID, "Test", 8099)
    packet = svc._notify_packet("upnp:rootdevice", f"uuid:{UUID}::upnp:rootdevice", "ssdp:byebye").decode()
    assert "NTS: ssdp:byebye" in packet
    assert "LOCATION:" not in packet


class FakeSock:
    def __init__(self):
        self.sent = []

    def sendto(self, data, addr):
        self.sent.append((data, addr))


def test_msearch_response_format():
    svc = SsdpService("192.168.1.5", UUID, "Test", 8099)
    svc._sock = FakeSock()
    targets = _targets(UUID)
    svc._handle_packet(
        b"M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nST: ssdp:all\r\n\r\n",
        ("192.168.1.99", 5555), targets,
    )
    # 每次匹配发 2 次响应，共 6 个 target
    assert len(svc._sock.sent) == len(targets) * 2
    text = svc._sock.sent[0][0].decode()
    assert text.startswith("HTTP/1.1 200 OK")
    assert "LOCATION: http://192.168.1.5:8099/description.xml" in text
    assert "ST: " in text and "USN: " in text and "EXT:" in text
    assert svc._sock.sent[0][1] == ("192.168.1.99", 5555)


def test_msearch_single_target():
    svc = SsdpService("192.168.1.5", UUID, "Test", 8099)
    svc._sock = FakeSock()
    svc._handle_packet(
        b"M-SEARCH * HTTP/1.1\r\nST: urn:schemas-upnp-org:device:MediaRenderer:1\r\n\r\n",
        ("192.168.1.99", 5555), _targets(UUID),
    )
    assert len(svc._sock.sent) == 2
    assert "ST: urn:schemas-upnp-org:device:MediaRenderer:1" in svc._sock.sent[0][0].decode()


def test_msearch_unrelated_st_ignored():
    svc = SsdpService("192.168.1.5", UUID, "Test", 8099)
    svc._sock = FakeSock()
    svc._handle_packet(
        b"M-SEARCH * HTTP/1.1\r\nST: urn:schemas-upnp-org:device:MediaServer:1\r\n\r\n",
        ("192.168.1.99", 5555), _targets(UUID),
    )
    assert svc._sock.sent == []


def test_msearch_callback_invoked():
    seen = []
    svc = SsdpService("192.168.1.5", UUID, "Test", 8099, on_search=lambda ip, st: seen.append((ip, st)))
    svc._sock = FakeSock()
    svc._handle_packet(
        b"M-SEARCH * HTTP/1.1\r\nST: ssdp:all\r\n\r\n", ("192.168.1.99", 5555), _targets(UUID)
    )
    assert seen == [("192.168.1.99", "ssdp:all")]


def test_non_msearch_ignored():
    seen = []
    svc = SsdpService("192.168.1.5", UUID, "Test", 8099, on_search=lambda ip, st: seen.append(ip))
    svc._sock = FakeSock()
    svc._handle_packet(b"NOTIFY * HTTP/1.1\r\nNT: upnp:rootdevice\r\n\r\n", ("1.2.3.4", 1900), _targets(UUID))
    assert seen == []
