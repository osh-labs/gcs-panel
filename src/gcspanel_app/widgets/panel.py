"""Containers: a numbered panel, rows of keys and values, and a labelled value cell."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from gcspanel_app import theme
from gcspanel_app.widgets.labels import ElidedLabel, set_dim, text_label

HEADER_PX = 44


class Panel(QFrame):
    """A bordered panel: a header of 44 px with the number and the title, then the body."""

    def __init__(self, number: int | None, title: str, *, padding: int = 12) -> None:
        super().__init__()
        self.setObjectName("panel")
        self.setStyleSheet(
            f"QFrame#panel {{ background: {theme.SURFACE}; border: 1px solid {theme.BORDER};"
            f" border-radius: {theme.RADIUS_PX}px; }}"
            f"QFrame#panel_header {{ background: {theme.CHROME}; border: none;"
            f" border-bottom: 1px solid {theme.DIVIDER};"
            f" border-top-left-radius: {theme.RADIUS_PX}px;"
            f" border-top-right-radius: {theme.RADIUS_PX}px; }}"
        )
        self.header = QFrame()
        self.header.setObjectName("panel_header")
        self.header.setFixedHeight(HEADER_PX)
        self._header_row = QHBoxLayout(self.header)
        self._header_row.setContentsMargins(padding, 0, padding, 0)
        self._header_row.setSpacing(theme.SPACING_PX)

        self.number_label: QLabel | None = None
        if number is not None:
            self.number_label = text_label(f"{number:02d}", font=theme.small_font(bold=True))
            self.number_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.number_label.setStyleSheet(
                f"background: {theme.BADGE}; color: {theme.BACKGROUND};"
                f" border-radius: {theme.RADIUS_PX}px; padding: 2px 6px;"
            )
            self._header_row.addWidget(self.number_label, 0, Qt.AlignmentFlag.AlignVCenter)
        self.title_label = text_label(title, font=theme.title_font())
        self._header_row.addWidget(self.title_label, 0, Qt.AlignmentFlag.AlignVCenter)
        self._header_row.addStretch(1)

        self.body = QVBoxLayout()
        self.body.setContentsMargins(padding, padding, padding, padding)
        self.body.setSpacing(theme.SPACING_PX)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)
        outer.addWidget(self.header)
        outer.addLayout(self.body, 1)

    def title(self) -> str:
        return self.title_label.text()

    def add_header_widget(self, widget: QWidget) -> None:
        """Place a widget at the right side of the header."""
        self._header_row.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)


class _Row(QWidget):
    """One key and value, with a divider under it."""

    def __init__(self, row_px: int) -> None:
        super().__init__()
        self.setFixedHeight(row_px)
        self.key = ElidedLabel(dim=True)
        self.value = ElidedLabel()
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 1)
        layout.setSpacing(theme.SPACING_PX)
        layout.addWidget(self.key, 1, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.value, 1, Qt.AlignmentFlag.AlignVCenter)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setPen(QPen(QColor(theme.DIVIDER), 1))
        y = self.height() - 1
        painter.drawLine(0, y, self.width(), y)
        painter.end()


class KeyValueRows(QWidget):
    """Up to `max_rows` rows. With more, the last row reads "+n more"."""

    def __init__(self, max_rows: int, *, row_px: int = 34) -> None:
        super().__init__()
        if max_rows < 1:
            raise ValueError("max_rows must be at least 1")
        self._max_rows = max_rows
        self._rows = [_Row(row_px) for _ in range(max_rows)]
        self._shown: tuple[tuple[str, str], ...] = ()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        for row in self._rows:
            layout.addWidget(row)
        layout.addStretch(1)
        self.setMinimumHeight(max_rows * row_px)
        self.set_rows(())

    def set_rows(self, rows: Sequence[tuple[str, str]], *, dim: bool = False) -> None:
        shown = tuple((str(key), str(value)) for key, value in rows)
        if len(shown) > self._max_rows:
            kept = self._max_rows - 1
            shown = (*shown[:kept], (f"+{len(shown) - kept} more", ""))
        self._shown = shown
        for index, row in enumerate(self._rows):
            if index < len(shown):
                key, value = shown[index]
                row.key.show_text(key)
                row.value.show_text(value)
                set_dim(row.value, dim)
                row.setVisible(True)
            else:
                row.key.show_text("")
                row.value.show_text("")
                row.setVisible(False)

    def texts(self) -> tuple[tuple[str, str], ...]:
        """The full texts of the rows shown, the "+n more" row included."""
        return self._shown


class ValueCell(QWidget):
    """A label of 14 px over a value. A missing value is an em dash, dim, without a unit."""

    def __init__(self, label: str, *, value_font: QFont | None = None) -> None:
        super().__init__()
        self.label = text_label(label, dim=True, font=theme.small_font())
        self.value = ElidedLabel(font=value_font if value_font is not None else theme.value_font())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACING_PX // 2)
        layout.addWidget(self.label)
        layout.addWidget(self.value)
        layout.addStretch(1)
        self.set_value(None)

    def set_value(self, text: str | None, *, dim: bool = False) -> None:
        missing = not text or text == theme.NO_VALUE
        self.value.show_text(theme.NO_VALUE if missing else text or "")
        set_dim(self.value, dim or missing)

    def label_text(self) -> str:
        return self.label.text()

    def value_text(self) -> str:
        return self.value.full_text
