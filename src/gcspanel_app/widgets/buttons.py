"""Push buttons sized for a finger."""

from __future__ import annotations

from PySide6.QtCore import QAbstractAnimation, QEvent, QRectF, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import QPushButton, QWidget

from gcspanel_app import theme


class TouchButton(QPushButton):
    """A button that is at least TOUCH_PX in both directions and never cuts off its text."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setFont(theme.body_font())
        self.setMinimumSize(theme.TOUCH_PX, theme.TOUCH_PX)
        self._fit()

    def setText(self, text: str) -> None:
        super().setText(text)
        self._fit()

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        if event.type() in (QEvent.Type.Polish, QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit()
        return handled

    def _fit(self) -> None:
        # Only grows, so a button does not shrink under a finger when its text changes.
        self.setMinimumSize(self.minimumSize().expandedTo(self.sizeHint()))


class HoldButton(TouchButton):
    """Acts only when it is held down for `hold_ms`. A bar fills up to show the progress.

    Letting go or sliding off the button earlier cancels. The text must say that it is held.
    """

    held = Signal()

    def __init__(self, text: str, hold_ms: int, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._progress = QVariantAnimation(self)
        self._progress.setStartValue(0.0)
        self._progress.setEndValue(1.0)
        self._progress.setDuration(hold_ms)
        self._progress.valueChanged.connect(lambda _value: self.update())
        self._progress.finished.connect(self._on_full)  # not emitted by stop()
        self.pressed.connect(self._progress.start)
        self.released.connect(self._cancel)

    def progress(self) -> float:
        """Share of the hold time that has passed, 0 while the button is not held."""
        if self._progress.state() != QAbstractAnimation.State.Running:
            return 0.0
        return float(self._progress.currentValue())

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        share = self.progress()
        if share > 0:
            height = theme.SPACING_PX
            painter = QPainter(self)
            bar = QRectF(0, self.height() - height, self.width() * share, height)
            painter.fillRect(bar, QColor(theme.ACCENT))
            painter.end()

    def _cancel(self) -> None:
        self._progress.stop()
        self.update()

    def _on_full(self) -> None:
        self.update()
        # Disabling or hiding the button lifts it without a release.
        if self.isDown() and self.isVisible():
            self.held.emit()
