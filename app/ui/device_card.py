"""设备信息卡片：显示接收端连接地址、状态、并给出手机投送提示。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QSizePolicy

from ..theme import Palette
from .icons import device_icon, phone_icon
from .widgets import Card, StatusPill, hbox, label, vbox


class DeviceCard(Card):
    """左侧“接收端”卡片。"""

    editClicked = Signal()

    def __init__(self, parent=None):
        super().__init__("DeviceCard", parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self.name_label = label("MiniDLNA Renderer", "DeviceName")
        self.name_label.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        self.addr_label = label("未启动", "DeviceAddr")
        self.addr_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.addr_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.pill = StatusPill("未启动", "idle")

        self.edit_button = QPushButton("设置")
        self.edit_button.setObjectName("IconButton")
        self.edit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit_button.clicked.connect(self.editClicked)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(10)
        header.addWidget(self.name_label, 0)
        header.addWidget(self.pill, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addStretch(1)
        header.addWidget(self.edit_button, 0)
        hint = label(
            "同一 Wi-Fi 下，在手机音乐 App 里打开 DLNA 投送，选择本设备名称即可播放。",
            "Faint", wrap=True,
        )
        layout = vbox(header, self.addr_label, hint, spacing=6)
        layout.setContentsMargins(16, 14, 16, 14)
        self.setLayout(layout)

    def set_device(self, name: str, addr: str) -> None:
        self.name_label.setText(name)
        self.addr_label.setText(addr)

    def set_state(self, running: bool, text: str = "") -> None:
        self.pill.set_status(text or ("运行中" if running else "未启动"), "playing" if running else "idle")

    def set_busy(self, busy: bool) -> None:
        self.edit_button.setEnabled(not busy)
