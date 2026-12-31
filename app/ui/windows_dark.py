"""Windows 深色标题栏：调用 DWM 的 DWMWA_USE_IMMERSIVE_DARK_MODE。"""
from __future__ import annotations

import ctypes
import sys

DWMWA_USE_IMMERSIVE_DARK_MODE = 20


def apply_dark_titlebar(window) -> bool:
    """把窗口标题栏切换为深色（Windows 10 2004+ / Windows 11）。"""
    if sys.platform != "win32":
        return False
    try:
        hwnd = int(window.winId())
        value = ctypes.c_int(1)
        result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(DWMWA_USE_IMMERSIVE_DARK_MODE),
            ctypes.byref(value),
            ctypes.sizeof(value),
        )
        return result == 0
    except Exception:
        return False
