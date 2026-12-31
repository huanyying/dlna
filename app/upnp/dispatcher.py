"""SOAP 服务分发：把 HTTP POST 请求映射到引擎，并处理 GENA 事件。"""
from __future__ import annotations

import logging
import queue
import threading
import urllib.request
import uuid
from typing import Callable

from .constants import SERVICE_TYPES
from .engine import RendererEngine, UpnpError
from .soap import extract_args, parse_soap_action, soap_fault, soap_response
from .state import RendererState

log = logging.getLogger(__name__)

# 动作参数表：用于从请求体里提取参数
ACTION_ARGS: dict[str, dict[str, list[str]]] = {
    "AVTransport": {
        "SetAVTransportURI": ["InstanceID", "CurrentURI", "CurrentURIMetaData"],
        "SetNextAVTransportURI": ["InstanceID", "NextURI", "NextURIMetaData"],
        "Play": ["InstanceID", "Speed"],
        "Pause": ["InstanceID"],
        "Stop": ["InstanceID"],
        "Seek": ["InstanceID", "Unit", "Target"],
        "Next": ["InstanceID"],
        "Previous": ["InstanceID"],
        "GetTransportInfo": ["InstanceID"],
        "GetPositionInfo": ["InstanceID"],
        "GetMediaInfo": ["InstanceID"],
        "GetCurrentTransportActions": ["InstanceID"],
        "GetDeviceCapabilities": ["InstanceID"],
        "GetTransportSettings": ["InstanceID"],
    },
    "RenderingControl": {
        "GetVolume": ["InstanceID", "Channel"],
        "SetVolume": ["InstanceID", "Channel", "DesiredVolume"],
        "GetMute": ["InstanceID", "Channel"],
        "SetMute": ["InstanceID", "Channel", "DesiredMute"],
        "ListPresets": ["InstanceID"],
        "GetVolumeDBRange": ["InstanceID", "Channel"],
    },
    "ConnectionManager": {
        "GetProtocolInfo": [],
        "GetCurrentConnectionIDs": [],
        "GetCurrentConnectionInfo": ["ConnectionID"],
    },
}

# GENA 事件属性（LastChange 由变量字典拼装）
LASTCHANGE_EVENTS: dict[str, list[str]] = {
    "AVTransport": [
        "TransportState", "TransportStatus", "CurrentTrackDuration", "CurrentMediaDuration",
        "AVTransportURI", "AVTransportURIMetaData", "NextAVTransportURI", "NextAVTransportURIMetaData",
        "CurrentTrackURI", "CurrentTrackMetaData", "CurrentTrack",
    ],
    "RenderingControl": ["Volume", "Mute", "PresetNameList"],
    "ConnectionManager": ["SourceProtocolInfo", "SinkProtocolInfo", "CurrentConnectionIDs"],
}

EVENT_NS = {
    "AVTransport": "urn:schemas-upnp-org:metadata-1-0/AVT/",
    "RenderingControl": "urn:schemas-upnp-org:metadata-1-0/RCS/",
    "ConnectionManager": "urn:schemas-upnp-org:metadata-1-0/CM/",
}

# 高频或纯查询动作不写进活动面板，避免刷屏
QUIET_ACTIONS = {
    "GetTransportInfo", "GetPositionInfo", "GetMediaInfo", "GetCurrentTransportActions",
    "GetDeviceCapabilities", "GetTransportSettings", "GetVolume", "GetMute", "ListPresets",
    "GetVolumeDBRange", "GetProtocolInfo", "GetCurrentConnectionIDs", "GetCurrentConnectionInfo",
    "Next", "Previous",
}


def _event_xml(service: str, changes: dict, seq: int) -> bytes:
    """生成 GENA NOTIFY 的 Body：LastChange 或属性直出。"""
    from xml.sax.saxutils import escape

    if service in ("AVTransport", "RenderingControl"):
        attrs = " ".join(f'{k}="{escape(str(v))}"' for k, v in changes.items())
        body = (
            '<e:propertyset xmlns:e="urn:schemas-upnp-org:event-1-0">'
            "<e:property><LastChange>"
            '<Event xmlns="' + EVENT_NS[service] + '">'
            '<InstanceID val="0">' + attrs + "</InstanceID>"
            "</Event></LastChange></e:property></e:propertyset>"
        )
    else:
        props = "".join(
            f"<e:property><{k}>{escape(str(v))}</{k}></e:property>" for k, v in changes.items()
        )
        body = (
            '<e:propertyset xmlns:e="urn:schemas-upnp-org:event-1-0">'
            + props
            + "</e:propertyset>"
        )
    return body.encode("utf-8")


class SoapDispatcher:
    """处理 SOAP 动作分发，并在状态变化时向 GENA 订阅端发送 NOTIFY。"""

    def __init__(self, engine: RendererEngine, state: RendererState, *, notify_sender=None):
        self.engine = engine
        self.state = state
        self._connected = False
        self._notify_sender = notify_sender
        self._notify_queue: queue.Queue[tuple[object, dict, bool] | None] = queue.Queue(maxsize=256)
        self._enqueue_lock = threading.Lock()
        self._lifecycle_lock = threading.RLock()
        self._closed = False
        self._notify_stop = threading.Event()
        self._notify_thread: threading.Thread | None = None
        self._start_notify_worker()
        self.on_action = None  # Callable[[str, str, str, str], None]：service, action, peer, detail
        self.open()

    def open(self) -> None:
        """开始监听状态变化（重复调用安全）。"""
        with self._lifecycle_lock:
            self._closed = False
            if self._notify_stop.is_set():
                while True:
                    try:
                        self._notify_queue.get_nowait()
                    except queue.Empty:
                        break
                self._notify_stop = threading.Event()
                self._start_notify_worker()
            if not self._connected:
                self.state.add_listener(self._on_state_change)
                self._connected = True

    def _start_notify_worker(self) -> None:
        self._notify_thread = threading.Thread(
            target=self._notify_worker, name="gena-notify", daemon=True
        )
        self._notify_thread.start()

    def close(self) -> None:
        """解除对状态的监听，避免服务重启后重复响应。"""
        with self._lifecycle_lock:
            self._closed = True
            if self._connected:
                self.state.remove_listener(self._on_state_change)
                self._connected = False
            self.state.clear_subscriptions()
            self._notify_stop.set()
            try:
                self._notify_queue.put_nowait(None)
            except queue.Full:
                pass
            if self._notify_thread and self._notify_thread.is_alive() and threading.current_thread() is not self._notify_thread:
                self._notify_thread.join(timeout=1.0)

    # -- SOAP -------------------------------------------------------------
    def dispatch(
        self,
        path: str,
        soap_action_header: str | None,
        body: str,
        peer: str = "",
    ) -> tuple[int, bytes, str]:
        """返回 (HTTP 状态码, 响应体, Content-Type)。"""
        service = self._service_from_path(path)
        if not service:
            return 404, b"not found", "text/plain; charset=utf-8"
        _, action = parse_soap_action(soap_action_header)
        if not action:
            # 有些客户端不发送 SOAPACTION 头：从 Body 的第一个元素推断
            action = self._action_from_body(body)
        if not action:
            return 400, soap_fault(401, "Invalid Action"), "text/xml; charset=utf-8"
        wanted = ACTION_ARGS.get(service, {}).get(action)
        if wanted is None:
            return 500, soap_fault(401, f"Invalid Action: {action}"), "text/xml; charset=utf-8"
        args = extract_args(body, wanted)
        detail = self._describe_action(action, args)
        try:
            fields = self.engine.handle_soap(service, action, args)
        except UpnpError as exc:
            self._notify_action(service, action, peer, f"{detail}（失败：{exc.description}）")
            return 500, soap_fault(exc.code, exc.description), "text/xml; charset=utf-8"
        except Exception:
            log.exception("SOAP %s/%s failed", service, action)
            self._notify_action(service, action, peer, f"{detail}（内部错误）")
            return 500, soap_fault(501, "Action Failed"), "text/xml; charset=utf-8"
        if action not in QUIET_ACTIONS:
            self._notify_action(service, action, peer, detail)
        response = soap_response(action, SERVICE_TYPES[service], fields)
        return 200, response, "text/xml; charset=utf-8"

    def _notify_action(self, service: str, action: str, peer: str, detail: str) -> None:
        callback = self.on_action
        if callback:
            try:
                callback(service, action, peer, detail)
            except Exception:
                pass

    @staticmethod
    def _describe_action(action: str, args: dict) -> str:
        """给活动日志一句人类可读的描述。"""
        if action == "SetAVTransportURI":
            import urllib.parse

            uri = args.get("CurrentURI", "")
            path = urllib.parse.unquote(urllib.parse.urlparse(uri).path)
            name = path.rsplit("/", 1)[-1] if path else uri
            return f"收到推送：{name or uri[:60]}"
        if action == "SetNextAVTransportURI":
            return "设置下一首"
        if action == "Play":
            return "开始播放"
        if action == "Pause":
            return "暂停"
        if action == "Stop":
            return "停止"
        if action == "Seek":
            return f"跳转到 {args.get('Target', '')}"
        if action == "SetVolume":
            return f"调整音量到 {args.get('DesiredVolume', '')}%"
        if action == "SetMute":
            mute = (args.get("DesiredMute", "0") or "0").lower() in ("1", "true", "yes")
            return "静音" if mute else "取消静音"
        return action

    @staticmethod
    def _service_from_path(path: str) -> str | None:
        if path.endswith("/AVTransport"):
            return "AVTransport"
        if path.endswith("/RenderingControl"):
            return "RenderingControl"
        if path.endswith("/ConnectionManager"):
            return "ConnectionManager"
        return None

    @staticmethod
    def _action_from_body(body: str) -> str:
        import re

        m = re.search(r"<(?:\w+:)?Body[^>]*>\s*<(?:\w+:)?(\w+)", body)
        return m.group(1) if m else ""

    # -- GENA 订阅 --------------------------------------------------------
    def subscribe(self, service: str, callback: str, timeout: int) -> tuple[int, dict[str, str], bytes]:
        """处理 SUBSCRIBE。返回 (状态码, 头部, body)。"""
        if self._closed or not callback:
            return 412, {"Content-Length": "0"}, b""
        with self._enqueue_lock:
            if self._closed:
                return 412, {"Content-Length": "0"}, b""
            sub = self.state.add_subscription(service, callback, timeout)
            if not self._enqueue_notify(sub, self._initial_vars(service), initial=True):
                self.state.remove_subscription(sub.sid)
                return 503, {"Content-Length": "0"}, b""
        headers = {
            "SID": sub.sid,
            "TIMEOUT": f"Second-{sub.timeout}",
            "Content-Length": "0",
        }
        # 订阅成功后立即发送一次初始事件（UPnP 要求 SEQ=0）
        return 200, headers, b""

    def renew(self, service: str, sid: str, timeout: int) -> tuple[int, dict[str, str], bytes]:
        sub = self.state.renew_subscription(sid, timeout)
        if not sub or sub.service != service:
            return 412, {"Content-Length": "0"}, b""
        return 200, {"SID": sub.sid, "TIMEOUT": f"Second-{sub.timeout}", "Content-Length": "0"}, b""

    def unsubscribe(self, service: str, sid: str) -> tuple[int, dict[str, str], bytes]:
        sub = self.state.get_subscription(sid)
        if sub and sub.service == service and self.state.remove_subscription(sid):
            return 200, {"Content-Length": "0"}, b""
        return 412, {"Content-Length": "0"}, b""

    def _initial_vars(self, service: str) -> dict:
        snap = self.state.snapshot()
        if service == "AVTransport":
            return {"TransportState": snap["transport_state"], "CurrentTrackURI": snap["track_uri"]}
        if service == "RenderingControl":
            return {"Volume": snap["volume"], "Mute": "1" if snap["mute"] else "0"}
        from .constants import SINK_PROTOCOL_INFO

        return {"SinkProtocolInfo": SINK_PROTOCOL_INFO, "CurrentConnectionIDs": "0"}

    def _on_state_change(self, service: str, variables: dict) -> None:
        # 状态回调可能来自任意线程；NOTIFY 在后台线程发送
        changes = {k: v for k, v in variables.items() if k in LASTCHANGE_EVENTS.get(service, [])}
        if not changes:
            return
        with self._enqueue_lock:
            if self._closed:
                return
            subs = self.state.subscriptions_for(service)
            for sub in subs:
                self._enqueue_notify(sub, changes)

    def _enqueue_notify(self, sub, changes: dict, *, initial: bool = False) -> bool:
        if self._closed or self._notify_stop.is_set():
            return False
        try:
            self._notify_queue.put_nowait((sub, dict(changes), initial))
            return True
        except queue.Full:
            log.warning("GENA 通知队列已满，取消订阅 %s", sub.sid)
            self.state.remove_subscription(sub.sid)
            return False

    def _notify_worker(self) -> None:
        while not self._notify_stop.is_set():
            try:
                job = self._notify_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if job is None:
                continue
            if self._closed:
                continue
            sub, changes, initial = job
            seq = self.state.claim_notification(sub, initial=initial)
            if seq is not None and not self._closed:
                self._send_notify(sub, changes, seq)

    def _send_notify(self, sub, changes: dict, seq: int) -> None:
        xml = _event_xml(sub.service, changes, seq)
        callbacks = [c.strip() for c in sub.callback.split("<") if c.strip()]
        if not callbacks:
            return
        callback = callbacks[0].strip("<> ")
        if not (callback.startswith("http://") or callback.startswith("https://")):
            return
        headers = {
            "CONTENT-TYPE": 'text/xml; charset="utf-8"',
            "NT": "upnp:event",
            "NTS": "upnp:propchange",
            "SID": sub.sid,
            "SEQ": str(seq),
        }
        try:
            if self._notify_sender is not None:
                self._notify_sender(callback, xml, headers)
                return
            request = urllib.request.Request(callback, data=xml, headers=headers, method="NOTIFY")
            with urllib.request.urlopen(request, timeout=3) as response:
                response.read(64)
        except Exception as exc:
            log.debug("GENA NOTIFY to %s failed: %s", callback, exc)
