"""Horizontal bar meter."""

from __future__ import annotations

import math

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from gcspanel_app import theme

NO_VALUE_TEXT = "no value"


class BarMeter(QWidget):
    """Fills from the minimum to the value. A missing value shows text, not an empty bar."""

    def __init__(self, minimum: float, maximum: float, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        if not minimum < maximum:
            raise ValueError("minimum must be below maximum")
        self._minimum = minimum
        self._maximum = maximum
        self._value: float | None = None
        self.setFont(theme.body_font())
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_value(self, value: float | None) -> None:
        self._value = value if value is not None and math.isfinite(value) else None
        self.update()

    def fraction(self) -> float | None:
        """Filled part of the bar, 0 to 1, or None without a value."""
        if self._value is None:
            return None
        share = (self._value - self._minimum) / (self._maximum - self._minimum)
        return min(1.0, max(0.0, share))

    def text(self) -> str:
        """Text drawn on the meter."""
        return NO_VALUE_TEXT if self._value is None else ""

    def sizeHint(self) -> QSize:
        metrics = self.fontMetrics()
        return QSize(metrics.horizontalAdvance(NO_VALUE_TEXT) + 16, metrics.height() + 4)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        fraction = self.fraction()
        painter.fillRect(box, QColor(theme.SURFACE_RAISED))
        if fraction is not None:
            filled = QRectF(box)
            filled.setWidth(box.width() * fraction)
            painter.fillRect(filled, QColor(theme.ACCENT))
        painter.setPen(QPen(QColor(theme.BORDER), 1))
        painter.drawRect(box)
        if fraction is None:
            painter.setPen(QColor(theme.TEXT_DIM))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self.text())
        painter.end()
