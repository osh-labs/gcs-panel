from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from pytestqt.qtbot import QtBot

from gcspanel_app import theme
from gcspanel_app.widgets import BarMeter, Pager, StateBadge, Tile, TouchButton


def test_touch_button_size(qtbot: QtBot) -> None:
    button = TouchButton("x")
    qtbot.addWidget(button)
    assert button.minimumWidth() >= 48
    assert button.minimumHeight() >= 48
    button.setText("A much longer button text")
    assert button.minimumWidth() >= button.fontMetrics().horizontalAdvance(button.text())


def test_pager(qtbot: QtBot) -> None:
    pager = Pager()
    qtbot.addWidget(pager)
    pages: list[int] = []
    pager.pageChanged.connect(pages.append)
    for button in (pager.prev_button, pager.next_button):
        assert button.minimumWidth() >= 48
        assert button.minimumHeight() >= 48
        assert not button.isEnabled()
    pager.set_page_count(3)
    assert pager.text() == "1 / 3"
    for _ in range(3):
        QTest.mouseClick(pager.next_button, Qt.MouseButton.LeftButton)
    assert pager.text() == "3 / 3"
    assert not pager.next_button.isEnabled()
    QTest.mouseClick(pager.prev_button, Qt.MouseButton.LeftButton)
    assert pages == [1, 2, 1]
    pager.set_page_count(0)
    assert pager.text() == "1 / 1"
    assert pages == [1, 2, 1, 0]


@pytest.mark.parametrize("missing", [None, "", theme.NO_VALUE])
def test_tile_without_value(qtbot: QtBot, missing: str | None) -> None:
    tile = Tile("RSSI", "dBm")
    qtbot.addWidget(tile)
    assert tile.value_text() == "\N{EM DASH}"
    tile.set_value("-52")
    assert tile.value_text() == "-52"
    assert not tile._unit.isHidden()
    tile.set_value(missing)
    assert tile.value_text() == "\N{EM DASH}"
    assert tile._unit.isHidden()


def test_tile_dim_and_lines(qtbot: QtBot) -> None:
    tile = Tile("SNR", "dB")
    qtbot.addWidget(tile)
    tile.set_value("0")
    assert tile.value_text() == "0"
    assert theme.TEXT in tile._value.styleSheet()
    tile.set_value("0", dim=True)
    assert theme.TEXT_DIM in tile._value.styleSheet()
    tile.set_lines(["min 1", "<b>max</b> 2"])
    assert tile.lines_text() == "min 1\n<b>max</b> 2"
    assert tile._value.font().pixelSize() == theme.VALUE_PX
    assert tile._lines.font().pixelSize() == theme.BODY_PX


def test_bar_meter(qtbot: QtBot) -> None:
    meter = BarMeter(-100, -20)
    qtbot.addWidget(meter)
    assert meter.fraction() is None
    assert meter.text() == "no value"
    for value, fraction in ((-100, 0.0), (-60, 0.5), (0, 1.0), (-200, 0.0)):
        meter.set_value(value)
        assert meter.fraction() == pytest.approx(fraction)
        assert meter.text() == ""
    meter.set_value(float("nan"))
    assert meter.text() == "no value"
    meter.set_value(None)
    assert meter.fraction() is None
    assert not meter.grab().isNull()


def test_state_badge(qtbot: QtBot) -> None:
    badge = StateBadge()
    qtbot.addWidget(badge)
    assert badge.state_text() == "UNKNOWN"
    badge.set_state("LOSS", "2.1 %")
    assert badge.state_text() == "LOSS"
    assert badge.detail_text() == "2.1 %"
    badge.set_state("")
    assert badge.state_text() == "UNKNOWN"
    assert badge.detail_text() == ""


# One state per shape: circle, triangle, square, cross, dash, ring.
@pytest.mark.parametrize("state", ["OK", "LOSS", "FAIL", "NO SIGNAL", "UNKNOWN", "IDLE", "PASS"])
def test_state_badge_draws_the_shape(qtbot: QtBot, state: str) -> None:
    badge = StateBadge()
    qtbot.addWidget(badge)
    badge.set_state(state)
    image = badge._icon.grab().toImage()
    color = QColor(theme.state_style(state).color)
    pixels = [image.pixelColor(x, y) for x in range(24) for y in range(24)]
    assert pixels.count(color) > 20
