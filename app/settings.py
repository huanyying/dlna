"""应用配置：保存在用户 AppData 下的 JSON 文件。"""
from __future__ import annotations

import json
import logging
import os
import uuid
from dataclasses import asdict, dataclass, field

from . import APP_NAME

log = logging.getLogger(__name__)


def config_dir() -> str:
    """配置目录：优先 AppData；不可写时退回到程序目录下的 .config。"""
    candidates = []
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME")
    if base:
        candidates.append(os.path.join(base, APP_NAME))
    candidates.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".config"))
    for path in candidates:
        try:
            os.makedirs(path, exist_ok=True)
            # 目录存在不代表可写（例如被 ACL 限制），实际探测一次
            probe = os.path.join(path, ".write-test")
            with open(probe, "w", encoding="utf-8") as fh:
                fh.write("ok")
            os.remove(probe)
            return path
        except OSError:
            continue
    return candidates[-1]


def config_path() -> str:
    return os.path.join(config_dir(), "settings.json")


@dataclass
class Settings:
    friendly_name: str = "MiniDLNA Renderer"
    bind_ip: str = ""
    port: int = 8099
    uuid: str = ""
    volume: int = 50
    muted: bool = False
    autostart_service: bool = True
    minimize_to_tray: bool = True
    theme: str = "dark"
    # 上次使用的窗口位置
    window_x: int = -1
    window_y: int = -1
    window_w: int = 0
    window_h: int = 0

    def __post_init__(self):
        if not self.uuid:
            self.uuid = str(uuid.uuid4())
        self.friendly_name = (self.friendly_name or "MiniDLNA Renderer").strip() or "MiniDLNA Renderer"
        self.port = int(self.port or 8099)
        if not 1024 <= self.port <= 65535:
            self.port = 8099
        self.volume = max(0, min(100, int(self.volume)))
        self.minimize_to_tray = bool(self.minimize_to_tray)
        self.autostart_service = bool(self.autostart_service)


def load_settings() -> Settings:
    path = config_path()
    if not os.path.exists(path):
        return Settings()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        known = {f for f in Settings.__dataclass_fields__}  # type: ignore[attr-defined]
        filtered = {k: v for k, v in (data or {}).items() if k in known}
        return Settings(**filtered)
    except (OSError, ValueError, TypeError) as exc:
        log.warning("读取配置失败，使用默认值: %s", exc)
        return Settings()


def save_settings(settings: Settings) -> bool:
    path = config_path()
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(asdict(settings), fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except OSError as exc:
        log.warning("保存配置失败: %s", exc)
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False
