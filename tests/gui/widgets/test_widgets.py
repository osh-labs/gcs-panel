from __future__ import annotations

import re
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from pytestqt.qtbot import QtBot

from gcspanel_app import theme
from gcspanel_app.widgets import Pager, SegmentMeter, StateBadge, TouchButton, ValueCell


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


# Tile was removed; ValueCell replaced it on the Controls page.
@pytest.mark.parametrize("missing", [None, "", theme.NO_VALUE])
def test_value_cell_without_value(qtbot: QtBot, missing: str | None) -> None:
    cell = ValueCell("RSSI")
    qtbot.addWidget(cell)
    assert cell.value_text() == "\N{EM DASH}"
    cell.set_value("-52")
    assert cell.value_text() == "-52"
    assert theme.TEXT in cell.value.styleSheet()
    cell.set_value(missing)
    assert cell.value_text() == "\N{EM DASH}"
    assert theme.TEXT_DIM in cell.value.styleSheet()


def test_value_cell_dim_and_fonts(qtbot: QtBot) -> None:
    cell = ValueCell("SNR")
    qtbot.addWidget(cell)
    cell.set_value("0")
    assert cell.value_text() == "0"
    assert theme.TEXT in cell.value.styleSheet()
    cell.set_value("0", dim=True)
    assert theme.TEXT_DIM in cell.value.styleSheet()
    assert cell.label_text() == "SNR"
    assert cell.value.font().pixelSize() == theme.VALUE_PX
    assert cell.label.font().pixelSize() == theme.SMALL_PX


# BarMeter was removed; SegmentMeter replaced it.
def test_segment_meter(qtbot: QtBot) -> None:
    meter = SegmentMeter(-100, -20)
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


_APP_DIR = Path(__file__).resolve().parents[3] / "src" / "gcspanel_app"
_STYLE_OUTSIDE_THEME = re.compile(r"#[0-9a-fA-F]{3,8}\b|setPointSize|setPixelSize|QFont\(")


def test_colors_and_fonts_are_defined_only_in_the_theme() -> None:
    files = [p for p in sorted(_APP_DIR.rglob("*.py")) if p != _APP_DIR / "theme.py"]
    assert len(files) > 10
    found = [
        f"{path.relative_to(_APP_DIR)}:{number}: {line.strip()}"
        for path in files
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if _STYLE_OUTSIDE_THEME.search(line)
    ]
    assert found == []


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
