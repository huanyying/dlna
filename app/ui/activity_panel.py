"""最近活动面板：显示手机搜索、连接与播放日志。"""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QSizePolicy, QTextEdit, QVBoxLayout

from .widgets import Card, label, vbox


class ActivityPanel(Card):
    """底部日志卡片。不带滚动条样式问题，用只读 QTextEdit。"""

    MAX_LINES = 200

    def __init__(self, parent=None):
        super().__init__("Card", parent)
        self._lines: list[str] = []
        self.title = label("最近活动", "CardTitle")
        self.hint = label("手机搜索设备、推送歌曲时，这里会留下记录。", "Faint")
        self.view = QTextEdit()
        self.view.setReadOnly(True)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setObjectName("ActivityView")
        self.view.setMinimumHeight(74)
        self.view.setMaximumHeight(96)
        self.view.setStyleSheet(
            "QTextEdit#ActivityView { background: transparent; border: none; color: #9aa3b2; }"
        )
        self.view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setPlainText("还没有活动。")

        layout = vbox(self.title, self.hint, self.view, spacing=6)
        layout.setContentsMargins(16, 12, 16, 10)
        self.setLayout(layout)

    def add_line(self, text: str) -> None:
        if not text:
            return
        stamp = datetime.now().strftime("%H:%M:%S")
        line = f"{stamp}  {text}"
        self._lines.append(line)
        if len(self._lines) > self.MAX_LINES:
            self._lines = self._lines[-self.MAX_LINES:]
        self.hint.hide()
        self.view.setPlainText("\n".join(self._lines))
        scrollbar = self.view.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def clear(self) -> None:
        self._lines.clear()
        self.hint.show()
        self.view.setPlainText("还没有活动。")
