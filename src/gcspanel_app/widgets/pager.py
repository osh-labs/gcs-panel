"""Page selector: previous, "n / m", next."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from gcspanel_app import theme
from gcspanel_app.widgets.buttons import TouchButton, no_keyboard

_SPACING_PX = 4


class Pager(QWidget):
    """Pages count from 0 in the API and from 1 on the screen. There is always one page.

    The buttons are icons of TOUCH_PX with the accessible names "previous page" and
    "next page". The whole pager is at most 170 px wide up to 99 pages.
    """

    pageChanged = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._count = 1
        self._page = 0
        self.prev_button = TouchButton(icon="previous")
        self.prev_button.setAccessibleName("previous page")
        self.next_button = TouchButton(icon="next")
        self.next_button.setAccessibleName("next page")
        for button in (self.prev_button, self.next_button):
            no_keyboard(button)
        self._label = QLabel()
        self._label.setFont(theme.label_font())
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # Wide enough that next does not move when the numbers grow.
        self._label.setMinimumWidth(self._label.fontMetrics().horizontalAdvance("99 / 99"))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(_SPACING_PX)
        for widget in (self.prev_button, self._label, self.next_button):
            layout.addWidget(widget)
        self.prev_button.clicked.connect(lambda: self.set_page(self._page - 1))
        self.next_button.clicked.connect(lambda: self.set_page(self._page + 1))
        self._refresh()

    def set_page_count(self, count: int) -> None:
        """Set the number of pages. The current page moves back if it no longer exists."""
        self._count = max(1, count)
        self.set_page(self._page)

    def set_page(self, page: int) -> None:
        """Go to a page, limited to the existing ones. Emits pageChanged only on a change."""
        page = min(max(0, page), self._count - 1)
        changed = page != self._page
        self._page = page
        self._refresh()
        if changed:
            self.pageChanged.emit(page)

    def page(self) -> int:
        return self._page

    def text(self) -> str:
        return self._label.text()

    def _refresh(self) -> None:
        self._label.setText(f"{self._page + 1} / {self._count}")
        self.prev_button.setEnabled(self._page > 0)
        self.next_button.setEnabled(self._page < self._count - 1)
