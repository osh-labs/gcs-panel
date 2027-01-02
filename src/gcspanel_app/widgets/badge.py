"""State badge: a shape, the state text, and an optional detail."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from gcspanel_app import theme
from gcspanel_app.widgets.labels import set_sheet

_ICON_PX = 18


class _ShapeIcon(QWidget):
    def __init__(self, style: theme.StateStyle) -> None:
        super().__init__()
        self.style_ = style
        self.setFixedSize(_ICON_PX, _ICON_PX)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(self.style_.color)
        box = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        shape = self.style_.shape
        if shape in ("circle", "square", "triangle", "diamond"):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            if shape == "circle":
                painter.drawEllipse(box)
            elif shape == "square":
                painter.drawRect(box)
            elif shape == "diamond":
                middle = box.center()
                left, right = QPointF(box.left(), middle.y()), QPointF(box.right(), middle.y())
                top, bottom = QPointF(middle.x(), box.top()), QPointF(middle.x(), box.bottom())
                painter.drawPolygon(QPolygonF([top, right, bottom, left]))
            else:
                top = QPointF(box.center().x(), box.top())
                painter.drawPolygon(QPolygonF([top, box.bottomRight(), box.bottomLeft()]))
        else:
            painter.setPen(QPen(color, 3))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if shape == "ring":
                painter.drawEllipse(box.adjusted(1, 1, -1, -1))
            elif shape == "cross":
                painter.drawLine(box.topLeft(), box.bottomRight())
                painter.drawLine(box.topRight(), box.bottomLeft())
            else:  # dash
                y = box.center().y()
                painter.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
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
        self._state: tuple[str, str] | None = None
        self.set_state("")

    def set_small(self, small: bool) -> None:
        """Use the 14 px text, for a badge in a dense row, or the 16 px text again."""
        if small:
            self._text.setFont(theme.small_font(bold=True))
            self._detail.setFont(theme.small_font())
        else:
            self._text.setFont(theme.body_font(bold=True))
            self._detail.setFont(theme.body_font())
        self.updateGeometry()

    def set_state(self, state: str, detail: str = "") -> None:
        if (state, detail) == self._state:
            return  # nothing to restyle, and no size change to tell the parent
        self._state = (state, detail)
        style = theme.state_style(state)
        self._icon.style_ = style
        self._icon.update()
        self._text.setText(style.text)
        set_sheet(self._text, f"color: {style.color};")
        self._detail.setText(detail)
        self._detail.setVisible(bool(detail))
        self.setAccessibleName(f"{style.text} {detail}".strip())
        # The labels tell this badge's layout that their size changed, but the parent layout keeps
        # the badge's old size until this badge's layout runs. If the parent lays out first, a
        # wider text stays squeezed into the old width. Tell the parent now.
        self.updateGeometry()

    def state_text(self) -> str:
        return self._text.text()

    def detail_text(self) -> str:
        return self._detail.text()
