"""程序入口：创建 Qt 应用、主窗口并启动接收端。"""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import sys

from . import APP_NAME, APP_ID, __version__


def configure_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S")
    root = logging.getLogger()
    root.setLevel(level)
    if not root.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(fmt)
        root.addHandler(handler)
    # 可选：把日志写到用户目录，便于排查手机搜不到的问题
    try:
        from .settings import config_dir

        path = os.path.join(config_dir(), "renderer.log")
        file_handler = logging.handlers.RotatingFileHandler(
            path, maxBytes=512 * 1024, backupCount=2, encoding="utf-8"
        )
        file_handler.setFormatter(fmt)
        root.addHandler(file_handler)
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MiniDLNA Renderer")
    parser.add_argument("--ip", help="绑定网卡 IP（覆盖设置）")
    parser.add_argument("--port", type=int, help="HTTP 端口（覆盖设置）")
    parser.add_argument("--name", help="设备名称（覆盖设置）")
    parser.add_argument("--no-autostart", action="store_true", help="启动时不自动开启接收端")
    parser.add_argument("--verbose", action="store_true", help="输出调试日志")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    args = parser.parse_args(argv)

    configure_logging(args.verbose)

    from PySide6.QtWidgets import QApplication, QMessageBox

    # 让任务栏使用我们的 AppUserModelID，避免显示成 python.exe
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass

    app = QApplication(sys.argv[:1])

    from .single_instance import SingleInstance

    instance = SingleInstance()
    if instance.already_running:
        # 已有实例在运行：直接提示并退出，避免抢占端口和 SSDP
        QMessageBox.information(None, APP_NAME, "MiniDLNA Renderer 已经在运行了。\n请在任务栏或系统托盘中查看。")
        instance.release()
        return 0
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName("MiniDLNA")
    app.setQuitOnLastWindowClosed(True)

    from .theme import apply_theme

    apply_theme(app)

    from .settings import load_settings, save_settings
    from .ui.main_window import MainWindow

    settings = load_settings()
    if args.ip:
        settings.bind_ip = args.ip
    if args.port:
        settings.port = int(args.port)
    if args.name:
        settings.friendly_name = args.name
    if args.no_autostart:
        settings_autostart = False
    else:
        settings_autostart = settings.autostart_service

    window = MainWindow(settings)
    window.show()
    # 非阻塞地检测网卡，避免首帧被 PowerShell 拖慢
    window.refresh_adapters_async()
    if settings_autostart:
        # 确保界面已经显示（包括深色标题栏）后再启动接收端
        from PySide6.QtCore import QTimer

        QTimer.singleShot(120, window.start_service)
    save_settings(settings)
    try:
        return app.exec()
    finally:
        instance.release()
