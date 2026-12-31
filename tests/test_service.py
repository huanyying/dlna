"""集成测试：RendererService 启动后，模拟手机完整走一遍发现与控制。"""
from __future__ import annotations

import http.client
import os
import socket
import sys
import time
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.settings import Settings  # noqa: E402
from app.upnp.service import RendererService  # noqa: E402

NS_AVT = "urn:schemas-upnp-org:service:AVTransport:1"
NS_RCS = "urn:schemas-upnp-org:service:RenderingControl:1"
NS_CM = "urn:schemas-upnp-org:service:ConnectionManager:1"
META = {
    "AVTransport": NS_AVT,
    "RenderingControl": NS_RCS,
    "ConnectionManager": NS_CM,
}


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def soap(port: int, service: str, action: str, args: str = "") -> tuple[int, str]:
    ns = META[service]
    body = (
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
        f'<u:{action} xmlns:u="{ns}">{args}</u:{action}>'
        "</s:Body></s:Envelope>"
    ).encode("utf-8")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(
        "POST", f"/control/{service}", body=body,
        headers={"SOAPACTION": f'"{ns}#{action}"', "Content-Type": 'text/xml; charset="utf-8"'},
    )
    resp = conn.getresponse()
    data = resp.read().decode("utf-8", "replace")
    conn.close()
    return resp.status, data


@pytest.fixture()
def service(monkeypatch):
    port = free_port()
    logs: list[str] = []
    actions: list[str] = []
    settings = Settings(friendly_name="集成测试", bind_ip="127.0.0.1", port=port, volume=40)
    svc = RendererService(settings)
    svc.on_log = logs.append
    svc.dispatcher.on_action = lambda s, a, p, d: actions.append(f"{s}:{a}:{d}")
    # SSDP 监听 1900，测试环境可能不可用；只测试 HTTP adapter，
    # 但使用真实 RendererService 的 start/stop 生命周期。
    from app.upnp.ssdp import SsdpService

    original_start = SsdpService.start
    original_stop = SsdpService.stop
    monkeypatch.setattr(SsdpService, "start", lambda self: True)
    monkeypatch.setattr(SsdpService, "stop", lambda self: None)
    assert svc.start(), svc.last_error
    yield port, svc, logs, actions
    svc.stop()
    monkeypatch.setattr(SsdpService, "start", original_start)
    monkeypatch.setattr(SsdpService, "stop", original_stop)


def test_description_and_scpd(service):
    port, _, _, _ = service
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    conn.request("GET", "/description.xml")
    resp = conn.getresponse()
    body = resp.read()
    assert resp.status == 200
    root = ET.fromstring(body)
    ns = {"d": "urn:schemas-upnp-org:device-1-0"}
    assert root.find(".//d:friendlyName", ns).text == "集成测试"
    # 描述里的三个服务描述 URL 都能访问
    for service_el in root.findall(".//d:service", ns):
        scpd = service_el.find("d:SCPDURL", ns).text
        conn.request("GET", scpd)
        r = conn.getresponse()
        r.read()
        assert r.status == 200, scpd
    conn.close()


def test_full_playback_flow(service):
    port, svc, logs, actions = service
    didl = (
        '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/"><item id="1">'
        "<dc:title>夜曲</dc:title><dc:creator>周杰伦</dc:creator>"
        "</item></DIDL-Lite>"
    )
    code, _ = soap(
        port, "AVTransport", "SetAVTransportURI",
        "<InstanceID>0</InstanceID><CurrentURI>http://192.168.1.9:8080/a.mp3</CurrentURI>"
        f"<CurrentURIMetaData>{escape(didl)}</CurrentURIMetaData>",
    )
    assert code == 200
    assert svc.engine.media.title == "夜曲"
    assert any("收到推送" in a for a in actions)

    code, _ = soap(port, "AVTransport", "Play", "<InstanceID>0</InstanceID><Speed>1</Speed>")
    assert code == 200
    svc.engine.on_backend_duration(180.0)
    svc.engine.on_backend_position(30.0)

    code, body = soap(port, "AVTransport", "GetPositionInfo", "<InstanceID>0</InstanceID>")
    root = ET.fromstring(body)
    assert root.find(".//RelTime").text == "00:00:30"
    assert root.find(".//TrackDuration").text == "00:03:00"

    code, _ = soap(
        port, "RenderingControl", "SetVolume",
        "<InstanceID>0</InstanceID><Channel>Master</Channel><DesiredVolume>25</DesiredVolume>",
    )
    assert code == 200 and svc.state.volume == 25
    code, body = soap(port, "ConnectionManager", "GetProtocolInfo")
    assert code == 200 and "audio/flac" in body


def test_restart_reuses_state(service):
    port, svc, _, _ = service
    soap(port, "AVTransport", "SetAVTransportURI", "<InstanceID>0</InstanceID>"
         "<CurrentURI>http://x/a.mp3</CurrentURI><CurrentURIMetaData></CurrentURIMetaData>")
    # 再创建一个 service，复用同一 engine，行为应与之前一致
    from app.upnp.dispatcher import SoapDispatcher

    disp2 = SoapDispatcher(svc.engine, svc.engine.state)
    code, body, _ = disp2.dispatch(
        "/control/AVTransport", f'"{NS_AVT}#GetTransportInfo"',
        "<s:Envelope xmlns:s='http://schemas.xmlsoap.org/soap/envelope/'><s:Body>"
        f"<u:GetTransportInfo xmlns:u='{NS_AVT}'><InstanceID>0</InstanceID></u:GetTransportInfo>"
        "</s:Body></s:Envelope>",
    )
    assert code == 200 and b"STOPPED" in body
    disp2.close()


def test_soap_action_logging_is_deduped(service):
    port, svc, logs, actions = service
    soap(port, "AVTransport", "GetTransportInfo", "<InstanceID>0</InstanceID>")
    # 查询类动作不写入活动日志（由 on_action 列表验证）
    assert not any("GetTransportInfo" in a for a in actions)
