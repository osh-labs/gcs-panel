"""Colors, fonts, and sizes for the whole GUI. No other module defines any of them."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor, QFont, QFontMetrics, QPalette
from PySide6.QtWidgets import QApplication

TOUCH_PX: int = 48
BODY_PT: int = 14
VALUE_PT: int = 28
SPACING_PX: int = 8

BACKGROUND = "#0b0f14"
SURFACE = "#18202a"
SURFACE_RAISED = "#263342"
BORDER = "#4a5b6e"
TEXT = "#f4f7fa"
TEXT_DIM = "#93a1b0"
ACCENT = "#4db5ff"
MARKER = "#ffffff"

RED = "#ff5a52"
ORANGE = "#ff9a3d"
YELLOW = "#ffd84a"
GREEN = "#4fdc7c"
MAGENTA = "#ff7be5"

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
        StateStyle("IDLE", "ring", ACCENT, False),
        # Preflight results
        StateStyle("PASS", "square", GREEN, False),
        StateStyle("WARN", "circle", YELLOW, False),
        StateStyle("FAIL", "circle", RED, False),
        # Vehicle
        StateStyle("ARMED", "square", MAGENTA, False),
        StateStyle("DISARMED", "ring", GREEN, False),
        # Interlock verdicts and feature locks. A state that stops an action, or reports that one
        # failed, never has the shape of a good state, so it differs without the color too.
        StateStyle("ALLOWED", "circle", ACCENT, False),
        StateStyle("BLOCKED", "dash", ORANGE, False),
        StateStyle("OVERRIDE ONLY", "square", YELLOW, False),
        StateStyle("LOCKED", "square", TEXT_DIM, True),
        # Progress and result of an action
        StateStyle("RUNNING", "triangle", ACCENT, False),
        StateStyle("CHECKING", "dash", ACCENT, False),
        StateStyle("CONFIRMED", "diamond", GREEN, False),
        StateStyle("NOT CONFIRMED", "ring", YELLOW, False),
        StateStyle("FAILED", "dash", RED, False),
        StateStyle("REFUSED", "cross", ORANGE, False),
        StateStyle("FILE ONLY", "dash", YELLOW, False),
        StateStyle("NO READ-BACK", "circle", ORANGE, False),
        # Air unit connection
        StateStyle("NOT CONFIGURED", "circle", TEXT_DIM, True),
        StateStyle("CONNECTED", "diamond", ACCENT, False),
        StateStyle("UNREACHABLE", "cross", YELLOW, False),
        StateStyle("AUTH FAILED", "cross", MAGENTA, False),
        StateStyle("HOST KEY MISMATCH", "triangle", MAGENTA, False),
        StateStyle("ERROR", "dash", MAGENTA, False),
    )
}

_SERIES_COLORS = (ACCENT, ORANGE, GREEN, MAGENTA, YELLOW, RED)
# Lengths are in units of the line width.
_SERIES_DASHES: tuple[tuple[float, ...], ...] = (
    (),
    (6.0, 3.0),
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


def body_font(*, bold: bool = False) -> QFont:
    return _font(BODY_PT, bold)


def value_font() -> QFont:
    return _font(VALUE_PT, True)


def lines_height(metrics: QFontMetrics, lines: int) -> int:
    """Height of a label with this many lines.

    A laid-out line can be a pixel higher than `lineSpacing()`, depending on the font and its
    hinting, so the text is measured instead.
    """
    return metrics.size(0, "\n".join("0" * lines)).height()


def _font(points: int, bold: bool) -> QFont:
    font = QFont()
    font.setPointSize(points)
    font.setBold(bold)
    return font


# Fonts are set with setFont, not here, because a style sheet font overrides setFont.
_STYLE_SHEET = f"""
QPushButton {{
    background: {SURFACE_RAISED}; color: {TEXT};
    border: 2px solid {BORDER}; border-radius: 6px; padding: 4px 12px;
}}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton:checked {{ background: {ACCENT}; color: {BACKGROUND}; border-color: {TEXT}; }}
QPushButton:focus {{ border-color: {ACCENT}; }}
QPushButton:disabled {{ background: {SURFACE}; color: {TEXT_DIM}; border-color: {SURFACE_RAISED}; }}
QFrame#tile {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 6px; }}
"""


def apply_theme(app: QApplication) -> None:
    """Apply the dark, high-contrast theme to the application."""
    app.setStyle("Fusion")
    palette = QPalette()
    role = QPalette.ColorRole
    for color_role, color in (
        (role.Window, BACKGROUND),
        (role.WindowText, TEXT),
        (role.Base, SURFACE),
        (role.AlternateBase, SURFACE_RAISED),
        (role.Text, TEXT),
        (role.PlaceholderText, TEXT_DIM),
        (role.Button, SURFACE_RAISED),
        (role.ButtonText, TEXT),
        (role.BrightText, RED),
        (role.ToolTipBase, SURFACE_RAISED),
        (role.ToolTipText, TEXT),
        (role.Link, ACCENT),
        (role.Highlight, ACCENT),
        (role.HighlightedText, BACKGROUND),
    ):
        palette.setColor(color_role, QColor(color))
    for color_role in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, color_role, QColor(TEXT_DIM))
    app.setPalette(palette)
    app.setFont(body_font())
    app.setStyleSheet(_STYLE_SHEET)
