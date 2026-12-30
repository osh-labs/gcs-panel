"""Push button sized for a finger."""

from __future__ import annotations

from PySide6.QtCore import QEvent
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
