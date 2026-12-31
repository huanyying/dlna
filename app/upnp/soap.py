"""UPnP SOAP 请求解析与响应构造。"""
from __future__ import annotations

import re
from xml.sax.saxutils import escape

SOAP_ENV = "http://schemas.xmlsoap.org/soap/envelope/"

# 常见 UPnP 错误码
ERR_INVALID_ACTION = 401
ERR_INVALID_ARGS = 402
ERR_ACTION_FAILED = 501
ERR_TRANSITION_NOT_AVAILABLE = 701
ERR_SEEK_MODE_NOT_SUPPORTED = 710
ERR_ILLEGAL_SEEK_TARGET = 711


def parse_soap_action(soapaction: str | None) -> tuple[str, str]:
    """``"urn:...:service:AVTransport:1#Play"`` -> (service, action)。"""
    raw = (soapaction or "").strip().strip('"')
    if "#" in raw:
        service, action = raw.rsplit("#", 1)
        return service, action.strip()
    return raw, ""


def extract_args(body: str, wanted: list[str]) -> dict[str, str]:
    """从 SOAP Body 中提取动作参数（按本地名，忽略命名空间）。"""
    args: dict[str, str] = {}
    for name in wanted:
        m = re.search(
            rf'<(?:\w+:)?{re.escape(name)}(?:\s[^>]*)?>(.*?)</(?:\w+:)?{re.escape(name)}>',
            body,
            re.S,
        )
        if m:
            value = m.group(1)
            # 反转义常见的 XML 实体
            value = (
                value.replace("&lt;", "<")
                .replace("&gt;", ">")
                .replace("&quot;", '"')
                .replace("&apos;", "'")
                .replace("&amp;", "&")
            )
            args[name] = value
    return args


def soap_response(action: str, service_type: str, fields: list[tuple[str, str]] | None = None) -> bytes:
    """构造成功的 SOAP 响应。字段值会被 XML 转义。"""
    inner = "".join(f"<{k}>{escape(str(v))}</{k}>" for k, v in (fields or []))
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
        "<s:Body>"
        f'<u:{action}Response xmlns:u="{escape(service_type)}">{inner}</u:{action}Response>'
        "</s:Body></s:Envelope>"
    ).encode("utf-8")


def soap_fault(code: int, description: str) -> bytes:
    """构造 SOAP Fault。UPnP 要求 faultcode/faultstring 的特定格式。"""
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
        "<s:Body><s:Fault>"
        "<faultcode>s:Client</faultcode>"
        "<faultstring>UPnPError</faultstring>"
        "<detail>"
        '<UPnPError xmlns="urn:schemas-upnp-org:control-1-0">'
        f"<errorCode>{code}</errorCode>"
        f"<errorDescription>{escape(description)}</errorDescription>"
        "</UPnPError></detail>"
        "</s:Fault></s:Body></s:Envelope>"
    ).encode("utf-8")
