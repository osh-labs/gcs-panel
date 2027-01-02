"""The interlock banner of the Controls and Bench pages."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import product

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout

from gcspanel_app import theme
from gcspanel_app.widgets.badge import StateBadge
from gcspanel_app.widgets.labels import ElidedLabel, set_sheet

BANNER_PX = 80
MAX_LINES = 3
NOTICE_MAX_PX = 320
_NOTICE_PAD_PX = 12


def fit_lines(alarm: str, items: Sequence[str], lines: int = MAX_LINES) -> list[str]:
    """`items`, after `alarm` when it is given, in at most `lines` banner lines.

    When there are more items than lines, items are joined with "; ". Of the groupings, the one
    whose longest line has the fewest characters is used, so that no text is elided when it can
    be avoided; on a tie, the last item is the one joined. The alarm stays on the first line,
    and lines keep the order of their first item.
    """
    texts = ([alarm] if alarm else []) + [item for item in items if item]
    if len(texts) <= lines:
        return texts
    best: tuple[int, int, tuple[int, ...]] | None = None
    for groups in product(range(lines), repeat=len(texts)):
        # Each line is first used in order, so the first text (the alarm) is on line 0.
        if any(group > max(groups[:index], default=-1) + 1 for index, group in enumerate(groups)):
            continue
        if len(set(groups)) < lines:
            continue
        sizes = [0] * lines
        for text, group in zip(texts, groups, strict=True):
            sizes[group] += len(text) + (2 if sizes[group] else 0)
        key = (max(sizes), -len(set(groups[:-1])), groups)
        if best is None or key < best:
            best = key
    assert best is not None
    return [
        "; ".join(t for t, g in zip(texts, best[2], strict=True) if g == n) for n in range(lines)
    ]


class Banner(QFrame):
    """Left: the state badge. Middle: up to three elided lines. Right: a notice, when given.

    A non-empty alarm replaces the first line, in RED, and makes the border RED.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("banner")
        self.setFixedHeight(BANNER_PX)
        self.badge = StateBadge()
        self.line_labels = [ElidedLabel(font=theme.label_font()) for _ in range(MAX_LINES)]
        self._notice = ElidedLabel(font=theme.label_font(bold=True))
        self._notice.set_color(theme.ORANGE)
        self._notice.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._notice_frame = QFrame()
        self._notice_frame.setObjectName("banner_notice")
        notice_layout = QHBoxLayout(self._notice_frame)
        notice_layout.setContentsMargins(_NOTICE_PAD_PX // 2, 0, _NOTICE_PAD_PX // 2, 0)
        notice_layout.addWidget(self._notice)

        middle = QVBoxLayout()
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(2)
        middle.addStretch(1)
        for line in self.line_labels:
            middle.addWidget(line)
        middle.addStretch(1)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(12)
        layout.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(middle, 1)
        layout.addWidget(self._notice_frame)
        self._border = theme.BORDER
        self.show_state("", ())

    def show_state(
        self, state: str, lines: Sequence[str], *, notice: str = "", alarm: str = ""
    ) -> None:
        self.badge.set_state(state)
        shown = list(lines[:MAX_LINES])
        if alarm:
            shown = [alarm, *shown[1:]]
        for index, label in enumerate(self.line_labels):
            text = shown[index] if index < len(shown) else ""
            label.show_text(text)
            label.setVisible(bool(text))
            if index == 0:
                label.set_color(theme.RED if alarm else theme.TEXT)
            else:
                label.set_color(theme.TEXT_DIM)

        self._notice.show_text(notice)
        self._notice_frame.setVisible(bool(self._notice.full_text))
        if self._notice.full_text:
            advance = self._notice.fontMetrics().horizontalAdvance(self._notice.full_text)
            self._notice_frame.setFixedWidth(min(advance + 2 * _NOTICE_PAD_PX, NOTICE_MAX_PX))

        style = theme.state_style(state)
        if alarm:
            self._border = theme.RED
        elif style.text == "ARMED":
            self._border = theme.MAGENTA
        elif style.text == "UNKNOWN":
            self._border = theme.YELLOW
        else:
            self._border = theme.BORDER
        set_sheet(
            self,
            f"QFrame#banner {{ background: {theme.SURFACE}; border: 2px solid {self._border};"
            f" border-radius: {theme.RADIUS_PX}px; }}"
            f"QFrame#banner_notice {{ border: 2px solid {theme.ORANGE};"
            f" border-radius: {theme.RADIUS_PX}px; }}",
        )

    def border_color(self) -> str:
        return self._border

    def line_texts(self) -> tuple[str, ...]:
        """The full texts of the lines shown."""
        return tuple(label.full_text for label in self.line_labels if label.full_text)

    def notice_text(self) -> str:
        return self._notice.full_text
