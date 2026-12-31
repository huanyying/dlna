"""界面主题：深色媒体播放器风格。

所有颜色集中在 Palette 里，方便统一调整；样式表用 objectName 选择器。
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication


class Palette:
    bg = "#111318"
    surface = "#191c23"
    surface_alt = "#20242e"
    border = "#2a2f3b"
    border_soft = "#232833"
    text = "#f2f4f8"
    text_dim = "#9aa3b2"
    text_faint = "#6b7484"
    accent = "#3b82f6"
    accent_hover = "#5b9bff"
    accent_press = "#2f6fdb"
    accent_soft = "rgba(59, 130, 246, 0.16)"
    ok = "#34d399"
    warn = "#fbbf24"
    danger = "#f87171"
    track = "#2b3140"


def build_palette(dark: bool = True) -> QPalette:
    p = QPalette()
    if dark:
        p.setColor(QPalette.ColorRole.Window, QColor(Palette.bg))
        p.setColor(QPalette.ColorRole.WindowText, QColor(Palette.text))
        p.setColor(QPalette.ColorRole.Base, QColor(Palette.surface))
        p.setColor(QPalette.ColorRole.AlternateBase, QColor(Palette.surface_alt))
        p.setColor(QPalette.ColorRole.ToolTipBase, QColor(Palette.surface_alt))
        p.setColor(QPalette.ColorRole.ToolTipText, QColor(Palette.text))
        p.setColor(QPalette.ColorRole.Text, QColor(Palette.text))
        p.setColor(QPalette.ColorRole.Button, QColor(Palette.surface_alt))
        p.setColor(QPalette.ColorRole.ButtonText, QColor(Palette.text))
        p.setColor(QPalette.ColorRole.Highlight, QColor(Palette.accent))
        p.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
        p.setColor(QPalette.ColorRole.PlaceholderText, QColor(Palette.text_faint))
        p.setColor(QPalette.ColorRole.Link, QColor(Palette.accent_hover))
    return p


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.setPalette(build_palette(True))
    font = QFont("Microsoft YaHei UI", 9)
    app.setFont(font)
    app.setStyleSheet(STYLESHEET)


STYLESHEET = f"""
* {{
    outline: none;
}}
QMainWindow, QDialog {{
    background: {Palette.bg};
}}
QWidget {{
    color: {Palette.text};
}}
#RootFrame {{
    background: {Palette.bg};
}}
#HeaderBar {{
    background: {Palette.bg};
    border-bottom: 1px solid {Palette.border_soft};
}}
#AppTitle {{
    font-size: 15px;
    font-weight: 600;
}}
#AppSubtitle {{
    color: {Palette.text_faint};
    font-size: 11px;
}}
#Card {{
    background: {Palette.surface};
    border: 1px solid {Palette.border};
    border-radius: 12px;
}}
#CardInner {{
    background: transparent;
    border: none;
}}
#SectionTitle {{
    color: {Palette.text};
    font-size: 13px;
    font-weight: 600;
}}
#Muted {{
    color: {Palette.text_dim};
}}
#Faint {{
    color: {Palette.text_faint};
}}
#SongTitle {{
    font-size: 20px;
    font-weight: 700;
}}
#SongArtist {{
    color: {Palette.text_dim};
    font-size: 13px;
}}
#StatusPill {{
    border-radius: 11px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
    background: {Palette.surface_alt};
    color: {Palette.text_dim};
}}
#StatusPill[state="playing"] {{
    background: rgba(52, 211, 153, 0.14);
    color: {Palette.ok};
}}
#StatusPill[state="paused"] {{
    background: rgba(251, 191, 36, 0.14);
    color: {Palette.warn};
}}
#StatusPill[state="error"] {{
    background: rgba(248, 113, 113, 0.14);
    color: {Palette.danger};
}}
#CoverArt {{
    background: {Palette.surface_alt};
    border-radius: 12px;
    border: 1px solid {Palette.border};
}}
#DeviceCard {{
    background: {Palette.surface};
    border: 1px solid {Palette.border};
    border-radius: 12px;
}}
#DeviceName {{
    font-size: 13px;
    font-weight: 600;
}}
#DeviceAddr {{
    color: {Palette.text_faint};
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-size: 11px;
}}
#CardTitle {{
    color: {Palette.text};
    font-size: 13px;
    font-weight: 600;
}}
QPushButton {{
    background: {Palette.surface_alt};
    color: {Palette.text};
    border: 1px solid {Palette.border};
    border-radius: 8px;
    padding: 7px 14px;
    font-size: 12px;
}}
QPushButton:hover {{
    background: #262b37;
    border-color: #384052;
}}
QPushButton:pressed {{
    background: #1b1f28;
}}
QPushButton:disabled {{
    color: {Palette.text_faint};
    background: {Palette.surface};
    border-color: {Palette.border_soft};
}}
QPushButton#PrimaryButton {{
    background: {Palette.accent};
    border: 1px solid {Palette.accent};
    color: #ffffff;
    font-weight: 600;
}}
QPushButton#PrimaryButton:hover {{
    background: {Palette.accent_hover};
    border-color: {Palette.accent_hover};
}}
QPushButton#PrimaryButton:pressed {{
    background: {Palette.accent_press};
}}
QPushButton#PrimaryButton:disabled {{
    background: #24354f;
    border-color: #24354f;
    color: #6c7f9c;
}}
QPushButton#DangerButton {{
    color: {Palette.danger};
    border-color: rgba(248, 113, 113, 0.35);
}}
QPushButton#DangerButton:hover {{
    background: rgba(248, 113, 113, 0.12);
}}
QPushButton#IconButton {{
    background: transparent;
    border: none;
    padding: 6px;
    border-radius: 8px;
}}
QPushButton#IconButton:hover {{
    background: {Palette.surface_alt};
}}
QPushButton#RoundPlayButton {{
    background: {Palette.accent};
    border: none;
    border-radius: 30px;
}}
QPushButton#RoundPlayButton:hover {{
    background: {Palette.accent_hover};
}}
QPushButton#RoundPlayButton:pressed {{
    background: {Palette.accent_press};
}}
QPushButton#RoundPlayButton:disabled {{
    background: #24354f;
}}
QSlider::groove:horizontal {{
    height: 4px;
    background: {Palette.track};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: {Palette.text_dim};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: {Palette.text};
    width: 12px;
    height: 12px;
    margin: -4px 0;
    border-radius: 6px;
}}
QSlider::handle:horizontal:hover {{
    background: #ffffff;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}}
QSlider#ProgressSlider::sub-page:horizontal {{
    background: {Palette.accent};
}}
QSlider#VolumeSlider::sub-page:horizontal {{
    background: {Palette.text_dim};
}}
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTextEdit {{
    background: {Palette.bg};
    color: {Palette.text};
    border: 1px solid {Palette.border};
    border-radius: 8px;
    padding: 6px 9px;
    selection-background-color: {Palette.accent};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {{
    border-color: {Palette.accent};
}}
QComboBox::drop-down {{
    border: none;
    width: 22px;
}}
QComboBox QAbstractItemView {{
    background: {Palette.surface_alt};
    border: 1px solid {Palette.border};
    selection-background-color: {Palette.accent};
    selection-color: #ffffff;
    padding: 4px;
}}
QSpinBox::up-button, QSpinBox::down-button {{
    background: {Palette.surface_alt};
    border: none;
    width: 18px;
}}
QCheckBox {{
    spacing: 8px;
    color: {Palette.text};
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {Palette.border};
    background: {Palette.bg};
}}
QCheckBox::indicator:checked {{
    background: {Palette.accent};
    border-color: {Palette.accent};
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #3a4152;
    border-radius: 4px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: #4a5368;
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    height: 0px;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent;
}}
QToolTip {{
    background: {Palette.surface_alt};
    color: {Palette.text};
    border: 1px solid {Palette.border};
    padding: 4px 8px;
}}
QMenu {{
    background: {Palette.surface_alt};
    border: 1px solid {Palette.border};
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 20px 6px 12px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background: {Palette.accent};
}}
QToolButton {{
    background: transparent;
    border: none;
    padding: 5px;
    border-radius: 8px;
    color: {Palette.text_dim};
}}
QToolButton:hover {{
    background: {Palette.surface_alt};
    color: {Palette.text};
}}
"""
