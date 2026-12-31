"""主窗口：把 UI 用户意图与 RuntimeController 读模型连接起来。"""
from __future__ import annotations

import logging

from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QMainWindow,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QHBoxLayout,
    QMenu,
    QMessageBox,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, __version__
from ..netutil import Adapter
from ..runtime import RuntimeController
from ..settings import Settings, load_settings, save_settings
from ..theme import Palette
from .activity_panel import ActivityPanel
from .device_card import DeviceCard
from .icons import app_icon
from .player_card import PlayerCard
from .settings_dialog import SettingsDialog

log = logging.getLogger(__name__)


def _fmt_duration(seconds: float) -> str:
    seconds = max(0, int(seconds or 0))
    if seconds >= 3600:
        return f"{seconds // 3600}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}"
    return f"{seconds // 60}:{seconds % 60:02d}"


class MainWindow(QMainWindow):
    """窗口层只管理 widgets、菜单/托盘和读模型投影。

    网络监听、播放引擎、设置应用和 adapter 线程均由 RuntimeController 拥有。
    """

    log_requested = Signal(str)
    playlist_changed = Signal()
    def __init__(self, settings: Settings | None = None, runtime: RuntimeController | None = None):
        super().__init__()
        self.runtime = runtime or RuntimeController(settings or load_settings(), parent=self)
        self.settings = self.runtime.settings
        self._snapshot = self.runtime.snapshot()
        self._adapters: list[Adapter] = list(self.runtime.adapters)
        self._tray_hint_shown = False
        self._really_quit = False

        self._build_ui()
        self._build_menu()
        self._wire_signals()

        self.log_requested.connect(self.activity_panel.add_line)
        self.runtime.snapshot_changed.connect(self._on_runtime_snapshot)
        self.runtime.activity.connect(self.log_requested.emit)
        self.runtime.service_changed.connect(self._on_service_changed)
        self.runtime.error.connect(self._on_runtime_error)
        self.runtime.adapters_ready.connect(self._on_adapters_ready)
        self.runtime.backend_ready.connect(self._on_backend_ready)
        self.runtime.playlist.add_listener(self.playlist_changed.emit)
        self.playlist_changed.connect(self._refresh_playlist)
        self.remove_track_button.clicked.connect(self._remove_selected_item)
        self.clear_playlist_button.clicked.connect(self.runtime.playlist.clear)

        self._sync_timer = QTimer(self)
        self._sync_timer.setSingleShot(True)
        self._sync_timer.setInterval(80)
        self._sync_timer.timeout.connect(self._sync_ui)

        self.restore_geometry_from_settings()
        self._sync_ui()
        self.log_requested.emit(f"Android 配对码：{self.runtime.control_api.pairing_code}")
        self._refresh_playlist()
        from .windows_dark import apply_dark_titlebar

        QTimer.singleShot(0, lambda: apply_dark_titlebar(self))

    # -- widgets -----------------------------------------------------------
    def _build_ui(self) -> None:
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon(256))
        self.setMinimumSize(760, 620)
        if self.settings.window_w >= 760 and self.settings.window_h >= 620:
            self.resize(self.settings.window_w, self.settings.window_h)
        else:
            self.resize(880, 680)

        root = QWidget()
        root.setObjectName("RootFrame")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(12)
        self.device_card = DeviceCard()
        self.player_card = PlayerCard()
        self.activity_panel = ActivityPanel()
        self.playlist_list = QListWidget()
        self.playlist_list.setMaximumHeight(150)
        self.playlist_list.itemDoubleClicked.connect(self._play_selected_item)
        self.remove_track_button = QPushButton("删除所选")
        self.clear_playlist_button = QPushButton("清空列表")
        queue_actions = QHBoxLayout()
        queue_actions.addWidget(self.remove_track_button)
        queue_actions.addWidget(self.clear_playlist_button)
        layout.addWidget(self.device_card)
        layout.addWidget(self.player_card)
        layout.addWidget(self.playlist_list)
        layout.addLayout(queue_actions)
        layout.addWidget(self.activity_panel, 1)

        self.tray: QSystemTrayIcon | None = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(app_icon(64), self)
            self.tray.setToolTip(APP_NAME)
            self.tray.activated.connect(self._on_tray_activated)
            menu = QMenu(self)
            menu.addAction("显示主窗口", self._show_from_tray)
            menu.addSeparator()
            menu.addAction("退出", self.quit_application)
            self.tray.setContextMenu(menu)
            self.tray.show()

    def _build_menu(self) -> None:
        bar = self.menuBar()
        bar.setStyleSheet(
            f"QMenuBar {{ background: {Palette.bg}; color: {Palette.text_dim}; }}"
            "QMenuBar::item { padding: 4px 10px; }"
            f"QMenuBar::item:selected {{ background: {Palette.surface_alt}; color: {Palette.text}; }}"
        )
        file_menu = bar.addMenu("文件(&F)")
        file_menu.addAction("设置(&S)…", self.open_settings, QKeySequence("Ctrl+,"))
        file_menu.addAction("重启接收端(&R)", self.restart_service)
        file_menu.addSeparator()
        file_menu.addAction("退出(&Q)", self.quit_application, QKeySequence("Ctrl+Q"))
        help_menu = bar.addMenu("帮助(&H)")
        help_menu.addAction("关于(&A)", self._show_about)

    def _wire_signals(self) -> None:
        self.device_card.editClicked.connect(self.open_settings)
        self.player_card.playPauseClicked.connect(self.runtime.play_pause)
        self.player_card.stopClicked.connect(self.runtime.stop_playback)
        self.player_card.seekRequested.connect(self.runtime.seek)
        self.player_card.volumeChanged.connect(self.runtime.set_volume)
        self.player_card.muteToggled.connect(self.runtime.set_mute)

    # -- runtime events/read model ----------------------------------------
    def refresh_adapters_async(self) -> None:
        self.runtime.refresh_adapters()

    def _on_adapters_ready(self, adapters) -> None:
        self._adapters = list(adapters or [])
        self.settings = self.runtime.settings
        self._sync_device_card()

    def _on_runtime_snapshot(self, snapshot: dict) -> None:
        self._snapshot = snapshot
        self.settings = self.runtime.settings
        self._schedule_sync()

    def _on_service_changed(self, running: bool, message: str) -> None:
        self._snapshot = self.runtime.snapshot()
        self._schedule_sync()

    def _on_runtime_error(self, message: str) -> None:
        self.log_requested.emit(f"运行时错误：{message}")

    def _on_backend_ready(self, backend) -> None:
        backend.cover_changed.connect(self.player_card.show_cover)
        backend.metadata_changed.connect(lambda *_: self._schedule_sync())

    def _schedule_sync(self) -> None:
        if not self._sync_timer.isActive():
            self._sync_timer.start()

    def _sync_ui(self) -> None:
        snap = self._snapshot
        state = snap.get("display_state", "IDLE")
        if state == "STOPPED" and snap.get("error"):
            state = "ERROR"
        self.player_card.set_state(state, snap.get("error", ""))

        if snap.get("uri"):
            artist = " · ".join(p for p in (snap.get("artist", ""), snap.get("album", "")) if p)
            if not artist:
                artist = snap.get("mime", "") or "音频"
            source = ["网络流"]
            mime = snap.get("mime", "").split(":")[0].strip()
            if mime and "/" in mime:
                source.append(mime)
            if snap.get("duration", 0) > 0:
                source.append(_fmt_duration(snap["duration"]))
            self.player_card.set_track(snap.get("title") or "未知曲目", artist, "", " · ".join(source))
        else:
            self.player_card.set_track("", "", "")
        self.player_card.set_times(snap.get("position", 0), snap.get("duration", 0))
        self.player_card.set_volume(snap.get("volume", self.settings.volume), snap.get("mute", self.settings.muted))
        self._sync_device_card()

    def _refresh_playlist(self) -> None:
        playlist = self.runtime.playlist.snapshot()
        self.playlist_list.clear()
        for row in playlist["items"]:
            label = " · ".join(part for part in (row["title"], row["artist"]) if part)
            item = QListWidgetItem(label)
            item.setData(256, row["id"])
            if row["id"] == playlist["current_id"]:
                item.setText("▶ " + item.text())
            self.playlist_list.addItem(item)

    def _play_selected_item(self, item) -> None:
        selected = self.runtime.playlist.select(item.data(256))
        if selected:
            self.runtime._play_item(selected)

    def _remove_selected_item(self) -> None:
        item = self.playlist_list.currentItem()
        if item:
            self.runtime.playlist.remove(item.data(256))

    def _sync_device_card(self) -> None:
        snap = self._snapshot
        self.device_card.set_device(
            snap["device_name"],
            f"http://{snap['bind_ip']}:{snap['port']}/description.xml" if snap["bind_ip"] else "尚未选择网卡",
        )
        self.device_card.set_state(snap["running"], "运行中" if snap["running"] else "未启动")

    # -- runtime commands --------------------------------------------------
    def start_service(self) -> bool:
        return self.runtime.start()

    def stop_service(self, manual: bool = True) -> None:
        if not self.runtime.running:
            return
        self.runtime.stop()
        if manual:
            self.log_requested.emit("DLNA 接收端已停止")

    def restart_service(self) -> None:
        if self.runtime.restart():
            self.log_requested.emit("接收端已重启")

    # -- settings ----------------------------------------------------------
    def open_settings(self) -> None:
        dialog = SettingsDialog(self.settings, self._adapters, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        new_settings = dialog.result_settings()
        # Runtime owns persistence and application as one ordered operation.
        applied = self.runtime.apply_settings(new_settings)
        if not applied:
            if self.runtime.settings is self.settings:
                QMessageBox.warning(self, "设置未保存", "配置文件写入失败；原设置保持不变。")
                return
            QMessageBox.warning(self, "重启失败", "设置已保存，但 DLNA 接收端未能启动。请检查端口与网卡。")
        self.settings = self.runtime.settings
        self._snapshot = self.runtime.snapshot()
        self._sync_ui()
        self.log_requested.emit("设置已保存并应用" if applied else "设置已保存；接收端启动失败")

    # -- tray/window -------------------------------------------------------
    def _show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self._show_from_tray()

    def quit_application(self) -> None:
        self._really_quit = True
        self._sync_timer.stop()
        if self.tray:
            self.tray.hide()
        self.close()

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            "关于",
            f"<b>{APP_NAME}</b> {__version__}<br>UPnP/DLNA 音频接收端<br><br>"
            "让手机可以把音乐投送到这台电脑。<br>基于 Qt 6 (PySide6) 与 QtMultimedia。",
        )

    def restore_geometry_from_settings(self) -> None:
        if self.settings.window_x >= 0 and self.settings.window_y >= 0:
            self.move(self.settings.window_x, self.settings.window_y)

    def _save_geometry(self) -> None:
        self.settings.window_x = max(0, self.x())
        self.settings.window_y = max(0, self.y())
        self.settings.window_w = self.width()
        self.settings.window_h = self.height()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.tray and self.settings.minimize_to_tray and not self._really_quit:
            event.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self.tray.showMessage(
                    APP_NAME,
                    "仍在后台运行，点击托盘图标可以重新打开。",
                    QSystemTrayIcon.MessageIcon.Information,
                    2500,
                )
            return
        self._save_geometry()
        self.runtime.settings.window_x = self.settings.window_x
        self.runtime.settings.window_y = self.settings.window_y
        self.runtime.settings.window_w = self.settings.window_w
        self.runtime.settings.window_h = self.settings.window_h
        save_settings(self.runtime.settings)
        self.runtime.close()
        if self.tray:
            self.tray.hide()
        super().closeEvent(event)
