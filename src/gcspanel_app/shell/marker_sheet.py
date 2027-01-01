"""Marker sheet: asks for a note on the newest marker, over the bottom of the page."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QWidget

from gcspanel.monitor import LinkSnapshot
from gcspanel_app import theme
from gcspanel_app.widgets.buttons import TouchButton, no_keyboard
from gcspanel_app.widgets.labels import text_label

NOTE_ROW_S = 10.0  # the sheet disappears this long after the marker was set
SHEET_PX = 74


class MarkerSheet(QFrame):
    """Shown for the newest marker while it has no note and is younger than NOTE_ROW_S.

    It is not in a layout. The window places it over the page, so that showing it moves nothing.
    The number comes from the snapshot, never from the press (rule 4).
    """

    noteChosen = Signal(int, str)

    def __init__(self, notes: Sequence[str], parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("markerSheet")
        self.setFixedHeight(SHEET_PX)
        self.setStyleSheet(
            f"QFrame#markerSheet {{ background: {theme.SURFACE};"
            f" border: 2px solid {theme.MARKER}; border-radius: {theme.RADIUS_PX}px; }}"
        )
        self._number: int | None = None  # marker that the sheet is shown for
        self._done = 0  # newest marker that got a note or was skipped here
        self.number_label = text_label(bold=True)
        self.number_label.setStyleSheet(f"color: {theme.MARKER};")
        self.prompt_label = text_label("What did you see?")
        self.note_buttons: list[TouchButton] = []
        layout = QHBoxLayout(self)
        layout.setContentsMargins(theme.SPACING_PX * 2, 0, theme.SPACING_PX, 0)
        layout.setSpacing(theme.SPACING_PX * 2)
        layout.addWidget(self.number_label)
        layout.addWidget(self.prompt_label)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        buttons.setSpacing(theme.SPACING_PX)
        for note in notes:
            button = TouchButton(note)
            no_keyboard(button)
            button.clicked.connect(lambda _checked=False, text=note: self._on_note(text))
            self.note_buttons.append(button)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.skip_button = TouchButton(icon="close")
        self.skip_button.setAccessibleName("skip the note")
        no_keyboard(self.skip_button)
        self.skip_button.clicked.connect(self._on_skip)
        layout.addWidget(self.skip_button)
        self.hide()

    def number(self) -> int | None:
        return self._number

    def apply(self, link: LinkSnapshot) -> None:
        marker = link.markers[-1] if link.markers else None
        if (
            marker is None
            or marker.note is not None
            or marker.number <= self._done
            or link.t_mono - marker.t_mono >= NOTE_ROW_S
        ):
            self._number = None
        else:
            self._number = marker.number
            self.number_label.setText(f"M{marker.number:02}")
        self._show(self._number is not None)

    def _on_note(self, note: str) -> None:
        number = self._finish()
        if number is not None:
            self.noteChosen.emit(number, note)

    def _on_skip(self) -> None:
        self._finish()

    def _finish(self) -> int | None:
        number = self._number
        if number is not None:
            self._done = number
        self._number = None
        self._show(False)
        return number

    def _show(self, shown: bool) -> None:
        self.setVisible(shown)
        if shown:
            self.raise_()


__all__ = ["NOTE_ROW_S", "SHEET_PX", "MarkerSheet"]
