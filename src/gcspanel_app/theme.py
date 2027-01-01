"""Colors, fonts, and sizes for the whole GUI. No other module defines any of them."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from importlib.resources.abc import Traversable
from typing import Literal

from PySide6.QtCore import QByteArray
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

TOUCH_PX: int = 48
SPACING_PX: int = 8
SMALL_PX: int = 14
LABEL_PX: int = 15
BODY_PX: int = 16
TITLE_PX: int = 17
VALUE_PX: int = 42
VALUE_MID_PX: int = 30
HOLD_PX: int = 52  # height of a hold button
RADIUS_PX: int = 4

BACKGROUND = "#0a120e"  # page and plot
SURFACE = "#0f1a15"  # panel body
SURFACE_RAISED = "#1b2724"  # button
CHROME = "#1e272a"  # navigation, panel header, footer
DIVIDER = "#2b3833"  # line inside a panel, border of a disabled button
BORDER = "#46564f"  # border of a panel
EDGE = "#62756c"  # border of an enabled button
GRID = "#5f8570"  # plot grid, drawn at half opacity
TEXT = "#edf4ef"
TEXT_DIM = "#a3b5ab"
TEXT_OFF = "#8fa197"  # text of a disabled button
ACTION = "#1a78c2"  # selected, and hold progress. Never a state
ON_ACTION = "#ffffff"
INFO = "#58e0e0"  # neutral state, and loss after FEC

RED = "#ff7468"
ORANGE = "#ff9f4a"
YELLOW = "#ffbf2b"
GREEN = "#7df0a0"
MAGENTA = "#ff8ae6"
MARKER = YELLOW
BADGE = "#9fd8ad"  # panel number, with BACKGROUND text

FAIL_TINT = "#2c1614"
WARN_TINT = "#2a2210"
SELECTED_ROW = "#173a55"
ROW_ALT = "#14211b"

# Alias kept until the cleanup slice removes it. ACTION is never the color of a state.
ACCENT = ACTION

FONT_FAMILY = "JetBrains Mono"
_FONT_PACKAGE = "gcspanel_app"
_FONT_FILES: tuple[str, ...] = ("JetBrainsMono-Regular.ttf", "JetBrainsMono-Bold.ttf")
_loaded_fonts: set[str] = set()

NO_VALUE = "\N{EM DASH}"


@dataclass(frozen=True)
class StateStyle:
    """How a state looks. The text and the shape carry the meaning without the color."""

    text: str
    shape: str  # "circle", "triangle", "square", "cross", "dash", "ring", or "diamond"
    color: str
    dim: bool


@dataclass(frozen=True)
class SeriesStyle:
    """Line style of one plot series. An empty dash pattern is a solid line."""

    color: str
    dash: tuple[float, ...]
    width: float


_UNKNOWN = StateStyle("UNKNOWN", "dash", TEXT_DIM, True)

# No two entries share a shape and color pair; tests/gui/test_theme.py checks this.
_STATE_STYLES: dict[str, StateStyle] = {
    style.text: style
    for style in (
        _UNKNOWN,
        # Link receive and transmit states
        StateStyle("DISCONNECTED", "cross", TEXT_DIM, True),
        StateStyle("STALE", "ring", TEXT_DIM, True),
        StateStyle("NO SIGNAL", "cross", RED, False),
        StateStyle("NO SESSION", "ring", ORANGE, False),
        StateStyle("ERRORS", "triangle", RED, False),
        StateStyle("NO OUTPUT", "square", RED, False),
        StateStyle("LOSS", "triangle", ORANGE, False),
        StateStyle("FEC ACTIVE", "triangle", YELLOW, False),
        StateStyle("OK", "circle", GREEN, False),
        StateStyle("DROPPING", "square", ORANGE, False),
        StateStyle("IDLE", "ring", INFO, False),
        # Preflight results
        StateStyle("PASS", "square", GREEN, False),
        StateStyle("WARN", "circle", YELLOW, False),
        StateStyle("FAIL", "circle", RED, False),
        # Vehicle
        StateStyle("ARMED", "square", MAGENTA, False),
        StateStyle("DISARMED", "ring", GREEN, False),
        # Interlock verdicts and feature locks. A state that stops an action, or reports that one
        # failed, never has the shape of a good state, so it differs without the color too.
        StateStyle("ALLOWED", "circle", INFO, False),
        StateStyle("BLOCKED", "dash", ORANGE, False),
        StateStyle("OVERRIDE ONLY", "square", YELLOW, False),
        StateStyle("LOCKED", "square", TEXT_DIM, True),
        # Progress and result of an action
        StateStyle("RUNNING", "triangle", INFO, False),
        StateStyle("CHECKING", "dash", INFO, False),
        StateStyle("CONFIRMED", "diamond", GREEN, False),
        StateStyle("NOT CONFIRMED", "ring", YELLOW, False),
        StateStyle("FAILED", "dash", RED, False),
        StateStyle("REFUSED", "cross", ORANGE, False),
        StateStyle("FILE ONLY", "dash", YELLOW, False),
        StateStyle("NO READ-BACK", "circle", ORANGE, False),
        # Air unit connection
        StateStyle("NOT CONFIGURED", "circle", TEXT_DIM, True),
        StateStyle("CONNECTED", "diamond", INFO, False),
        StateStyle("UNREACHABLE", "cross", YELLOW, False),
        StateStyle("AUTH FAILED", "cross", MAGENTA, False),
        StateStyle("HOST KEY MISMATCH", "triangle", MAGENTA, False),
        StateStyle("ERROR", "dash", MAGENTA, False),
    )
}

_SERIES_COLORS = (GREEN, YELLOW, INFO, MAGENTA, ORANGE, RED)
# Lengths are in units of the line width.
_SERIES_DASHES: tuple[tuple[float, ...], ...] = (
    (),
    (6.0, 4.0),
    (1.5, 2.5),
    (8.0, 3.0, 1.5, 3.0),
    (12.0, 4.0),
    (8.0, 3.0, 1.5, 3.0, 1.5, 3.0),
)


def state_style(state: str) -> StateStyle:
    """Return the style of a state text. An unlisted text gets the UNKNOWN style."""
    return _STATE_STYLES.get(state, _UNKNOWN)


def series_pen(index: int) -> SeriesStyle:
    """Return the line style for a series. Every index has its own dash pattern."""
    if index < 0:
        raise ValueError("series index must not be negative")
    if index < len(_SERIES_DASHES):
        dash = _SERIES_DASHES[index]
    else:
        dash = (10.0 + index, 4.0)
    return SeriesStyle(_SERIES_COLORS[index % len(_SERIES_COLORS)], dash, 2.0)


_SERIES_ROLES: dict[str, SeriesStyle] = {
    "loss_before": SeriesStyle(YELLOW, (6.0, 4.0), 2.0),
    "loss_after": SeriesStyle(INFO, (), 2.0),
    "fec_rec": SeriesStyle(GREEN, (), 2.0),
}


def series_style(role: Literal["loss_before", "loss_after", "fec_rec"]) -> SeriesStyle:
    """Return the line style of a named packet series."""
    return _SERIES_ROLES[role]


def font_file(name: str) -> Traversable:
    """Return a file of the fonts directory that ships inside the package."""
    return resources.files(_FONT_PACKAGE).joinpath("fonts", name)


def load_fonts() -> None:
    """Register the bundled fonts with Qt. Calling it again does nothing.

    Raises RuntimeError without a QGuiApplication, because Qt ends the process then, and when a
    file is missing or does not load. There is no fallback: every layout depends on the widths.
    """
    if QGuiApplication.instance() is None:
        raise RuntimeError("load_fonts needs a QApplication")
    for name in _FONT_FILES:
        if name in _loaded_fonts:
            continue
        try:
            data = font_file(name).read_bytes()
        except OSError as error:
            raise RuntimeError(f"font file {name} is missing") from error
        font_id = QFontDatabase.addApplicationFontFromData(QByteArray(data))
        if font_id < 0 or FONT_FAMILY not in QFontDatabase.applicationFontFamilies(font_id):
            raise RuntimeError(f"font file {name} did not load as {FONT_FAMILY}")
        _loaded_fonts.add(name)


def body_font(*, bold: bool = False) -> QFont:
    return _font(BODY_PX, bold)


def small_font(*, bold: bool = False) -> QFont:
    return _font(SMALL_PX, bold)


def label_font(*, bold: bool = False) -> QFont:
    return _font(LABEL_PX, bold)


def title_font() -> QFont:
    return _font(TITLE_PX, True)


def value_font() -> QFont:
    return _font(VALUE_PX, True)


def value_mid_font() -> QFont:
    return _font(VALUE_MID_PX, True)


def lines_height(metrics: QFontMetrics, lines: int) -> int:
    """Height of a label with this many lines.

    A laid-out line can be a pixel higher than `lineSpacing()`, depending on the font and its
    hinting, so the text is measured instead.
    """
    return metrics.size(0, "\n".join("0" * lines)).height()


def _font(pixels: int, bold: bool) -> QFont:
    """Name the family only. The files are registered by load_fonts."""
    font = QFont(FONT_FAMILY)
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPixelSize(pixels)
    font.setBold(bold)
    return font


# Fonts are set with setFont, not here, because a style sheet font overrides setFont.
# Equal selectors: the later rule wins. Focus comes before the tones so it does not hide a
# tone border; disabled comes last and overrides a tone. A disabled button has no fill.
_STYLE_SHEET = f"""
QPushButton {{
    background: {SURFACE_RAISED}; color: {TEXT};
    border: 2px solid {EDGE}; border-radius: {RADIUS_PX}px; padding: 4px 12px;
}}
QPushButton:focus {{ border-color: {TEXT}; }}
QPushButton[tone="caution"] {{ border-color: {ORANGE}; }}
QPushButton[tone="mark"] {{ border-color: {YELLOW}; color: {YELLOW}; }}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton:checked {{ background: {ACTION}; color: {ON_ACTION}; border-color: {ACTION}; }}
QPushButton:disabled {{ background: transparent; color: {TEXT_OFF}; border-color: {DIVIDER}; }}
QFrame#tile {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: {RADIUS_PX}px; }}
"""


def apply_theme(app: QApplication) -> None:
    """Load the bundled fonts and apply the dark, high-contrast theme to the application."""
    load_fonts()
    app.setStyle("Fusion")
    palette = QPalette()
    role = QPalette.ColorRole
    for color_role, color in (
        (role.Window, BACKGROUND),
        (role.WindowText, TEXT),
        (role.Base, SURFACE),
        (role.AlternateBase, ROW_ALT),
        (role.Text, TEXT),
        (role.PlaceholderText, TEXT_DIM),
        (role.Button, SURFACE_RAISED),
        (role.ButtonText, TEXT),
        (role.BrightText, RED),
        (role.ToolTipBase, SURFACE_RAISED),
        (role.ToolTipText, TEXT),
        (role.Link, INFO),
        (role.Highlight, SELECTED_ROW),
        (role.HighlightedText, TEXT),
    ):
        palette.setColor(color_role, QColor(color))
    for color_role in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, color_role, QColor(TEXT_OFF))
    app.setPalette(palette)
    app.setFont(body_font())
    app.setStyleSheet(_STYLE_SHEET)
