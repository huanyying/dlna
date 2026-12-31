"""设置文件的读写与容错测试。"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import settings as settings_mod  # noqa: E402
from app.settings import Settings, load_settings, save_settings  # noqa: E402


@pytest.fixture()
def temp_config(request, monkeypatch):
    import shutil
    from pathlib import Path

    # 使用项目内的临时目录并直接创建（避免受系统临时目录权限影响）
    base = Path(__file__).resolve().parent.parent / ".scratch" / "cfg-tests"
    base.mkdir(parents=True, exist_ok=True)
    tmp = base / request.node.name
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings_mod, "config_dir", lambda: str(tmp))
    monkeypatch.setattr(settings_mod, "config_path", lambda: str(tmp / "settings.json"))
    yield tmp
    shutil.rmtree(tmp, ignore_errors=True)


def test_defaults():
    s = Settings()
    assert s.friendly_name == "MiniDLNA Renderer"
    assert s.port == 8099
    assert s.uuid
    assert 0 <= s.volume <= 100
    # 两次默认值 UUID 应不同
    assert Settings().uuid != Settings().uuid


def test_uuid_is_persisted(temp_config):
    s = Settings()
    assert save_settings(s)
    loaded = load_settings()
    assert loaded.uuid == s.uuid


def test_save_and_load_roundtrip(temp_config):
    s = Settings(
        friendly_name="客厅音箱", bind_ip="192.168.1.50", port=9000,
        volume=73, muted=True, minimize_to_tray=False,
    )
    assert save_settings(s)
    loaded = load_settings()
    assert loaded.friendly_name == "客厅音箱"
    assert loaded.bind_ip == "192.168.1.50"
    assert loaded.port == 9000
    assert loaded.volume == 73
    assert loaded.muted is True
    assert loaded.minimize_to_tray is False


def test_invalid_values_are_sanitized(temp_config):
    s = Settings(port=80, volume=500)
    assert s.port == 8099
    assert s.volume == 100
    s = Settings(friendly_name="   ")
    assert s.friendly_name == "MiniDLNA Renderer"


def test_load_missing_file_returns_defaults(temp_config):
    loaded = load_settings()
    assert loaded.friendly_name == "MiniDLNA Renderer"


def test_load_corrupt_file_returns_defaults(temp_config):
    try:
        (temp_config / "settings.json").write_text("{not json", encoding="utf-8")
    except OSError:
        pytest.skip("当前环境对临时文件写入受限")
    loaded = load_settings()
    assert loaded.friendly_name == "MiniDLNA Renderer"


def test_load_ignores_unknown_keys(temp_config):
    try:
        (temp_config / "settings.json").write_text(
            json.dumps({"friendly_name": "X", "unknown_key": 1}), encoding="utf-8"
        )
    except OSError:
        pytest.skip("当前环境对临时文件写入受限")
    loaded = load_settings()
    assert loaded.friendly_name == "X"


def test_save_is_atomic_and_leaves_no_tmp(temp_config):
    save_settings(Settings(friendly_name="A"))
    assert not (temp_config / "settings.json.tmp").exists()
