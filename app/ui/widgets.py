"""可复用的基础控件：卡片、状态徽标、切歌进度条、音量控件、封面。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ..theme import Palette
from .icons import music_icon, volume_icon


def hbox(*widgets, spacing: int = 8, margins=(0, 0, 0, 0)) -> QHBoxLayout:
    layout = QHBoxLayout()
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    for widget in widgets:
        if isinstance(widget, int):
            layout.addStretch(widget)
        elif isinstance(widget, QWidget):
            layout.addWidget(widget)
        else:
            layout.addLayout(widget)
    return layout


def vbox(*widgets, spacing: int = 8, margins=(0, 0, 0, 0)) -> QVBoxLayout:
    layout = QVBoxLayout()
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    for widget in widgets:
        if isinstance(widget, int):
            layout.addStretch(widget)
        elif isinstance(widget, QWidget):
            layout.addWidget(widget)
        else:
            layout.addLayout(widget)
    return layout


class Card(QFrame):
    """圆角卡片容器。"""

    def __init__(self, object_name: str = "Card", parent=None):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)


class StatusPill(QLabel):
    """状态徽标：颜色随 state 属性变化。"""

    def __init__(self, text: str = "", state: str = "idle", parent=None):
        super().__init__(text, parent)
        self.setObjectName("StatusPill")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_size_policy()
        self.set_state(state)

    def set_size_policy(self) -> None:
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_state(self, state: str) -> None:
        self.setProperty("state", state)
        self.style().unpolish(self)
        self.style().polish(self)

    def set_status(self, text: str, state: str) -> None:
        if self.text() != text:
            self.setText(text)
        if self.property("state") != state:
            self.set_state(state)


class CoverArt(QLabel):
    """专辑封面；没有封面时绘制占位音符。"""

    def __init__(self, size: int = 132, parent=None):
        super().__init__(parent)
        self.setObjectName("CoverArt")
        self._size = size
        self.setFixedSize(size, size)
        self._image: QImage | None = None
        self._placeholder = music_icon(Palette.text_faint, 88)

    def set_image(self, image: QImage | None) -> None:
        self._image = image
        self.update()

    def set_placeholder(self, painter: QPainter) -> None:
        rect = self.rect()
        side = int(min(rect.width(), rect.height()) * 0.62)
        x = (rect.width() - side) // 2
        y = (rect.height() - side) // 2
        painter.drawPixmap(x, y, self._placeholder.scaled(
            side, side, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ))

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        rect = self.rect().adjusted(0, 0, -1, -1)
        radius = 12.0
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), radius, radius)
        painter.setClipPath(path)
        painter.fillRect(rect, QColor(Palette.surface_alt))
        if self._image and not self._image.isNull():
            side = min(rect.width(), rect.height())
            scaled = self._image.scaled(
                side, side, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            sx = (scaled.width() - side) // 2
            sy = (scaled.height() - side) // 2
            painter.drawImage(rect.topLeft(), scaled.copy(sx, sy, side, side))
        else:
            self.set_placeholder(painter)
        painter.end()


class SeekSlider(QSlider):
    """点击任意位置即可跳转的进度条。"""

    seekRequested = Signal(int)  # 0..1000 相对位置
    userDragStarted = Signal()
    userDragEnded = Signal()

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setObjectName("ProgressSlider")
        self.setRange(0, 1000)
        self.setSingleStep(1)
        self.setPageStep(50)
        self._dragging = False
        self.sliderPressed.connect(self._on_pressed)
        self.sliderReleased.connect(self._on_released)

    def _on_pressed(self) -> None:
        self._dragging = True
        self.userDragStarted.emit()

    def _on_released(self) -> None:
        self._dragging = False
        self.userDragEnded.emit()
        self.seekRequested.emit(self.value())

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._jump_to(event.position().x())
            self._dragging = True
            self.userDragStarted.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._dragging and event.buttons() & Qt.MouseButton.LeftButton:
            self._jump_to(event.position().x())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self._jump_to(event.position().x())
            self.userDragEnded.emit()
            self.seekRequested.emit(self.value())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _jump_to(self, x: float) -> None:
        width = max(1, self.width())
        ratio = max(0.0, min(1.0, x / width))
        self.setValue(int(round(ratio * self.maximum())))


class VolumeControl(QWidget):
    """静音按钮 + 音量滑块 + 百分比。"""

    volumeChanged = Signal(int)
    muteToggled = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._muted = False
        self._last_volume = 50
        self._updating = False

        self.mute_button = QPushButton()
        self.mute_button.setObjectName("IconButton")
        self.mute_button.setFixedSize(30, 30)
        self.mute_button.setIconSize(QSize(18, 18))
        self.mute_button.setIcon(volume_icon(False, Palette.text_dim, 64))
        self.mute_button.setToolTip("静音 / 取消静音")
        self.mute_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mute_button.clicked.connect(self._toggle_mute)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setObjectName("VolumeSlider")
        self.slider.setRange(0, 100)
        self.slider.setFixedWidth(112)
        self.slider.setValue(50)
        self.slider.valueChanged.connect(self._on_slider)

        self.label = QLabel("50%")
        self.label.setObjectName("Muted")
        self.label.setFixedWidth(34)
        self.label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        layout = hbox(self.mute_button, self.slider, self.label, spacing=6)
        layout.setContentsMargins(0, 0, 0, 0)
        self.setLayout(layout)

    # -- 外部调用 ----------------------------------------------------------
    def set_volume(self, volume: int, muted: bool) -> None:
        self._updating = True
        try:
            volume = max(0, min(100, int(volume)))
            if not muted:
                self._last_volume = volume
                if self.slider.value() != volume:
                    self.slider.setValue(volume)
                self.label.setText(f"{volume}%")
            else:
                self._last_volume = volume
                self.label.setText("静音")
            if self._muted != muted:
                self._muted = muted
                self.mute_button.setIcon(volume_icon(muted, Palette.text_dim, 64))
        finally:
            self._updating = False

    # -- 内部 --------------------------------------------------------------
    def _on_slider(self, value: int) -> None:
        if self._updating:
            return
        self.label.setText(f"{value}%")
        if self._muted and value > 0:
            self._muted = False
            self.mute_button.setIcon(volume_icon(False, Palette.text_dim, 64))
        self.volumeChanged.emit(value)

    def _toggle_mute(self) -> None:
        self._muted = not self._muted
        self.mute_button.setIcon(volume_icon(self._muted, Palette.text_dim, 64))
        if self._muted:
            self.label.setText("静音")
        else:
            self.label.setText(f"{self.slider.value()}%")
        self.muteToggled.emit(self._muted)


class Leader(QWidget):
    """一条 1px 分隔线。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(1)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(Palette.border_soft))
        painter.end()


def label(text: str = "", object_name: str = "", wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    if object_name:
        widget.setObjectName(object_name)
    if wrap:
        widget.setWordWrap(True)
    return widget
