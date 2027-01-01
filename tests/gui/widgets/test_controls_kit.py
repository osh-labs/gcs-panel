"""Contract tests of the S3 controls: buttons, segments, icons, pager."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from gcspanel_app import theme
from gcspanel_app.widgets.buttons import HoldButton, TouchButton, no_keyboard
from gcspanel_app.widgets.icons import ICONS, icon_pixmap
from gcspanel_app.widgets.pager import Pager
from gcspanel_app.widgets.segments import Segments

HOLD_MS = 30
LEFT = Qt.MouseButton.LeftButton


def _hold_button(qtbot: QtBot, hold_ms: int = HOLD_MS) -> tuple[HoldButton, list[bool]]:
    button = HoldButton("HOLD TO SET INDEX 1", hold_ms)
    qtbot.addWidget(button)
    button.show()
    seen: list[bool] = []
    button.held.connect(lambda: seen.append(True))
    return button, seen


def test_full_hold_emits_once(qtbot: QtBot) -> None:
    button, seen = _hold_button(qtbot)
    with qtbot.waitSignal(button.held, timeout=1000):
        QTest.mousePress(button, LEFT)
    qtbot.wait(3 * HOLD_MS)
    QTest.mouseRelease(button, LEFT)
    assert seen == [True]


def test_early_release_emits_nothing(qtbot: QtBot) -> None:
    button, seen = _hold_button(qtbot)
    QTest.mousePress(button, LEFT)
    QTest.mouseRelease(button, LEFT)
    assert button.progress() == 0.0
    qtbot.wait(3 * HOLD_MS)
    assert seen == []


def test_sliding_off_emits_nothing(qtbot: QtBot) -> None:
    button, seen = _hold_button(qtbot)
    QTest.mousePress(button, LEFT)
    outside = QPointF(button.width() + 40, button.height() + 40)
    move = QMouseEvent(
        QEvent.Type.MouseMove,
        outside,
        QPointF(button.mapToGlobal(QPoint(int(outside.x()), int(outside.y())))),
        Qt.MouseButton.NoButton,
        LEFT,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(button, move)
    assert not button.isDown()
    assert button.progress() == 0.0
    qtbot.wait(3 * HOLD_MS)
    assert seen == []


@pytest.mark.parametrize("how", ["disable", "hide"])
def test_losing_the_button_emits_nothing(qtbot: QtBot, how: str) -> None:
    button, seen = _hold_button(qtbot)
    QTest.mousePress(button, LEFT)
    if how == "disable":
        button.setEnabled(False)
    else:
        button.hide()
    assert button.progress() == 0.0
    qtbot.wait(3 * HOLD_MS)
    assert seen == []


def test_text_is_readable_at_half_progress(qtbot: QtBot) -> None:
    button, seen = _hold_button(qtbot, hold_ms=60_000)
    button.resize(400, theme.HOLD_PX)
    QTest.mousePress(button, LEFT)
    button._progress.setCurrentTime(30_000)
    assert button.progress() == pytest.approx(0.5, abs=0.01)
    image = button.grab().toImage()
    fill, text = QColor(theme.ACTION), QColor(theme.ON_ACTION)
    left = [
        image.pixelColor(x, y) for x in range(image.width() // 2 - 4) for y in range(image.height())
    ]
    right = [
        image.pixelColor(x, y)
        for x in range(image.width() // 2 + 4, image.width())
        for y in range(image.height())
    ]
    assert left.count(fill) > len(left) // 2
    assert left.count(text) > 0  # text drawn over the fill
    assert right.count(fill) == 0
    QTest.mouseRelease(button, LEFT)
    assert seen == []


def test_button_sizes_and_keyboard(qtbot: QtBot) -> None:
    plain = TouchButton("x")
    icon = TouchButton(icon="next")
    hold = HoldButton("HOLD", 1000)
    for button in (plain, icon, hold):
        qtbot.addWidget(button)
        button.show()
        assert button.width() >= theme.TOUCH_PX
        assert button.height() >= theme.TOUCH_PX
    assert hold.minimumHeight() >= theme.HOLD_PX
    assert not icon.icon().isNull()
    no_keyboard(plain)
    assert plain.focusPolicy() == Qt.FocusPolicy.NoFocus
    assert not plain.autoDefault()


@pytest.mark.parametrize("tone", ["normal", "caution", "mark"])
def test_tone_is_a_dynamic_property(qtbot: QtBot, tone: str) -> None:
    button = TouchButton("MARK", tone=tone)  # type: ignore[arg-type]
    hold = HoldButton("HOLD", 1000, tone=tone)  # type: ignore[arg-type]
    for widget in (button, hold):
        qtbot.addWidget(widget)
        assert widget.property("tone") == tone
        assert widget.tone() == tone


def test_segments_keep_exactly_one_checked(qtbot: QtBot) -> None:
    segments = Segments(["AUTO", "0-20 %", "5 MIN"])
    qtbot.addWidget(segments)
    segments.show()
    seen: list[int] = []
    segments.chosen.connect(seen.append)

    def checked() -> list[int]:
        return [i for i in range(3) if segments.button(i).isChecked()]

    assert segments.current() == 0
    assert checked() == [0]
    QTest.mouseClick(segments.button(2), LEFT)
    assert seen == [2]
    assert segments.current() == 2
    assert checked() == [2]
    QTest.mouseClick(segments.button(2), LEFT)  # a second press on the checked one
    assert seen == [2]
    assert checked() == [2]
    segments.set_current(1)
    assert seen == [2]
    assert segments.current() == 1
    assert checked() == [1]
    for index in range(3):
        button = segments.button(index)
        assert button.height() >= theme.TOUCH_PX
        assert button.width() >= theme.TOUCH_PX
        assert button.focusPolicy() == Qt.FocusPolicy.NoFocus


def test_segments_need_a_label() -> None:
    with pytest.raises(ValueError):
        Segments([])


@pytest.mark.parametrize("ratio", [1.0, 2.0])
@pytest.mark.parametrize("name", sorted(ICONS))
def test_every_icon_renders(qapp: QApplication, name: str, ratio: float) -> None:
    pixmap = icon_pixmap(name, 24, theme.TEXT, ratio=ratio)
    image = pixmap.toImage()
    assert image.width() == round(24 * ratio)
    assert pixmap.devicePixelRatio() == ratio
    drawn = sum(
        1
        for x in range(image.width())
        for y in range(image.height())
        if image.pixelColor(x, y).alpha() > 0
    )
    assert drawn > 0


def test_unknown_icon_raises(qapp: QApplication) -> None:
    with pytest.raises(KeyError):
        icon_pixmap("no such icon", 24, theme.TEXT)


def test_pager_uses_named_icon_buttons(qtbot: QtBot) -> None:
    pager = Pager()
    qtbot.addWidget(pager)
    pager.set_page_count(12)
    pager.set_page(10)
    pager.show()
    assert pager.text() == "11 / 12"
    assert pager.prev_button.accessibleName() == "previous page"
    assert pager.next_button.accessibleName() == "next page"
    assert pager.prev_button.text() == pager.next_button.text() == ""
    for button in (pager.prev_button, pager.next_button):
        assert button.width() >= theme.TOUCH_PX
        assert button.height() >= theme.TOUCH_PX
    assert pager.sizeHint().width() <= 170
    assert pager.width() <= 170
    QTest.mouseClick(pager.next_button, LEFT)
    assert pager.text() == "12 / 12"
    assert not pager.next_button.isEnabled()
