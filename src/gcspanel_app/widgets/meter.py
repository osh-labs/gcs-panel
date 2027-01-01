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
            painter.fillRect(filled, QColor(theme.GREEN))
        painter.setPen(QPen(QColor(theme.BORDER), 1))
        painter.drawRect(box)
        if fraction is None:
            painter.setPen(QColor(theme.TEXT_DIM))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self.text())
        painter.end()


SEGMENTS = 20
_SEGMENT_HEIGHT_PX = 10
_SEGMENT_GAP_PX = 2
_SEGMENT_HINT_PX = 10


class SegmentMeter(QWidget):
    """Row of 20 segments, lit from the left up to the value. Same API as BarMeter.

    A missing value lights no segment and draws them dim; text() then reads "no value", so that
    the caller can show it beside the meter, because 10 px holds no text.
    """

    def __init__(self, minimum: float, maximum: float, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        if not minimum < maximum:
            raise ValueError("minimum must be below maximum")
        self._minimum = minimum
        self._maximum = maximum
        self._value: float | None = None
        self.setFixedHeight(_SEGMENT_HEIGHT_PX)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_value(self, value: float | None) -> None:
        self._value = value if value is not None and math.isfinite(value) else None
        self.update()

    def fraction(self) -> float | None:
        """Part of the range up to the value, 0 to 1, or None without a value."""
        if self._value is None:
            return None
        share = (self._value - self._minimum) / (self._maximum - self._minimum)
        return min(1.0, max(0.0, share))

    def lit(self) -> int:
        """Number of lit segments, 0 to 20."""
        fraction = self.fraction()
        return 0 if fraction is None else math.floor(fraction * SEGMENTS + 0.5)

    def text(self) -> str:
        return NO_VALUE_TEXT if self._value is None else ""

    def sizeHint(self) -> QSize:
        return QSize(SEGMENTS * (_SEGMENT_HINT_PX + _SEGMENT_GAP_PX), _SEGMENT_HEIGHT_PX)

    def minimumSizeHint(self) -> QSize:
        return QSize(SEGMENTS * (2 + _SEGMENT_GAP_PX), _SEGMENT_HEIGHT_PX)

    def segment_rects(self) -> list[QRectF]:
        """Rectangles of the segments, from the left."""
        width = (self.width() - _SEGMENT_GAP_PX * (SEGMENTS - 1)) / SEGMENTS
        return [
            QRectF(i * (width + _SEGMENT_GAP_PX), 0, width, self.height()) for i in range(SEGMENTS)
        ]

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        lit = self.lit()
        off = QColor(theme.DIVIDER if self._value is None else theme.SURFACE_RAISED)
        for i, rect in enumerate(self.segment_rects()):
            painter.fillRect(rect, QColor(theme.GREEN) if i < lit else off)
        painter.end()
