from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from pytestqt.qtbot import QtBot

from gcspanel_app import theme
from gcspanel_app.widgets import ConfirmHoldDialog, StateBadge

HOLD_MS = 30
LEFT = Qt.MouseButton.LeftButton


@pytest.fixture
def dialog(qtbot: QtBot) -> ConfirmHoldDialog:
    widget = ConfirmHoldDialog()
    qtbot.addWidget(widget)
    return widget


@pytest.fixture
def confirmed(dialog: ConfirmHoldDialog) -> list[bool]:
    seen: list[bool] = []
    dialog.confirmed.connect(lambda: seen.append(True))
    return seen


def _open(dialog: ConfirmHoldDialog, statement: str | None = None) -> None:
    dialog.open_for(
        title="Set channel 161",
        lines=["Now: 165", "The link drops for a moment."],
        statement=statement,
        hold_text="Hold to set",
        hold_ms=HOLD_MS,
    )


def test_statement_gates_the_hold_button(
    qtbot: QtBot, dialog: ConfirmHoldDialog, confirmed: list[bool]
) -> None:
    _open(dialog, "Propellers are off")
    assert dialog.isModal()
    assert dialog.statement_button.isVisible()
    assert dialog.statement_button.text() == "Propellers are off"
    assert not dialog.hold_button.isEnabled()
    QTest.mousePress(dialog.hold_button, LEFT)
    qtbot.wait(3 * HOLD_MS)
    QTest.mouseRelease(dialog.hold_button, LEFT)
    assert confirmed == []
    QTest.mouseClick(dialog.statement_button, LEFT)
    assert dialog.hold_button.isEnabled()
    QTest.mouseClick(dialog.statement_button, LEFT)
    assert not dialog.hold_button.isEnabled()


def test_full_hold_confirms_once_and_closes(
    qtbot: QtBot, dialog: ConfirmHoldDialog, confirmed: list[bool]
) -> None:
    _open(dialog)
    assert dialog.hold_button.text() == "Hold to set"
    with qtbot.waitSignal(dialog.confirmed, timeout=1000):
        QTest.mousePress(dialog.hold_button, LEFT)
    assert not dialog.isVisible()
    qtbot.wait(3 * HOLD_MS)
    assert confirmed == [True]


def test_early_release_does_nothing(
    qtbot: QtBot, dialog: ConfirmHoldDialog, confirmed: list[bool]
) -> None:
    _open(dialog)
    QTest.mousePress(dialog.hold_button, LEFT)
    QTest.mouseRelease(dialog.hold_button, LEFT)
    qtbot.wait(3 * HOLD_MS)
    assert confirmed == []
    assert dialog.isVisible()


@pytest.mark.parametrize("how", ["cancel", "close"])
def test_closing_does_nothing(
    qtbot: QtBot, dialog: ConfirmHoldDialog, confirmed: list[bool], how: str
) -> None:
    _open(dialog)
    QTest.mousePress(dialog.hold_button, LEFT)  # a hold in progress is dropped too
    if how == "cancel":
        dialog.cancel_button.click()
    else:
        dialog.close()
    qtbot.wait(3 * HOLD_MS)
    assert confirmed == []
    assert not dialog.isVisible()


def test_second_opening_starts_unchecked(dialog: ConfirmHoldDialog) -> None:
    _open(dialog, "Propellers are off")
    QTest.mouseClick(dialog.statement_button, LEFT)
    QTest.mouseClick(dialog.cancel_button, LEFT)
    _open(dialog, "Propellers are off")
    assert not dialog.statement_button.isChecked()
    assert not dialog.hold_button.isEnabled()


def test_hold_does_not_carry_over_to_another_action(
    qtbot: QtBot, dialog: ConfirmHoldDialog, confirmed: list[bool]
) -> None:
    _open(dialog)
    QTest.mousePress(dialog.hold_button, LEFT)
    _open(dialog)
    qtbot.wait(3 * HOLD_MS)
    assert confirmed == []
    assert dialog.isVisible()


def test_without_statement(dialog: ConfirmHoldDialog) -> None:
    _open(dialog, "Propellers are off")
    _open(dialog)
    assert dialog.statement_button.isHidden()
    assert dialog.hold_button.isEnabled()


def test_keyboard_does_not_confirm(
    qtbot: QtBot, dialog: ConfirmHoldDialog, confirmed: list[bool]
) -> None:
    _open(dialog, "Propellers are off")
    for key in (Qt.Key.Key_Return, Qt.Key.Key_Space, Qt.Key.Key_Tab, Qt.Key.Key_Space):
        QTest.keyClick(dialog, key)
    assert not dialog.statement_button.isChecked()
    assert dialog.isVisible()
    dialog.statement_button.setChecked(True)
    QTest.keyPress(dialog, Qt.Key.Key_Space)
    qtbot.wait(3 * HOLD_MS)
    assert confirmed == []


def test_button_sizes(dialog: ConfirmHoldDialog) -> None:
    _open(dialog, "ok")
    for button in (dialog.statement_button, dialog.hold_button, dialog.cancel_button):
        assert button.width() >= 48
        assert button.height() >= 48
    assert dialog.hold_button.height() >= theme.HOLD_PX
    assert dialog.cancel_button.text() == "CANCEL"
    assert dialog._title.font().pixelSize() == theme.TITLE_PX


def test_badge_draws_the_diamond(qtbot: QtBot) -> None:
    badge = StateBadge()
    qtbot.addWidget(badge)
    badge.set_state("CONFIRMED")
    image = badge._icon.grab().toImage()
    color = QColor(theme.state_style("CONFIRMED").color)
    middle = image.width() // 2
    assert image.pixelColor(middle, middle) == color
    assert image.pixelColor(middle // 2, middle // 2) != color
