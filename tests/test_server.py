"""HTTP 服务与协议集成测试：真实启动 UPnP HTTP 服务并用 HTTP 客户端访问。"""
from __future__ import annotations

import http.client
import os
import socket
import sys
import time
import xml.etree.ElementTree as ET

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.upnp.engine import RendererEngine  # noqa: E402
from app.upnp.server import UpnpHttpService  # noqa: E402
from app.upnp.dispatcher import SoapDispatcher  # noqa: E402
from app.upnp.state import RendererState  # noqa: E402

UUID = "11111111-2222-3333-4444-555555555555"
NS_AVT = "urn:schemas-upnp-org:service:AVTransport:1"
NS_RCS = "urn:schemas-upnp-org:service:RenderingControl:1"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture()
def server():
    port = free_port()
    state = RendererState()
    engine = RendererEngine(state)
    dispatcher = SoapDispatcher(engine, state)
    svc = UpnpHttpService("127.0.0.1", port, UUID, "Test Renderer", dispatcher)
    assert svc.start(), svc.error
    yield port, engine, state, svc
    svc.stop()


def request(port: int, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path, body=body, headers=headers or {})
    resp = conn.getresponse()
    data = resp.read()
    hdrs = dict(resp.getheaders())
    conn.close()
    return resp.status, data, hdrs


def soap_call(port: int, service: str, action: str, args: str, ns: str) -> tuple[int, str]:
    body = (
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
        f'<u:{action} xmlns:u="{ns}">{args}</u:{action}>'
        "</s:Body></s:Envelope>"
    ).encode("utf-8")
    code, data, _ = request(
        port, "POST", f"/control/{service}", body,
        {"SOAPACTION": f'"{ns}#{action}"', "Content-Type": 'text/xml; charset="utf-8"'},
    )
    return code, data.decode("utf-8", "replace")


def test_device_description(server):
    port = server[0]
    code, data, hdrs = request(port, "GET", "/description.xml")
    assert code == 200
    root = ET.fromstring(data)
    ns = {"d": "urn:schemas-upnp-org:device-1-0"}
    assert root.find(".//d:friendlyName", ns).text == "Test Renderer"
    assert root.find(".//d:UDN", ns).text == f"uuid:{UUID}"
    assert root.find(".//d:deviceType", ns).text == "urn:schemas-upnp-org:device:MediaRenderer:1"
    services = root.findall(".//d:service", ns)
    assert len(services) == 3


def test_scpd_endpoints(server):
    port = server[0]
    for path in ("/scpd/AVTransport.xml", "/scpd/RenderingControl.xml", "/scpd/ConnectionManager.xml"):
        code, data, _ = request(port, "GET", path)
        assert code == 200, path
        root = ET.fromstring(data)
        assert root.tag.endswith("scpd")


def test_unknown_path_404(server):
    code, _, _ = request(server[0], "GET", "/nothing-here")
    assert code == 404


def test_soap_set_uri_play_get_info(server):
    port, engine, _, _ = server
    metadata = (
        '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/"><item id="1">'
        "<dc:title>测试歌曲</dc:title><dc:creator>歌手</dc:creator>"
        "</item></DIDL-Lite>"
    )
    from xml.sax.saxutils import escape

    code, body = soap_call(
        port, "AVTransport", "SetAVTransportURI",
        f"<InstanceID>0</InstanceID><CurrentURI>http://192.168.1.100:1234/a.mp3</CurrentURI>"
        f"<CurrentURIMetaData>{escape(metadata)}</CurrentURIMetaData>",
        NS_AVT,
    )
    assert code == 200, body
    assert engine.state.uri.endswith("/a.mp3")
    assert engine.media.title == "测试歌曲"

    code, body = soap_call(port, "AVTransport", "Play", "<InstanceID>0</InstanceID><Speed>1</Speed>", NS_AVT)
    assert code == 200
    assert engine.state.transport_state == "PLAYING"

    code, body = soap_call(port, "AVTransport", "GetTransportInfo", "<InstanceID>0</InstanceID>", NS_AVT)
    assert code == 200
    root = ET.fromstring(body)
    assert root.find(".//CurrentTransportState").text == "PLAYING"

    engine.on_backend_duration(200.0)
    engine.on_backend_position(12.0)
    code, body = soap_call(port, "AVTransport", "GetPositionInfo", "<InstanceID>0</InstanceID>", NS_AVT)
    root = ET.fromstring(body)
    assert root.find(".//RelTime").text == "00:00:12"
    assert root.find(".//TrackDuration").text == "00:03:20"


def test_soap_volume(server):
    port, engine, _, _ = server
    code, body = soap_call(
        port, "RenderingControl", "SetVolume",
        "<InstanceID>0</InstanceID><Channel>Master</Channel><DesiredVolume>66</DesiredVolume>", NS_RCS,
    )
    assert code == 200
    code, body = soap_call(
        port, "RenderingControl", "GetVolume", "<InstanceID>0</InstanceID><Channel>Master</Channel>", NS_RCS,
    )
    assert code == 200 and "<CurrentVolume>66</CurrentVolume>" in body


def test_soap_error_fault(server):
    port, _, _, _ = server
    code, body = soap_call(port, "AVTransport", "Play", "<InstanceID>0</InstanceID>", NS_AVT)
    assert code == 500
    assert "<errorCode>701</errorCode>" in body


def test_soap_invalid_action(server):
    port, _, _, _ = server
    code, body = soap_call(port, "AVTransport", "Bogus", "<InstanceID>0</InstanceID>", NS_AVT)
    assert code == 500 and "<errorCode>401</errorCode>" in body


def test_gena_subscribe_and_unsubscribe(server):
    port, _, state, _ = server
    code, data, hdrs = request(
        port, "SUBSCRIBE", "/event/AVTransport",
        headers={"CALLBACK": "<http://127.0.0.1:9/notify>", "NT": "upnp:event", "TIMEOUT": "Second-600"},
    )
    assert code == 200
    sid = hdrs.get("SID") or hdrs.get("sid")
    assert sid and sid.startswith("uuid:")
    assert state.get_subscription(sid) is not None

    # 续订
    code, _, hdrs = request(
        port, "SUBSCRIBE", "/event/AVTransport",
        headers={"SID": sid, "TIMEOUT": "Second-1200"},
    )
    assert code == 200
    assert "Second-1200" in (hdrs.get("TIMEOUT") or hdrs.get("timeout") or "")

    # 取消订阅
    code, _, _ = request(port, "UNSUBSCRIBE", "/event/AVTransport", headers={"SID": sid})
    assert code == 200
    assert state.get_subscription(sid) is None
    code, _, _ = request(port, "UNSUBSCRIBE", "/event/AVTransport", headers={"SID": sid})
    assert code == 412


def test_gena_subscribe_requires_callback(server):
    port, _, _, _ = server
    code, _, _ = request(
        port, "SUBSCRIBE", "/event/AVTransport",
        headers={"NT": "upnp:event", "TIMEOUT": "Second-60"},
    )
    assert code == 412


def test_head_and_empty_post(server):
    port, _, _, _ = server
    code, data, _ = request(port, "HEAD", "/description.xml")
    assert code == 200 and data == b""
    code, data, _ = request(port, "POST", "/description.xml")
    assert code == 404
