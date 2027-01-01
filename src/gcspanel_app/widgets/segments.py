"""Buttons joined in one frame, of which exactly one is checked."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QWidget

from gcspanel_app.widgets.buttons import TouchButton, no_keyboard


class Segments(QWidget):
    """A choice of one among a few. Segment 0 starts checked.

    `chosen` is emitted only after a press by the user that changes the choice. `set_current`
    never emits, so a page can show the state it read without echoing it back.
    """

    chosen = Signal(int)

    def __init__(self, labels: Sequence[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        if not labels:
            raise ValueError("Segments needs at least one label")
        self.setObjectName("segments")
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: list[TouchButton] = []
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        for index, label in enumerate(labels):
            button = TouchButton(label)
            button.setCheckable(True)
            no_keyboard(button)
            self._group.addButton(button, index)
            self._buttons.append(button)
            layout.addWidget(button)
        self._current = 0
        self._buttons[0].setChecked(True)
        self._group.idClicked.connect(self._on_clicked)

    def set_current(self, index: int) -> None:
        """Check segment `index` without emitting `chosen`."""
        if not 0 <= index < len(self._buttons):
            raise IndexError(index)
        self._current = index
        self._buttons[index].setChecked(True)

    def current(self) -> int:
        return self._current

    def button(self, index: int) -> TouchButton:
        return self._buttons[index]

    def _on_clicked(self, index: int) -> None:
        if index == self._current:
            return
        self._current = index
        self.chosen.emit(index)
