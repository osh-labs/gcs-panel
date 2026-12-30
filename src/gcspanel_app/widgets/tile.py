"""Tile: a title, one large value, and optional small lines."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from gcspanel_app import theme


class Tile(QFrame):
    """A missing value is shown as an em dash without the unit, never as 0."""

    def __init__(self, title: str, unit: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("tile")
        self._title = QLabel(title)
        self._title.setFont(theme.body_font())
        self._value = QLabel()
        self._value.setFont(theme.value_font())
        self._unit = QLabel(unit)
        self._unit.setFont(theme.body_font())
        self._lines = QLabel()
        self._lines.setFont(theme.body_font())
        for label in (self._title, self._value, self._unit, self._lines):
            label.setTextFormat(Qt.TextFormat.PlainText)
        for label in (self._title, self._unit, self._lines):
            label.setStyleSheet(f"color: {theme.TEXT_DIM};")

        value_row = QHBoxLayout()
        value_row.setSpacing(theme.SPACING_PX)
        value_row.addWidget(self._value, 0, Qt.AlignmentFlag.AlignBaseline)
        value_row.addWidget(self._unit, 0, Qt.AlignmentFlag.AlignBaseline)
        value_row.addStretch(1)
        self._extra = QVBoxLayout()
        layout = QVBoxLayout(self)
        layout.setSpacing(theme.SPACING_PX // 2)
        layout.addWidget(self._title)
        layout.addLayout(value_row)
        layout.addLayout(self._extra)
        layout.addWidget(self._lines)
        layout.addStretch(1)
        self.set_value(None)
        self.set_lines(())

    def set_value(self, text: str | None, *, dim: bool = False) -> None:
        missing = not text or text == theme.NO_VALUE
        self._value.setText(theme.NO_VALUE if missing else text or "")
        self._unit.setVisible(not missing and bool(self._unit.text()))
        color = theme.TEXT_DIM if dim or missing else theme.TEXT
        self._value.setStyleSheet(f"color: {color};")

    def set_lines(self, lines: Sequence[str]) -> None:
        self._lines.setText("\n".join(lines))
        self._lines.setVisible(bool(lines))

    def add_widget(self, widget: QWidget) -> None:
        """Place a widget, such as a BarMeter, between the value and the lines."""
        self._extra.addWidget(widget)

    def value_text(self) -> str:
        return self._value.text()

    def lines_text(self) -> str:
        return self._lines.text()
