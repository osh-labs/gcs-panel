"""State badge: a shape, the state text, and an optional detail."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from gcspanel_app import theme

_ICON_PX = 24


class _ShapeIcon(QWidget):
    def __init__(self, style: theme.StateStyle) -> None:
        super().__init__()
        self.style_ = style
        self.setFixedSize(_ICON_PX, _ICON_PX)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(self.style_.color)
        box = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        shape = self.style_.shape
        if shape in ("circle", "square", "triangle"):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            if shape == "circle":
                painter.drawEllipse(box)
            elif shape == "square":
                painter.drawRect(box)
            else:
                top = QPointF(box.center().x(), box.top())
                painter.drawPolygon(QPolygonF([top, box.bottomRight(), box.bottomLeft()]))
        else:
            painter.setPen(QPen(color, 4))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if shape == "ring":
                painter.drawEllipse(box.adjusted(1, 1, -1, -1))
            elif shape == "cross":
                painter.drawLine(box.topLeft(), box.bottomRight())
                painter.drawLine(box.topRight(), box.bottomLeft())
            else:  # dash
                middle = box.center().y()
                painter.drawLine(QPointF(box.left(), middle), QPointF(box.right(), middle))
        painter.end()


class StateBadge(QWidget):
    """Shows a state. Starts as UNKNOWN."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._icon = _ShapeIcon(theme.state_style(""))
        self._text = QLabel()
        self._text.setFont(theme.body_font(bold=True))
        self._detail = QLabel()
        self._detail.setFont(theme.body_font())
        self._detail.setStyleSheet(f"color: {theme.TEXT_DIM};")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACING_PX)
        layout.addWidget(self._icon)
        for label in (self._text, self._detail):
            label.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(label)
        layout.addStretch(1)
        self.set_state("")

    def set_state(self, state: str, detail: str = "") -> None:
        style = theme.state_style(state)
        self._icon.style_ = style
        self._icon.update()
        self._text.setText(style.text)
        self._text.setStyleSheet(f"color: {style.color};")
        self._detail.setText(detail)
        self._detail.setVisible(bool(detail))
        self.setAccessibleName(f"{style.text} {detail}".strip())

    def state_text(self) -> str:
        return self._text.text()

    def detail_text(self) -> str:
        return self._detail.text()
