import logging
import os
import sys

__version__ = "1.0.0"

APP_NAME = "MiniDLNA Renderer"
APP_ID = "MiniDLNA.Renderer"

logging.getLogger(__name__).addHandler(logging.NullHandler())


def resource_path(*parts: str) -> str:
    """返回只读资源路径，兼容源码运行与 PyInstaller 打包。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, *parts)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, *parts)
