"""测试用：局域网网卡枚举与适配器排序（含 PowerShel 输出解析）。"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.netutil import (  # noqa: E402
    Adapter,
    parse_adapter_json,
    rank_adapters,
    recommend_adapter,
)

SAMPLE = json.dumps([
    {"name": "VMware Network Adapter VMnet8", "ip": "192.168.128.1", "prefix": 24, "gateway": ""},
    {"name": "以太网", "ip": "192.168.1.107", "prefix": 24, "gateway": "192.168.1.1"},
    {"name": "Tailscale", "ip": "100.100.1.2", "prefix": 32, "gateway": ""},
    {"name": "WLAN", "ip": "192.168.50.20", "prefix": 24, "gateway": "192.168.50.1"},
    {"name": "蓝牙网络连接", "ip": "192.168.60.2", "prefix": 24, "gateway": ""},
])


def test_parse_adapter_json():
    adapters = parse_adapter_json(SAMPLE)
    assert len(adapters) == 5
    assert adapters[0].name == "VMware Network Adapter VMnet8"
    assert adapters[1].gateway == "192.168.1.1"


def test_parse_adapter_json_handles_single_object():
    adapters = parse_adapter_json(json.dumps({"name": "以太网", "ip": "10.0.0.5", "prefix": 24, "gateway": ""}))
    assert len(adapters) == 1
    assert adapters[0].ip == "10.0.0.5"


def test_parse_adapter_json_invalid_input():
    assert parse_adapter_json("") == []
    assert parse_adapter_json("not json") == []
    assert parse_adapter_json(json.dumps([{"ip": ""}, {"name": "no ip"}])) == []


def test_parse_dedupes_ips():
    payload = json.dumps([
        {"name": "A", "ip": "192.168.1.5", "prefix": 24, "gateway": ""},
        {"name": "B", "ip": "192.168.1.5", "prefix": 24, "gateway": ""},
    ])
    assert len(parse_adapter_json(payload)) == 1


def test_rank_adapters_prefers_gateway_and_physical():
    adapters = [
        Adapter("VMware Network Adapter VMnet8", "192.168.128.1"),
        Adapter("以太网", "192.168.1.107", gateway="192.168.1.1"),
        Adapter("Tailscale", "100.100.1.2"),
        Adapter("WLAN", "192.168.50.20", gateway="192.168.50.1"),
    ]
    ranked = rank_adapters(adapters)
    # 有网关、非虚拟的排在最前
    assert ranked[0].name in ("以太网", "WLAN")
    assert all("Tailscale" not in a.name and "VMware" not in a.name for a in ranked[:2])


def test_recommend_adapter_respects_preferred():
    adapters = [
        Adapter("以太网", "192.168.1.107", gateway="192.168.1.1"),
        Adapter("WLAN", "192.168.50.20", gateway="192.168.50.1"),
    ]
    assert recommend_adapter(adapters, "192.168.50.20").name == "WLAN"
    assert recommend_adapter(adapters, "") is not None
    assert recommend_adapter([], "") is None


def test_adapter_label_and_flags():
    adapter = Adapter("WLAN", "192.168.50.20", gateway="192.168.50.1")
    assert adapter.label == "WLAN  ·  192.168.50.20"
    assert not adapter.is_virtual
    assert not adapter.is_link_local
    assert Adapter("蓝牙网络连接", "169.254.1.2").is_virtual
    assert Adapter("x", "169.254.1.2").is_link_local
