"""Confirmation dialog: the facts, an optional statement to check, and a button to hold."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from gcspanel_app import theme
from gcspanel_app.widgets.buttons import HoldButton, TouchButton, no_keyboard

_WIDTH_PX = 12 * theme.TOUCH_PX


class ConfirmHoldDialog(QDialog):
    """Asks for one action. One opening emits `confirmed` at most once.

    `hold_button` is a new object after every `open_for`, so a hold that began for one action
    cannot confirm the next one.
    """

    confirmed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setModal(True)
        self.setMinimumWidth(_WIDTH_PX)
        self.setObjectName("confirm")
        self.setStyleSheet(
            f"QDialog#confirm {{ background: {theme.SURFACE}; border: 2px solid {theme.BORDER}; }}"
        )

        self._title = QLabel()
        self._title.setFont(theme.title_font())
        self._lines = QLabel()
        self._lines.setFont(theme.body_font())
        self._lines.setStyleSheet(f"color: {theme.TEXT_DIM};")
        for label in (self._title, self._lines):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
        self.statement_button = TouchButton()
        self.statement_button.setCheckable(True)
        self.statement_button.toggled.connect(self._enable)
        self.cancel_button = TouchButton("CANCEL")
        self.cancel_button.clicked.connect(self.reject)
        for button in (self.statement_button, self.cancel_button):
            no_keyboard(button)

        self._buttons = QHBoxLayout()
        self._buttons.setSpacing(2 * theme.SPACING_PX)
        self._buttons.addWidget(self.cancel_button)
        self._buttons.addStretch(1)
        layout = QVBoxLayout(self)
        margin = 2 * theme.SPACING_PX
        layout.setContentsMargins(margin, margin, margin, margin)
        layout.setSpacing(2 * theme.SPACING_PX)
        for widget in (self._title, self._lines, self.statement_button):
            layout.addWidget(widget)
        layout.addLayout(self._buttons)

        self._needs_statement = False
        self.hold_button = self._new_hold_button("", 1000)
        self.hold_button.setEnabled(False)  # until open_for

    def open_for(
        self,
        *,
        title: str,
        lines: Sequence[str],
        statement: str | None,
        hold_text: str,
        hold_ms: int,
    ) -> None:
        """Show the dialog for one action. The statement starts unchecked."""
        self.setWindowTitle(title)
        self._title.setText(title)
        self._lines.setText("\n".join(lines))
        self._lines.setVisible(bool(lines))

        self._buttons.removeWidget(self.hold_button)
        self.hold_button.hide()
        self.hold_button.deleteLater()
        self.hold_button = self._new_hold_button(hold_text, hold_ms)

        self._needs_statement = statement is not None
        self.statement_button.setChecked(False)
        # A touch button only grows. Forget the width of the previous statement.
        self.statement_button.setMinimumSize(theme.TOUCH_PX, theme.TOUCH_PX)
        self.statement_button.setText(statement or "")
        self.statement_button.setVisible(self._needs_statement)
        self._enable()
        self.adjustSize()
        # A window does not ask its layout for the height of wrapped lines at its own width;
        # without this the first and last lines are cut.
        width = self.width()
        self.resize(width, max(self.height(), self.heightForWidth(width)))
        self.show()

    def _new_hold_button(self, text: str, hold_ms: int) -> HoldButton:
        button = HoldButton(text, hold_ms, self)
        no_keyboard(button)
        button.held.connect(self._on_held)
        self._buttons.addWidget(button)
        return button

    def _enable(self) -> None:
        self.hold_button.setEnabled(not self._needs_statement or self.statement_button.isChecked())

    def _on_held(self) -> None:
        # Close first: a receiver may open the dialog again for another action.
        self.accept()
        self.confirmed.emit()
