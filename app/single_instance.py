"""单实例：用命名互斥体防止同时运行两个接收端。"""
from __future__ import annotations

import sys

MUTEX_NAME = "Global\\MiniDLNARenderer_SingleInstance_Mutex"


class SingleInstance:
    """Windows 命名互斥体封装；非 Windows 平台始终返回可用。"""

    def __init__(self, name: str = MUTEX_NAME):
        self.name = name
        self._handle = None
        self.already_running = False
        if sys.platform != "win32":
            return
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        self._handle = kernel32.CreateMutexW(None, False, self.name)
        self.already_running = kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS

    def release(self) -> None:
        if self._handle and sys.platform == "win32":
            import ctypes

            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self._handle))
            self._handle = None
