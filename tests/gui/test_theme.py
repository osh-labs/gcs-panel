from __future__ import annotations

import os
import subprocess
import sys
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


def test_every_state_keeps_its_shape() -> None:
    # The shapes did not change with the new colors; INFO replaced ACCENT in the state table.
    expected = {
        "IDLE": "ring",
        "ALLOWED": "circle",
        "RUNNING": "triangle",
        "CHECKING": "dash",
        "CONNECTED": "diamond",
        "OK": "circle",
        "ARMED": "square",
        "BLOCKED": "dash",
    }
    for state, shape in expected.items():
        assert theme.state_style(state).shape == shape
    assert all(theme.state_style(s).color != theme.ACTION for s in STATES)
    for state in ("IDLE", "ALLOWED", "RUNNING", "CHECKING", "CONNECTED"):
        assert theme.state_style(state).color == theme.INFO


def _luminance(color: str) -> float:
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def _contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


TEXT_COLORS = (
    "TEXT",
    "TEXT_DIM",
    "TEXT_OFF",
    "INFO",
    "GREEN",
    "YELLOW",
    "ORANGE",
    "RED",
    "MAGENTA",
)


@pytest.mark.parametrize("ground", ["BACKGROUND", "SURFACE", "CHROME"])
@pytest.mark.parametrize("text", TEXT_COLORS)
def test_text_contrast(text: str, ground: str) -> None:
    assert _contrast(getattr(theme, text), getattr(theme, ground)) >= 4.5


@pytest.mark.parametrize(
    ("text", "ground"),
    [
        ("ON_ACTION", "ACTION"),
        ("BACKGROUND", "BADGE"),
        ("TEXT", "SURFACE_RAISED"),
        ("TEXT_OFF", "SURFACE"),
        ("TEXT", "SELECTED_ROW"),
        ("TEXT", "ROW_ALT"),
        ("TEXT", "FAIL_TINT"),
        ("TEXT", "WARN_TINT"),
    ],
)
def test_other_contrast(text: str, ground: str) -> None:
    assert _contrast(getattr(theme, text), getattr(theme, ground)) >= 4.5


def test_series_colors_and_roles() -> None:
    assert theme.series_pen(0) == theme.SeriesStyle(theme.GREEN, (), 2.0)
    assert theme.series_pen(1) == theme.SeriesStyle(theme.YELLOW, (6.0, 4.0), 2.0)
    assert [theme.series_pen(i).color for i in range(2, 6)] == [
        theme.INFO,
        theme.MAGENTA,
        theme.ORANGE,
        theme.RED,
    ]
    assert theme.series_style("loss_before") == theme.SeriesStyle(theme.YELLOW, (6.0, 4.0), 2.0)
    assert theme.series_style("loss_after") == theme.SeriesStyle(theme.INFO, (), 2.0)
    assert theme.series_style("fec_rec") == theme.SeriesStyle(theme.GREEN, (), 2.0)


def test_sizes() -> None:
    assert theme.TOUCH_PX == 48
    assert not hasattr(theme, "BODY_PT")
    assert not hasattr(theme, "VALUE_PT")
    fonts = (
        (theme.body_font(), 16, False),
        (theme.body_font(bold=True), 16, True),
        (theme.small_font(), 14, False),
        (theme.label_font(), 15, False),
        (theme.title_font(), 17, True),
        (theme.value_font(), 42, True),
        (theme.value_mid_font(), 30, True),
    )
    for font, pixels, bold in fonts:
        assert font.pixelSize() == pixels
        assert font.bold() is bold
        assert font.family() == "JetBrains Mono"


def test_font_files_ship_in_the_package() -> None:
    for name in ("JetBrainsMono-Regular.ttf", "JetBrainsMono-Bold.ttf"):
        assert theme.font_file(name).read_bytes()[:4] == b"\x00\x01\x00\x00"
    assert "SIL Open Font License" in theme.font_file("OFL.txt").read_text(encoding="utf-8")


def test_load_fonts_twice_is_harmless(qtbot: QtBot) -> None:
    from PySide6.QtGui import QFontDatabase

    theme.load_fonts()
    families = QFontDatabase.families()
    theme.load_fonts()
    assert QFontDatabase.families() == families
    assert families.count("JetBrains Mono") == 1


def test_load_fonts_raises_for_a_missing_file(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(theme, "_FONT_FILES", ("JetBrainsMono-Missing.ttf",))
    with pytest.raises(RuntimeError, match="missing"):
        theme.load_fonts()


def test_load_fonts_without_an_application_raises() -> None:
    code = (
        "from gcspanel_app import theme\n"
        "try:\n"
        "    theme.load_fonts()\n"
        "except RuntimeError:\n"
        "    raise SystemExit(3)\n"
    )
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, timeout=60, check=False
    )
    assert result.returncode == 3, result.stderr.decode(errors="replace")[-400:]


def test_apply_theme(qtbot: QtBot) -> None:
    from PySide6.QtGui import QFontInfo
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    assert isinstance(app, QApplication)
    old = app.palette(), app.font(), app.styleSheet()
    try:
        theme.apply_theme(app)
        assert app.font().pixelSize() == theme.BODY_PX
        info = QFontInfo(theme.body_font())
        assert info.family() == "JetBrains Mono"
        assert info.pixelSize() == 16
        assert QFontInfo(theme.body_font(bold=True)).bold()
        assert app.palette().window().color().lightness() < 40
        assert app.palette().windowText().color().lightness() > 200
    finally:
        app.setPalette(old[0])
        app.setFont(old[1])
        app.setStyleSheet(old[2])
