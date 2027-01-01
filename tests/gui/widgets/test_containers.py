"""Contract tests for the containers: labels, panel, rows, value cell, and banner (Ref C, S4)."""

from __future__ import annotations

import math
from collections.abc import Callable

import pytest
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QWidget
from pytestqt.qtbot import QtBot

from gcspanel_app import theme
from gcspanel_app.widgets.badge import StateBadge
from gcspanel_app.widgets.banner import BANNER_PX, NOTICE_MAX_PX, Banner, fit_lines
from gcspanel_app.widgets.labels import ElidedLabel, age_text, set_dim, text_label
from gcspanel_app.widgets.panel import HEADER_PX, KeyValueRows, Panel, ValueCell

LONG = "x" * 250 + " " + "y" * 249  # 500 characters
PARENT_PX = 600


def _host(qtbot: QtBot, child: QWidget) -> QWidget:
    parent = QWidget()
    layout = QHBoxLayout(parent)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(child)
    qtbot.addWidget(parent)
    parent.resize(PARENT_PX, 120)
    parent.show()
    qtbot.waitExposed(parent)
    return parent


def _assert_not_widened(
    qtbot: QtBot, child: QWidget, set_short: Callable[[], None], set_long: Callable[[], None]
) -> QWidget:
    """The minimum width after a short text stays the same after a text of 500 characters."""
    parent = _host(qtbot, child)
    set_short()
    QApplication.processEvents()
    before_hint = parent.minimumSizeHint().width()
    set_long()
    QApplication.processEvents()
    assert parent.minimumSizeHint().width() == before_hint
    assert parent.minimumSizeHint().width() <= PARENT_PX
    assert parent.width() == PARENT_PX
    assert child.width() <= PARENT_PX
    return parent


def _color(label: QLabel) -> str:
    return label.styleSheet()


# Labels


def test_elided_label_keeps_the_full_text_and_does_not_widen(qtbot: QtBot) -> None:
    label = ElidedLabel()
    parent = _assert_not_widened(
        qtbot, label, lambda: label.show_text("short"), lambda: label.show_text(LONG)
    )
    assert label.parent() is parent
    assert label.full_text == LONG
    assert len(label.full_text) == 500
    assert label.text() != LONG
    assert label.text().endswith("\N{HORIZONTAL ELLIPSIS}")
    assert label.fontMetrics().horizontalAdvance(label.text()) <= label.width()


def test_elided_label_fonts() -> None:
    assert ElidedLabel().font().pixelSize() == theme.BODY_PX
    assert not ElidedLabel().font().bold()
    assert ElidedLabel(bold=True).font().bold()
    assert ElidedLabel(font=theme.small_font()).font().pixelSize() == theme.SMALL_PX


def test_elided_label_color_and_dim() -> None:
    label = ElidedLabel(dim=True)
    assert theme.TEXT_DIM in _color(label)
    set_dim(label, False)
    assert theme.TEXT in _color(label)
    assert theme.TEXT_DIM not in _color(label)
    label.set_color(theme.RED)
    assert theme.RED in _color(label)


def test_text_label() -> None:
    label = text_label("READ BACK", bold=True)
    assert label.text() == "READ BACK"
    assert label.font().bold()
    assert label.font().pixelSize() == theme.BODY_PX
    assert theme.TEXT in _color(label)
    dim = text_label("x", dim=True, font=theme.small_font())
    assert theme.TEXT_DIM in _color(dim)
    assert dim.font().pixelSize() == theme.SMALL_PX
    set_dim(dim, False)
    assert theme.TEXT_DIM not in _color(dim)


@pytest.mark.parametrize(
    ("age_s", "text"),
    [
        (0.2, "0.2 s ago"),
        (0.4, "0.4 s ago"),
        (0.8, "0.8 s ago"),
        (1.0, "1.0 s ago"),
        (2.5, "2.5 s ago"),
        (3.5, "3.5 s ago"),
        (7.5, "7.5 s ago"),
        (8.0, "8.0 s ago"),
        (12.0, "12 s ago"),
        (59.9, "59 s ago"),
        (14 * 60.0, "14 min ago"),
        (7200.0, "2 h ago"),
        (math.inf, "age unknown"),
        (math.nan, "age unknown"),
        (-1.0, "age unknown"),
    ],
)
def test_age_text(age_s: float, text: str) -> None:
    assert age_text(age_s) == text


# Badge


def test_badge_small_text(qtbot: QtBot) -> None:
    badge = StateBadge()
    qtbot.addWidget(badge)
    badge.set_state("LOSS", "2.1 %")
    assert badge._text.font().pixelSize() == theme.BODY_PX
    assert badge._icon.width() == 18
    badge.set_small(True)
    assert badge._text.font().pixelSize() == theme.SMALL_PX
    assert badge._text.font().bold()
    assert badge._detail.font().pixelSize() == theme.SMALL_PX
    assert badge.state_text() == "LOSS"
    badge.set_small(False)
    assert badge._text.font().pixelSize() == theme.BODY_PX


# Panel


def test_panel_header_number_and_title(qtbot: QtBot) -> None:
    panel = Panel(1, "RSSI")
    qtbot.addWidget(panel)
    assert panel.header.height() == HEADER_PX
    assert panel.number_label is not None
    assert panel.number_label.text() == "01"
    assert panel.title() == "RSSI"
    assert panel.title_label.font().pixelSize() == theme.TITLE_PX
    margins = panel.body.contentsMargins()
    assert (margins.left(), margins.top(), margins.right(), margins.bottom()) == (12, 12, 12, 12)
    extra = QLabel("x")
    panel.add_header_widget(extra)
    panel.body.addWidget(QLabel("body"))
    assert extra.parent() is panel.header


def test_panel_without_number_and_padding() -> None:
    panel = Panel(None, "APPLICATIONS", padding=6)
    assert panel.number_label is None
    assert panel.body.contentsMargins().left() == 6


# Rows


def test_key_value_rows_shows_the_rows(qtbot: QtBot) -> None:
    rows = KeyValueRows(3)
    qtbot.addWidget(rows)
    rows.set_rows([("channel", "165"), ("txpower", "5")])
    assert rows.texts() == (("channel", "165"), ("txpower", "5"))
    assert [row.isVisibleTo(rows) for row in rows._rows] == [True, True, False]
    assert all(row.height() == 34 for row in rows._rows)
    assert theme.TEXT_DIM in _color(rows._rows[0].key)
    assert theme.TEXT_DIM not in _color(rows._rows[0].value)


def test_key_value_rows_one_row_too_many(qtbot: QtBot) -> None:
    rows = KeyValueRows(3)
    qtbot.addWidget(rows)
    rows.set_rows([("a", "1"), ("b", "2"), ("c", "3"), ("d", "4")])
    assert rows.texts() == (("a", "1"), ("b", "2"), ("+2 more", ""))
    rows.set_rows([("a", "1"), ("b", "2"), ("c", "3")])
    assert rows.texts() == (("a", "1"), ("b", "2"), ("c", "3"))


def test_key_value_rows_dim(qtbot: QtBot) -> None:
    rows = KeyValueRows(2, row_px=40)
    qtbot.addWidget(rows)
    rows.set_rows([("a", "1")], dim=True)
    assert theme.TEXT_DIM in _color(rows._rows[0].value)
    assert rows._rows[0].height() == 40
    rows.set_rows([("a", "1")])
    assert theme.TEXT_DIM not in _color(rows._rows[0].value)


def test_key_value_rows_long_text_does_not_widen(qtbot: QtBot) -> None:
    rows = KeyValueRows(2)
    parent = _assert_not_widened(
        qtbot, rows, lambda: rows.set_rows([("a", "1")]), lambda: rows.set_rows([(LONG, LONG)])
    )
    assert rows.parent() is parent
    assert rows.texts() == ((LONG, LONG),)
    assert rows._rows[0].key.full_text == LONG


def test_key_value_rows_needs_a_row() -> None:
    with pytest.raises(ValueError):
        KeyValueRows(0)


# Value cell


def test_value_cell_none_shows_the_em_dash(qtbot: QtBot) -> None:
    cell = ValueCell("SERVICE")
    qtbot.addWidget(cell)
    assert cell.label_text() == "SERVICE"
    assert cell.label.font().pixelSize() == theme.SMALL_PX
    assert cell.value.font().pixelSize() == theme.VALUE_PX
    cell.set_value(None)
    assert cell.value_text() == theme.NO_VALUE
    assert theme.TEXT_DIM in _color(cell.value)
    cell.set_value("")
    assert cell.value_text() == theme.NO_VALUE
    cell.set_value("active")
    assert cell.value_text() == "active"
    assert theme.TEXT_DIM not in _color(cell.value)
    cell.set_value("active", dim=True)
    assert theme.TEXT_DIM in _color(cell.value)


def test_value_cell_font_and_long_text(qtbot: QtBot) -> None:
    cell = ValueCell("MODE", value_font=theme.value_mid_font())
    assert cell.value.font().pixelSize() == theme.VALUE_MID_PX
    parent = _assert_not_widened(
        qtbot, cell, lambda: cell.set_value("5"), lambda: cell.set_value(LONG)
    )
    assert cell.parent() is parent
    assert cell.value_text() == LONG


# Banner


@pytest.mark.parametrize(
    ("state", "alarm", "border"),
    [
        ("ARMED", "", theme.MAGENTA),
        ("UNKNOWN", "", theme.YELLOW),
        ("", "", theme.YELLOW),
        ("DISARMED", "", theme.BORDER),
        ("LOCKED", "", theme.BORDER),
        ("DISARMED", "the action log could not be written", theme.RED),
        ("ARMED", "the action log could not be written", theme.RED),
        ("UNKNOWN", "the action log could not be written", theme.RED),
    ],
)
def test_banner_border(qtbot: QtBot, state: str, alarm: str, border: str) -> None:
    banner = Banner()
    qtbot.addWidget(banner)
    banner.show_state(state, ["first"], alarm=alarm)
    assert banner.border_color() == border
    assert border in banner.styleSheet()
    assert banner.badge.state_text() == theme.state_style(state).text


def test_banner_lines(qtbot: QtBot) -> None:
    banner = Banner()
    qtbot.addWidget(banner)
    assert banner.height() == BANNER_PX
    banner.show_state("ARMED", ["one", "two", "three", "four"])
    assert banner.line_texts() == ("one", "two", "three")
    first, second, third = banner.line_labels
    assert first.font().pixelSize() == theme.LABEL_PX
    assert theme.TEXT in _color(first)
    assert theme.TEXT_DIM in _color(second)
    assert theme.TEXT_DIM in _color(third)
    banner.show_state("ARMED", ["one"])
    assert banner.line_texts() == ("one",)
    assert not second.isVisibleTo(banner)


def test_fit_lines_keeps_the_alarm_first_and_shortens_the_longest_line() -> None:
    assert fit_lines("", ["a", "b"]) == ["a", "b"]
    assert fit_lines("alarm", ["a", "b"]) == ["alarm", "a", "b"]
    long_a, long_b = "x" * 70, "y" * 70
    assert fit_lines("alarm", [long_a, long_b, "known"]) == ["alarm; known", long_a, long_b]
    assert fit_lines("", ["short", long_a, long_b, "known"]) == ["short; known", long_a, long_b]
    assert len(fit_lines("alarm", ["a", "b", "c", "d", "e"])) == 3


def test_banner_alarm_replaces_the_first_line(qtbot: QtBot) -> None:
    banner = Banner()
    qtbot.addWidget(banner)
    banner.show_state("DISARMED", ["reason", "last known"], alarm="log failed")
    assert banner.line_texts() == ("log failed", "last known")
    assert theme.RED in _color(banner.line_labels[0])
    banner.show_state("DISARMED", [], alarm="log failed")
    assert banner.line_texts() == ("log failed",)
    banner.show_state("DISARMED", ["reason", "last known"])
    assert banner.line_texts() == ("reason", "last known")
    assert theme.RED not in _color(banner.line_labels[0])


def test_banner_notice(qtbot: QtBot) -> None:
    banner = Banner()
    qtbot.addWidget(banner)
    assert banner.notice_text() == ""
    assert not banner._notice_frame.isVisibleTo(banner)
    banner.show_state("DISARMED", ["reason"], notice="DEMO")
    assert banner.notice_text() == "DEMO"
    assert banner._notice_frame.isVisibleTo(banner)
    assert theme.ORANGE in banner.styleSheet()
    banner.show_state("DISARMED", ["reason"])
    assert not banner._notice_frame.isVisibleTo(banner)


def test_banner_long_text_does_not_widen(qtbot: QtBot) -> None:
    banner = Banner()
    parent = _assert_not_widened(
        qtbot,
        banner,
        lambda: banner.show_state("ARMED", ["a", "b", "c"]),
        lambda: banner.show_state("ARMED", [LONG, LONG, LONG]),
    )
    assert banner.line_texts() == (LONG, LONG, LONG)
    banner.show_state("ARMED", [], alarm=LONG)
    QApplication.processEvents()
    assert parent.minimumSizeHint().width() <= PARENT_PX
    assert banner.width() == PARENT_PX
    assert banner.line_texts() == (LONG,)


def test_banner_long_notice_is_capped(qtbot: QtBot) -> None:
    banner = Banner()
    parent = _host(qtbot, banner)
    banner.show_state("DISARMED", ["reason"], notice=LONG)
    QApplication.processEvents()
    assert banner.notice_text() == LONG
    assert banner._notice_frame.width() == NOTICE_MAX_PX
    assert parent.minimumSizeHint().width() <= PARENT_PX
    assert parent.width() == PARENT_PX
