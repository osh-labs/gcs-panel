"""Labels shared by the pages: one elided line, a plain label, dimming, and the age text."""

from __future__ import annotations

import math

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QResizeEvent
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

from gcspanel_app import theme


class ElidedLabel(QLabel):
    """One line that never widens its parent. Text that does not fit is cut with an ellipsis.

    `full_text` keeps the whole text, with runs of white space joined into one space.
    """

    def __init__(self, *, dim: bool = False, bold: bool = False, font: QFont | None = None) -> None:
        super().__init__()
        self.full_text = ""
        self.setFont(font if font is not None else theme.body_font(bold=bold))
        self.setTextFormat(Qt.TextFormat.PlainText)
        # Ignored: the layout uses neither the size hint nor the minimum size hint of the text,
        # so a long text cannot widen the parent.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(theme.lines_height(self.fontMetrics(), 1))
        set_dim(self, dim)

    def show_text(self, text: str) -> None:
        self.full_text = " ".join(text.split())
        self.setAccessibleName(self.full_text)
        self._elide()

    def set_color(self, color: str) -> None:
        set_sheet(self, f"color: {color};")

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        metrics = self.fontMetrics()
        self.setText(metrics.elidedText(self.full_text, Qt.TextElideMode.ElideRight, self.width()))


def text_label(
    text: str = "", *, dim: bool = False, bold: bool = False, font: QFont | None = None
) -> QLabel:
    """A plain-text label for text the panel writes itself. Outside text goes in an ElidedLabel."""
    label = QLabel(text)
    label.setFont(font if font is not None else theme.body_font(bold=bold))
    label.setTextFormat(Qt.TextFormat.PlainText)
    set_dim(label, dim)
    return label


def set_sheet(widget: QWidget, sheet: str) -> None:
    """Set the style sheet only when it differs from the one the widget has.

    Qt restyles a widget on every setStyleSheet call, even with the sheet it already has, and
    the pages are drawn ten times a second.
    """
    if widget.styleSheet() != sheet:
        widget.setStyleSheet(sheet)


def set_dim(label: QLabel, dim: bool) -> None:
    set_sheet(label, f"color: {theme.TEXT_DIM if dim else theme.TEXT};")


def age_text(age_s: float) -> str:
    """How long ago a value was read: "0.8 s ago", "12 s ago", "14 min ago", "2 h ago"."""
    if not math.isfinite(age_s) or age_s < 0:
        return "age unknown"
    if age_s < 10:
        return f"{age_s:.1f} s ago"
    if age_s < 60:
        return f"{int(age_s)} s ago"
    if age_s < 3600:
        return f"{int(age_s // 60)} min ago"
    return f"{int(age_s // 3600)} h ago"
