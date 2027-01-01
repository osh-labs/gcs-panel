from __future__ import annotations

from enum import Enum

import pytest
from pytestqt.qtbot import QtBot

from gcspanel_app import theme

STATES = (
    "DISCONNECTED",
    "STALE",
    "NO SIGNAL",
    "NO SESSION",
    "ERRORS",
    "NO OUTPUT",
    "LOSS",
    "FEC ACTIVE",
    "OK",
    "UNKNOWN",
    "DROPPING",
    "IDLE",
    "PASS",
    "WARN",
    "FAIL",
    "ARMED",
    "DISARMED",
    "ALLOWED",
    "BLOCKED",
    "OVERRIDE ONLY",
    "LOCKED",
    "RUNNING",
    "CHECKING",
    "CONFIRMED",
    "NOT CONFIRMED",
    "FAILED",
    "REFUSED",
    "FILE ONLY",
    "NO READ-BACK",
    "NOT CONFIGURED",
    "CONNECTED",
    "UNREACHABLE",
    "AUTH FAILED",
    "HOST KEY MISMATCH",
    "ERROR",
)
SHAPES = {"circle", "triangle", "square", "cross", "dash", "ring", "diamond"}


@pytest.mark.parametrize("state", STATES)
def test_every_state_has_its_own_text_and_a_shape(state: str) -> None:
    style = theme.state_style(state)
    assert style.text == state
    assert style.shape in SHAPES


def test_no_two_states_share_shape_and_color() -> None:
    pairs = {(theme.state_style(s).shape, theme.state_style(s).color) for s in STATES}
    assert len(pairs) == len(STATES)


@pytest.mark.parametrize(
    "bad", ["BLOCKED", "FAILED", "REFUSED", "HOST KEY MISMATCH", "AUTH FAILED"]
)
def test_bad_states_do_not_look_like_good_ones(bad: str) -> None:
    style = theme.state_style(bad)
    assert style.color != theme.GREEN
    for good in ("OK", "PASS", "DISARMED", "ALLOWED", "CONFIRMED", "CONNECTED"):
        assert style.shape != theme.state_style(good).shape


@pytest.mark.parametrize("state", ["", "SOMETHING ELSE", "ok"])
def test_unlisted_state_is_unknown(state: str) -> None:
    assert theme.state_style(state) == theme.state_style("UNKNOWN")


def test_str_enum_members_are_accepted() -> None:
    class State(str, Enum):  # noqa: UP042 - the core enums have this form
        NO_SIGNAL = "NO SIGNAL"

    assert theme.state_style(State.NO_SIGNAL).text == "NO SIGNAL"


def test_series_differ_by_dash_and_neighbors_by_color() -> None:
    styles = [theme.series_pen(i) for i in range(20)]
    assert len({style.dash for style in styles}) == 20
    assert all(a.color != b.color for a, b in zip(styles, styles[1:], strict=False))
    with pytest.raises(ValueError):
        theme.series_pen(-1)


def test_sizes() -> None:
    assert theme.TOUCH_PX == 48
    assert theme.body_font().pointSize() >= 14
    assert theme.value_font().pointSize() >= 28


def test_apply_theme(qtbot: QtBot) -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    assert isinstance(app, QApplication)
    old = app.palette(), app.font(), app.styleSheet()
    try:
        theme.apply_theme(app)
        assert app.font().pointSize() >= 14
        assert app.palette().window().color().lightness() < 40
        assert app.palette().windowText().color().lightness() > 200
    finally:
        app.setPalette(old[0])
        app.setFont(old[1])
        app.setStyleSheet(old[2])
