"""设置对话框：设备名称、网卡/IP、端口、播放与行为选项。"""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..netutil import Adapter
from ..settings import Settings
from .widgets import label


class SettingsDialog(QDialog):
    """返回新的 Settings 对象；取消返回 None。"""

    def __init__(self, settings: Settings, adapters: list[Adapter], parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setModal(True)
        self.setMinimumWidth(460)
        self._settings = replace(settings)
        self._adapters = adapters

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(14)

        title = label("设备设置", "SectionTitle")
        subtitle = label("修改后点击“保存并应用”；更改设备名、网卡或端口时会重启接收端。", "Faint", wrap=True)
        root.addWidget(title)
        root.addWidget(subtitle)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(12)

        self.name_edit = QLineEdit(settings.friendly_name)
        self.name_edit.setMaxLength(64)
        self.name_edit.setPlaceholderText("手机里看到的设备名称")
        form.addRow("设备名称", self.name_edit)

        self.adapter_combo = QComboBox()
        for adapter in adapters:
            suffix = "  ·  网关 " + adapter.gateway if adapter.gateway else ""
            self.adapter_combo.addItem(f"{adapter.name}  ·  {adapter.ip}{suffix}", adapter.ip)
        if not adapters:
            self.adapter_combo.addItem("未检测到可用网卡", "")
        current_index = self.adapter_combo.findData(settings.bind_ip)
        if current_index >= 0:
            self.adapter_combo.setCurrentIndex(current_index)
        form.addRow("网络接口", self.adapter_combo)

        self.ip_edit = QLineEdit(settings.bind_ip or (adapters[0].ip if adapters else ""))
        self.ip_edit.setPlaceholderText("192.168.1.10")
        self.ip_edit.setReadOnly(True)
        form.addRow("本机 IP", self.ip_edit)

        self.port_spin = QSpinBox()
        self.port_spin.setRange(1024, 65535)
        self.port_spin.setValue(settings.port)
        form.addRow("HTTP 端口", self.port_spin)

        self.autostart_check = QCheckBox("打开程序时自动启动 DLNA 接收端")
        self.autostart_check.setChecked(settings.autostart_service)
        form.addRow("", self.autostart_check)

        self.tray_check = QCheckBox("关闭窗口时最小化到系统托盘（推荐）")
        self.tray_check.setChecked(settings.minimize_to_tray)
        form.addRow("", self.tray_check)

        root.addLayout(form)

        hint = QLabel(
            "提示：手机必须与本机在同一个 Wi-Fi/局域网；虚拟网卡（VMware、Tailscale 等）"
            "通常不能被手机访问。"
        )
        hint.setObjectName("Faint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        root.addStretch(1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存并应用")
        save.setObjectName("PrimaryButton")
        save.clicked.connect(self._accept)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        root.addLayout(buttons)

        self.adapter_combo.currentIndexChanged.connect(self._on_adapter_changed)
        self._on_adapter_changed(self.adapter_combo.currentIndex())

    def _on_adapter_changed(self, index: int) -> None:
        ip = self.adapter_combo.itemData(index) or ""
        self.ip_edit.setText(ip)

    def _accept(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            self.name_edit.setFocus()
            self.name_edit.setPlaceholderText("设备名称不能为空")
            return
        self._settings.friendly_name = name
        self._settings.bind_ip = self.adapter_combo.currentData() or self.ip_edit.text().strip()
        self._settings.port = int(self.port_spin.value())
        self._settings.autostart_service = self.autostart_check.isChecked()
        self._settings.minimize_to_tray = self.tray_check.isChecked()
        self.accept()

    def result_settings(self) -> Settings:
        return self._settings
