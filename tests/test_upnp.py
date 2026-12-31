"""协议层单元测试：DIDL 解析、SOAP 处理/故障、状态机、HTTP 服务。"""
from __future__ import annotations

import http.client
import os
import sys
import threading
import urllib.request
import xml.etree.ElementTree as ET

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.upnp.constants import SCPD_MAP, SINK_PROTOCOL_INFO  # noqa: E402
from app.upnp.didl import (  # noqa: E402
    guess_mime,
    parse_didl,
    parse_iso8601_duration,
    parse_upnp_class,
)
from app.upnp.dispatcher import SoapDispatcher  # noqa: E402
from app.upnp.engine import RendererEngine, UpnpError  # noqa: E402
from app.upnp.soap import soap_fault, soap_response  # noqa: E402
from app.upnp.state import (  # noqa: E402
    PLAYING,
    STOPPED,
    RendererState,
    fmt_time,
    parse_time,
)

DIDL_SAMPLE = (
    '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" '
    'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
    '<item id="1" parentID="0" restricted="1">'
    "<dc:title>晴天</dc:title><dc:creator>周杰伦</dc:creator>"
    "<upnp:album>叶惠美</upnp:album><upnp:genre>Pop</upnp:genre>"
    "<upnp:albumArtURI>http://ph/cover.jpg</upnp:albumArtURI>"
    '<upnp:class>object.item.audioItem.musicTrack</upnp:class>'
    '<res protocolInfo="http-get:*:audio/mpeg:*" size="123456" duration="0:04:29">'
    "http://ph/song.mp3</res></item></DIDL-Lite>"
)


class FakeBackend:
    def __init__(self):
        self.calls = []

    def open(self, url, autoplay=False):
        self.calls.append(("open", url, autoplay))

    def play(self):
        self.calls.append(("play",))

    def pause(self):
        self.calls.append(("pause",))

    def stop(self):
        self.calls.append(("stop",))

    def seek(self, pos):
        self.calls.append(("seek", pos))

    def set_volume(self, v):
        self.calls.append(("set_volume", v))

    def set_mute(self, m):
        self.calls.append(("set_mute", m))

    def set_next(self, url):
        self.calls.append(("set_next", url))

    def shutdown(self):
        self.calls.append(("shutdown",))


@pytest.fixture()
def engine():
    state = RendererState()
    backend = FakeBackend()
    eng = RendererEngine(state, backend)
    return eng, backend


# ---------------------------------------------------------------- DIDL ------
def test_parse_didl_fields():
    meta = parse_didl(DIDL_SAMPLE)
    assert meta.title == "晴天"
    assert meta.artist == "周杰伦"
    assert meta.album == "叶惠美"
    assert meta.genre == "Pop"
    assert meta.album_art == "http://ph/cover.jpg"
    assert meta.duration_seconds == pytest.approx(269.0)
    assert meta.item_class == "object.item.audioItem.musicTrack"
    assert meta.size == 123456
    assert meta.has_any


def test_parse_didl_tolerates_garbage():
    meta = parse_didl("not xml at all")
    assert not meta.has_any
    assert parse_didl(None).title == ""
    assert parse_didl("").title == ""


def test_parse_didl_missing_fields():
    meta = parse_didl('<DIDL-Lite><item id="1"><dc:title>Only</dc:title></item></DIDL-Lite>')
    assert meta.title == "Only"
    assert meta.artist == ""


@pytest.mark.parametrize(
    "value,expected",
    [("0:04:29", 269.0), ("01:02:03", 3723.0), ("PT1H2M3S", 3723.0), ("PT4M", 240.0), ("garbage", 0.0)],
)
def test_parse_duration(value, expected):
    assert parse_iso8601_duration(value) == pytest.approx(expected)


def test_guess_mime():
    assert guess_mime("http://x/a.flac?token=1") == "audio/flac"
    assert guess_mime("http://x/stream") == "audio/mpeg"


def test_parse_upnp_class():
    assert parse_upnp_class("object.item.audioItem.musicTrack") == "音乐"
    assert parse_upnp_class("object.item.videoItem") == "视频"
    assert parse_upnp_class("") == ""


# ---------------------------------------------------------------- state -----
def test_fmt_time_and_parse_time():
    assert fmt_time(0) == "00:00:00"
    assert fmt_time(3723) == "01:02:03"
    assert fmt_time(-5) == "00:00:00"
    assert parse_time("00:00:30") == 30
    assert parse_time("01:02:03") == 3723
    assert parse_time("bad") is None


# -------------------------------------------------------------- engine ------
def test_set_uri_then_play(engine):
    eng, backend = engine
    assert eng.display_state() == "IDLE"
    eng.handle_soap("AVTransport", "SetAVTransportURI", {
        "CurrentURI": "http://ph/a.mp3", "CurrentURIMetaData": DIDL_SAMPLE,
    })
    assert backend.calls[-1] == ("open", "http://ph/a.mp3", False)
    assert eng.display_state() == "STOPPED"
    assert eng.media.title == "晴天"

    eng.handle_soap("AVTransport", "Play", {"Speed": "1"})
    assert backend.calls[-1] == ("play",)
    assert eng.display_state() == "PLAYING"

    eng.handle_soap("AVTransport", "Pause", {})
    assert backend.calls[-1] == ("pause",)
    assert eng.display_state() == "PAUSED"

    eng.handle_soap("AVTransport", "Stop", {})
    assert backend.calls[-1] == ("stop",)
    assert eng.display_state() == "STOPPED"


def test_set_uri_empty_is_rejected(engine):
    eng, _ = engine
    with pytest.raises(UpnpError) as exc:
        eng.handle_soap("AVTransport", "SetAVTransportURI", {"CurrentURI": "  "})
    assert exc.value.code == 402


def test_play_without_media_is_rejected(engine):
    eng, _ = engine
    with pytest.raises(UpnpError) as exc:
        eng.handle_soap("AVTransport", "Play", {})
    assert exc.value.code == 701


def test_get_transport_info_fields(engine):
    eng, _ = engine
    fields = dict(eng.handle_soap("AVTransport", "GetTransportInfo", {}))
    assert fields["CurrentTransportState"] == "NO_MEDIA_PRESENT"
    assert fields["CurrentTransportStatus"] == "OK"

    eng.handle_soap("AVTransport", "SetAVTransportURI", {"CurrentURI": "http://ph/a.mp3"})
    eng.handle_soap("AVTransport", "Play", {})
    fields = dict(eng.handle_soap("AVTransport", "GetTransportInfo", {}))
    assert fields["CurrentTransportState"] == PLAYING


def test_position_info_reports_duration_and_position(engine):
    eng, _ = engine
    eng.handle_soap("AVTransport", "SetAVTransportURI", {
        "CurrentURI": "http://ph/a.mp3", "CurrentURIMetaData": DIDL_SAMPLE,
    })
    eng.handle_soap("AVTransport", "Play", {})
    eng.on_backend_duration(269.0)
    eng.on_backend_position(61.0)
    fields = dict(eng.handle_soap("AVTransport", "GetPositionInfo", {}))
    assert fields["RelTime"] == "00:01:01"
    assert fields["TrackDuration"] == "00:04:29"
    assert fields["TrackURI"] == "http://ph/a.mp3"
    assert "晴天" in fields["TrackMetaData"]


def test_media_info_reports_next(engine):
    eng, backend = engine
    eng.handle_soap("AVTransport", "SetAVTransportURI", {"CurrentURI": "http://ph/a.mp3"})
    eng.handle_soap("AVTransport", "SetNextAVTransportURI", {"NextURI": "http://ph/b.mp3"})
    assert backend.calls[-1] == ("set_next", "http://ph/b.mp3")
    fields = dict(eng.handle_soap("AVTransport", "GetMediaInfo", {}))
    assert fields["NrTracks"] == "2"
    assert fields["NextURI"] == "http://ph/b.mp3"


def test_seek_rel_time(engine):
    eng, backend = engine
    eng.handle_soap("AVTransport", "SetAVTransportURI", {"CurrentURI": "http://ph/a.mp3"})
    eng.handle_soap("AVTransport", "Seek", {"Unit": "REL_TIME", "Target": "00:01:30"})
    assert backend.calls[-1] == ("seek", 90.0)
    assert eng.state.position == 90.0


def test_seek_bad_target_rejected(engine):
    eng, _ = engine
    eng.handle_soap("AVTransport", "SetAVTransportURI", {"CurrentURI": "http://ph/a.mp3"})
    with pytest.raises(UpnpError) as exc:
        eng.handle_soap("AVTransport", "Seek", {"Unit": "REL_TIME", "Target": "nonsense"})
    assert exc.value.code == 711
    with pytest.raises(UpnpError) as exc:
        eng.handle_soap("AVTransport", "Seek", {"Unit": "FRAME", "Target": "1"})
    assert exc.value.code == 710


def test_seek_track_nr(engine):
    eng, backend = engine
    eng.handle_soap("AVTransport", "SetAVTransportURI", {"CurrentURI": "http://ph/a.mp3"})
    eng.handle_soap("AVTransport", "Seek", {"Unit": "TRACK_NR", "Target": "1"})
    assert backend.calls[-1] == ("open", "http://ph/a.mp3", False)
    with pytest.raises(UpnpError):
        eng.handle_soap("AVTransport", "Seek", {"Unit": "TRACK_NR", "Target": "3"})


def test_volume_and_mute(engine):
    eng, backend = engine
    eng.handle_soap("RenderingControl", "SetVolume", {"DesiredVolume": "77"})
    assert backend.calls[-1] == ("set_volume", 77)
    fields = dict(eng.handle_soap("RenderingControl", "GetVolume", {}))
    assert fields["CurrentVolume"] == "77"
    eng.handle_soap("RenderingControl", "SetVolume", {"DesiredVolume": "300"})
    assert eng.state.volume == 100
    eng.handle_soap("RenderingControl", "SetMute", {"DesiredMute": "1"})
    assert backend.calls[-1] == ("set_mute", True)
    assert dict(eng.handle_soap("RenderingControl", "GetMute", {}))["CurrentMute"] == "1"


def test_invalid_action_raises(engine):
    eng, _ = engine
    with pytest.raises(UpnpError) as exc:
        eng.handle_soap("AVTransport", "NoSuchAction", {})
    assert exc.value.code == 401
    assert dict(eng.handle_soap("ConnectionManager", "GetProtocolInfo", {}))["Sink"] == SINK_PROTOCOL_INFO


def test_end_of_media_with_next_autoplays(engine):
    eng, backend = engine
    eng.handle_soap("AVTransport", "SetAVTransportURI", {"CurrentURI": "http://ph/a.mp3"})
    eng.handle_soap("AVTransport", "SetNextAVTransportURI", {
        "NextURI": "http://ph/b.mp3", "NextURIMetaData": DIDL_SAMPLE,
    })
    eng.on_end_of_media()
    assert eng.state.uri == "http://ph/b.mp3"
    assert backend.calls[-1] == ("open", "http://ph/b.mp3", True)
    assert eng.display_state() == "PLAYING"
    assert eng.state.next_uri == ""


def test_end_of_media_without_next_stops(engine):
    eng, _ = engine
    eng.handle_soap("AVTransport", "SetAVTransportURI", {"CurrentURI": "http://ph/a.mp3"})
    eng.handle_soap("AVTransport", "Play", {})
    eng.on_end_of_media()
    assert eng.display_state() == "STOPPED"


def test_backend_state_sync(engine):
    eng, _ = engine
    eng.handle_soap("AVTransport", "SetAVTransportURI", {"CurrentURI": "http://ph/a.mp3"})
    eng.handle_soap("AVTransport", "Play", {})
    eng.on_backend_state("PAUSED_PLAYBACK")
    assert eng.state.transport_state == "PAUSED_PLAYBACK"
    eng.on_backend_error("boom")
    assert eng.state.transport_state == STOPPED
    assert eng.last_error == "boom"


def test_backend_metadata_fills_missing(engine):
    eng, _ = engine
    eng.handle_soap("AVTransport", "SetAVTransportURI", {"CurrentURI": "http://ph/a.mp3"})
    eng.on_backend_metadata("Track", "Artist", "Album")
    meta = eng.describe_media()
    assert meta.title == "Track" and meta.artist == "Artist" and meta.album == "Album"


# ------------------------------------------------------------- SOAP XML -----
def test_soap_response_shape():
    body = soap_response("GetVolume", "urn:x:service:RenderingControl:1", [("CurrentVolume", "50")])
    root = ET.fromstring(body)
    # 响应参数按 UPnP 约定是不带命名空间限定的子元素
    text = root.find(".//CurrentVolume")
    assert text is not None and text.text == "50"


def test_soap_fault_shape():
    body = soap_fault(701, "Transition not available")
    root = ET.fromstring(body)
    ns = {"u": "urn:schemas-upnp-org:control-1-0"}
    assert root.find(".//u:errorCode", ns).text == "701"
    assert root.find(".//u:errorDescription", ns).text == "Transition not available"


# ----------------------------------------------------------- dispatcher -----
def test_dispatcher_ok(engine):
    eng, backend = engine
    state = eng.state
    disp = SoapDispatcher(eng, state)
    soap = (
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
        '<u:Play xmlns:u="urn:schemas-upnp-org:service:AVTransport:1">'
        "<InstanceID>0</InstanceID><Speed>1</Speed></u:Play></s:Body></s:Envelope>"
    )
    code, body, _ = disp.dispatch(
        "/control/AVTransport", '"urn:schemas-upnp-org:service:AVTransport:1#Play"', soap
    )
    # 还没有媒体，Play 必然是 701
    assert code == 500
    assert b"701" in body

    soap = soap.replace("Play", "SetAVTransportURI").replace(
        "<u:SetAVTransportURI", "<u:SetAVTransportURI"
    )
    body_xml = (
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
        '<u:SetAVTransportURI xmlns:u="urn:schemas-upnp-org:service:AVTransport:1">'
        "<InstanceID>0</InstanceID><CurrentURI>http://ph/a.mp3</CurrentURI>"
        "<CurrentURIMetaData></CurrentURIMetaData>"
        "</u:SetAVTransportURI></s:Body></s:Envelope>"
    )
    code, body, ctype = disp.dispatch(
        "/control/AVTransport", '"urn:schemas-upnp-org:service:AVTransport:1#SetAVTransportURI"',
        body_xml,
    )
    assert code == 200 and b"SetAVTransportURIResponse" in body
    assert backend.calls[-1] == ("open", "http://ph/a.mp3", False)


def test_dispatcher_invalid_action(engine):
    eng, _ = engine
    disp = SoapDispatcher(eng, eng.state)
    body = (
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
        '<u:NoSuch xmlns:u="urn:schemas-upnp-org:service:AVTransport:1"/></s:Body></s:Envelope>'
    )
    code, resp, _ = disp.dispatch(
        "/control/AVTransport", '"urn:schemas-upnp-org:service:AVTransport:1#NoSuch"', body
    )
    assert code == 500 and b"401" in resp


def test_dispatcher_unknown_path(engine):
    eng, _ = engine
    disp = SoapDispatcher(eng, eng.state)
    code, _, _ = disp.dispatch("/nope", "", "")
    assert code == 404


def test_dispatcher_infers_action_without_header(engine):
    eng, _ = engine
    disp = SoapDispatcher(eng, eng.state)
    body = (
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
        '<u:GetVolume xmlns:u="urn:schemas-upnp-org:service:RenderingControl:1">'
        '<InstanceID>0</InstanceID><Channel>Master</Channel></u:GetVolume>'
        "</s:Body></s:Envelope>"
    )
    code, resp, _ = disp.dispatch("/control/RenderingControl", None, body)
    assert code == 200 and b"CurrentVolume" in resp


def test_gena_notify_queue_preserves_initial_and_event_order(engine):
    eng, _ = engine
    events = []
    done = threading.Event()

    def sender(callback, body, headers):
        events.append((headers["SEQ"], callback))
        if len(events) >= 3:
            done.set()

    disp = SoapDispatcher(eng, eng.state, notify_sender=sender)
    code, headers, _ = disp.subscribe("RenderingControl", "<http://receiver.test/notify>", 600)
    assert code == 200
    sid = headers["SID"]
    eng.state.set_volume(40)
    eng.state.set_volume(41)
    assert done.wait(2)
    assert [seq for seq, _ in events[:3]] == ["0", "1", "2"]
    assert all(callback == "http://receiver.test/notify" for _, callback in events[:3])
    assert disp.unsubscribe("RenderingControl", sid)[0] == 200
    disp.close()


def test_expired_subscription_cannot_be_renewed(engine):
    eng, _ = engine
    disp = SoapDispatcher(eng, eng.state)
    code, headers, _ = disp.subscribe("RenderingControl", "<http://receiver.test/notify>", 60)
    assert code == 200
    sid = headers["SID"]
    sub = eng.state.get_subscription(sid)
    sub.expires_at = 0
    assert eng.state.get_subscription(sid) is None
    assert disp.renew("RenderingControl", sid, 600)[0] == 412
    disp.close()
