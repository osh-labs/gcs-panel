"""Preflight page: the read-only checks and one item that the operator confirms by hand."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QHideEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from gcspanel.config import Config
from gcspanel.engine import CheckView, EngineSnapshot
from gcspanel.system.checks import CHECK_IDS
from gcspanel_app import theme
from gcspanel_app.widgets import StateBadge, TouchButton
from gcspanel_app.widgets.labels import age_text, set_dim, set_sheet, text_label
from gcspanel_app.widgets.panel import Panel

_ANTENNAS = "antennas"
BAR_PX = 64
ROW_PAD_PX = 6
# The order of the summary counts. It is a count of results, never a verdict.
SUMMARY_STATES: tuple[str, ...] = ("FAIL", "WARN", "STALE", "UNKNOWN", "PASS")
# Panels and their checks, in display order. A check id in CHECK_IDS and in no group is
# placed in the last panel, and a test fails so that somebody places it.
GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("RADIO", ("adapter", "network_manager", "mode_channel", "power_index")),
    ("WFB-NG", ("worker_service", "services_enabled", "stats_api", "wfb_version")),
    ("GROUND STATION", ("kernel", "battery", "disk", "sleep")),
)
# A result more than this much older than the newest one shows its own age.
_OLDER_S = 1.0
_TINTS = {"FAIL": theme.FAIL_TINT, "WARN": theme.WARN_TINT}
# Needed before the first result. The tests compare these with the labels of real results.
_LABELS = {
    "kernel": "Kernel",
    "worker_service": "WFB-ng service",
    "services_enabled": "Services enabled at boot",
    "adapter": "Radio adapter",
    "network_manager": "NetworkManager",
    "mode_channel": "Mode and channel",
    "power_index": "Transmit power index",
    "stats_api": "Statistics feed",
    "wfb_version": "WFB-ng version",
    "battery": "Battery",
    "disk": "Disk space",
    "sleep": "Automatic suspend",
}


def grouped_ids(check_ids: Sequence[str]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """The groups with the ids in `check_ids`. Ids in no group go to the last group."""
    placed = {check_id for _, ids in GROUPS for check_id in ids}
    rest = tuple(check_id for check_id in check_ids if check_id not in placed)
    result = []
    for index, (title, ids) in enumerate(GROUPS):
        kept = tuple(check_id for check_id in ids if check_id in check_ids)
        if index == len(GROUPS) - 1:
            kept += rest
        result.append((title, kept))
    return tuple(result)


class WrapLabel(QLabel):
    """Outside text, wrapped to at most `max_lines`. Text that does not fit ends with an ellipsis.

    `full_text` keeps the whole text. The label never widens its parent.
    """

    def __init__(self, font: QFont, max_lines: int, *, dim: bool = False) -> None:
        super().__init__()
        self.full_text = ""
        self.setFont(font)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._max_lines = 0
        self.set_max_lines(max_lines)
        set_dim(self, dim)

    def set_max_lines(self, max_lines: int) -> None:
        if max_lines == self._max_lines:
            return
        self._max_lines = max_lines
        self.setFixedHeight(theme.lines_height(self.fontMetrics(), max_lines))
        self._fit()

    def show_text(self, text: str) -> None:
        self.full_text = " ".join(text.split())
        self.setAccessibleName(self.full_text)
        self._fit()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fits(self, text: str) -> bool:
        flags = int(Qt.TextFlag.TextWordWrap)
        box = QRect(0, 0, max(self.width(), 1), 100000)
        return self.fontMetrics().boundingRect(box, flags, text).height() <= self.height()

    def _fit(self) -> None:
        text = self.full_text
        if not text or self._fits(text):
            self.setText(text)
            return
        # The longest prefix that fits with an ellipsis.
        low, high = 0, len(text)
        while low < high:
            middle = (low + high + 1) // 2
            if self._fits(text[:middle].rstrip() + "\N{HORIZONTAL ELLIPSIS}"):
                low = middle
            else:
                high = middle - 1
        self.setText(text[:low].rstrip() + "\N{HORIZONTAL ELLIPSIS}")


class CheckRow(QFrame):
    """One check: name and badge; the value; the detail, or its first line and the age."""

    def __init__(self, label: str) -> None:
        super().__init__()
        self.setObjectName("check_row")
        self.badge = StateBadge()
        # UNKNOWN is the widest state used here, so the name does not move on a state change.
        self.badge.set_state("UNKNOWN")
        self.badge.setFixedWidth(self.badge.sizeHint().width())
        self.label = text_label(label, bold=True)
        self.value = WrapLabel(theme.body_font(), 2)
        self.detail = WrapLabel(theme.small_font(), 2, dim=True)
        self.ran = text_label(dim=True, font=theme.small_font())
        self.state = ""
        # What the row shows, without the age text, which changes on every snapshot.
        self._shown: tuple[str, str, str, bool] | None = None
        self._ran: str | None = None

        header = QHBoxLayout()
        header.setSpacing(theme.SPACING_PX)
        header.addWidget(self.label, 1)
        header.addWidget(self.badge)
        metrics = self.detail.fontMetrics()
        lower = QWidget()
        lower.setFixedHeight(
            max(theme.lines_height(metrics, 2), 2 * theme.lines_height(metrics, 1))
        )
        lower_layout = QVBoxLayout(lower)
        lower_layout.setContentsMargins(0, 0, 0, 0)
        lower_layout.setSpacing(0)
        lower_layout.addWidget(self.detail)
        lower_layout.addWidget(self.ran)
        lower_layout.addStretch(1)
        layout = QVBoxLayout(self)
        side = theme.SPACING_PX + theme.SPACING_PX // 2
        layout.setContentsMargins(side, ROW_PAD_PX, side, ROW_PAD_PX + 1)
        layout.setSpacing(0)
        layout.addLayout(header)
        layout.addWidget(self.value)
        layout.addWidget(lower)
        layout.addStretch(1)
        self.set_view(None)

    def set_view(self, view: CheckView | None, *, show_age: bool = False) -> None:
        if view is None:
            shown = ("UNKNOWN", theme.NO_VALUE, "", True)
            ran = "not run yet"
        else:
            result = view.result
            # The old status is left out on purpose: a stale result says nothing about now.
            state = "STALE" if view.stale else result.status.value
            value = result.value or theme.NO_VALUE
            shown = (state, value, result.detail, show_age)
            ran = f"ran {age_text(view.age_s)}"
        if shown == self._shown:
            # Only the age may have moved: change that one text and restyle nothing.
            if ran != self._ran:
                self._ran = ran
                self.ran.setText(ran)
            return
        self._shown = shown
        self._ran = ran
        state, value, detail, age_shown = shown
        self.state = state
        self.badge.set_state(state)
        self.value.show_text(value)
        set_dim(self.value, view is None or view.stale or value == theme.NO_VALUE)
        self.detail.set_max_lines(1 if age_shown else 2)
        self.detail.show_text(detail)
        self.ran.setText(ran)
        self.ran.setVisible(age_shown)
        tint = _TINTS.get(state)
        set_sheet(self, f"QFrame#check_row {{ background: {tint}; }}" if tint else "")

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setPen(QPen(QColor(theme.DIVIDER), 1))
        y = self.height() - 1
        painter.drawLine(0, y, self.width(), y)
        painter.end()


class _Bar(QFrame):
    """A bordered bar of 64 px, with an optional number and title at the left."""

    def __init__(self, number: int | None = None, title: str = "") -> None:
        super().__init__()
        self.setObjectName("bar")
        self.setFixedHeight(BAR_PX)
        self.setStyleSheet(
            f"QFrame#bar {{ background: {theme.SURFACE}; border: 1px solid {theme.BORDER};"
            f" border-radius: {theme.RADIUS_PX}px; }}"
        )
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(12, 0, 12, 0)
        self.row.setSpacing(theme.SPACING_PX)
        if number is not None:
            badge = text_label(f"{number:02d}", font=theme.small_font(bold=True))
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setStyleSheet(
                f"background: {theme.BADGE}; color: {theme.BACKGROUND};"
                f" border-radius: {theme.RADIUS_PX}px; padding: 2px 6px;"
            )
            self.row.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
        if title:
            self.row.addWidget(text_label(title, font=theme.title_font()))


class Summary(_Bar):
    """Counts of the results shown, by state, and the age of the oldest result."""

    def __init__(self) -> None:
        super().__init__()
        self.counts: dict[str, QLabel] = {}
        self.badges: dict[str, StateBadge] = {}
        for state in SUMMARY_STATES:
            count = text_label("0", font=theme.value_mid_font())
            badge = StateBadge()
            badge.set_state(state)
            self.counts[state] = count
            self.badges[state] = badge
            self.row.addWidget(count, 0, Qt.AlignmentFlag.AlignVCenter)
            self.row.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
            self.row.addSpacing(2 * theme.SPACING_PX)
        self.row.addStretch(1)
        self.oldest = text_label(dim=True)
        self.row.addWidget(self.oldest, 0, Qt.AlignmentFlag.AlignVCenter)

    def show_counts(self, counts: Mapping[str, int], oldest_s: float | None) -> None:
        for state, label in self.counts.items():
            number = counts.get(state, 0)
            label.setText(str(number))
            set_dim(label, number == 0)
        if oldest_s is None:
            self.oldest.setText("no result yet")
        else:
            self.oldest.setText(f"oldest result {age_text(oldest_s)}")

    def count_values(self) -> dict[str, int]:
        return {state: int(label.text()) for state, label in self.counts.items()}


class PreflightPage(QWidget):
    """Shows check results from snapshots. It never runs a check itself."""

    manualToggled = Signal(str, bool)
    activeChanged = Signal(bool)

    def __init__(self, cfg: Config) -> None:
        super().__init__()
        self.rows = {check_id: CheckRow(_LABELS[check_id]) for check_id in CHECK_IDS}
        self.summary = Summary()
        self.panels: list[Panel] = []
        self.antennas_button = TouchButton()
        self.antennas_button.setCheckable(True)
        self.antennas_button.clicked.connect(self._antennas_clicked)

        columns = QHBoxLayout()
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(theme.SPACING_PX)
        for number, (title, ids) in enumerate(grouped_ids(CHECK_IDS), start=1):
            panel = Panel(number, title)
            panel.body.setContentsMargins(0, 0, 0, 0)
            panel.body.setSpacing(0)
            for check_id in ids:
                panel.body.addWidget(self.rows[check_id], 1)
            self.panels.append(panel)
            columns.addWidget(panel, 1)

        antennas = _Bar(len(self.panels) + 1, "ANTENNAS")
        antennas.row.addWidget(text_label("attached and tight, checked by hand", dim=True))
        antennas.row.addStretch(1)
        antennas.row.addWidget(self.antennas_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.antennas_bar = antennas

        layout = QVBoxLayout(self)
        layout.setContentsMargins(*(theme.SPACING_PX,) * 4)
        layout.setSpacing(theme.SPACING_PX)
        layout.addWidget(self.summary)
        layout.addLayout(columns, 1)
        layout.addWidget(antennas)
        self.apply_views({})
        self._show_antennas(False)

    def apply(self, snap: EngineSnapshot) -> None:
        self.apply_views({view.result.check_id: view for view in snap.preflight})
        self._show_antennas(snap.manual.get(_ANTENNAS, False))

    def apply_views(self, views: Mapping[str, CheckView]) -> None:
        shown = {check_id: views[check_id] for check_id in self.rows if check_id in views}
        newest = min((view.age_s for view in shown.values()), default=0.0)
        counts = dict.fromkeys(SUMMARY_STATES, 0)
        for check_id, row in self.rows.items():
            view = shown.get(check_id)
            show_age = view is None or view.stale or view.age_s - newest > _OLDER_S
            row.set_view(view, show_age=show_age)
            counts[row.state] = counts.get(row.state, 0) + 1
        oldest = max((view.age_s for view in shown.values()), default=None)
        self.summary.show_counts(counts, oldest)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.activeChanged.emit(True)

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        self.activeChanged.emit(False)

    def _antennas_clicked(self, checked: bool) -> None:
        # Undo Qt's own toggle: the button shows the state in the snapshot, not the request.
        self.antennas_button.setChecked(not checked)
        self.manualToggled.emit(_ANTENNAS, checked)

    def _show_antennas(self, confirmed: bool) -> None:
        self.antennas_button.setChecked(confirmed)
        self.antennas_button.setText("CONFIRMED" if confirmed else "TAP TO CONFIRM")
