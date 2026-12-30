"""Preflight page: the read-only checks and one item that the operator confirms by hand."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QHideEvent, QShowEvent
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from gcspanel.config import Config
from gcspanel.engine import CheckView, EngineSnapshot
from gcspanel.system.checks import CHECK_IDS
from gcspanel_app import theme
from gcspanel_app.widgets import StateBadge, TouchButton

_ANTENNAS = "antennas"
_COLUMNS = 2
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


class CheckRow(QFrame):
    """One check: badge, label, and age on the first line; value and detail below."""

    def __init__(self, label: str) -> None:
        super().__init__()
        self.setObjectName("tile")
        self.badge = StateBadge()
        # UNKNOWN is the widest state used here, so the label does not move on a state change.
        self.badge.setMinimumWidth(self.badge.sizeHint().width())
        self.label = _text(label)
        self.ran = _text()
        self.ran.setStyleSheet(f"color: {theme.TEXT_DIM};")
        self.body = _text()
        self.body.setWordWrap(True)
        self._shown: tuple[str, str, str] | None = None

        header = QHBoxLayout()
        header.setSpacing(theme.SPACING_PX)
        header.addWidget(self.badge)
        header.addWidget(self.label)
        header.addStretch(1)
        header.addWidget(self.ran)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*_row_margins())
        layout.setSpacing(0)
        layout.addLayout(header)
        layout.addWidget(self.body)
        layout.addStretch(1)
        self.set_view(None)

    def set_view(self, view: CheckView | None) -> None:
        if view is None:
            shown = ("UNKNOWN", theme.NO_VALUE, "not run yet")
        else:
            result = view.result
            # The old status is left out on purpose: a stale result says nothing about now.
            state = "STALE" if view.stale else result.status.value
            body = result.value or theme.NO_VALUE
            if result.detail:
                body = f"{body} \N{MIDDLE DOT} {result.detail}"
            shown = (state, body, f"ran {int(view.age_s)} s ago")
        if shown == self._shown:
            return
        self._shown = shown
        state, body, ran = shown
        self.badge.set_state(state)
        self.body.setText(body)
        dim = view is None or view.stale
        self.body.setStyleSheet(f"color: {theme.TEXT_DIM if dim else theme.TEXT};")
        self.ran.setText(ran)


class PreflightPage(QWidget):
    """Shows check results from snapshots. It never runs a check itself."""

    manualToggled = Signal(str, bool)
    activeChanged = Signal(bool)

    def __init__(self, cfg: Config) -> None:
        super().__init__()
        self.rows = {check_id: CheckRow(_LABELS[check_id]) for check_id in CHECK_IDS}
        self.antennas_button = TouchButton()
        self.antennas_button.setCheckable(True)
        self.antennas_button.clicked.connect(self._antennas_clicked)

        antennas = QFrame()
        antennas.setObjectName("tile")
        antennas_layout = QHBoxLayout(antennas)
        antennas_layout.setContentsMargins(*_row_margins())
        antennas_layout.addWidget(_text("Antennas attached and tight"))
        antennas_layout.addStretch(1)
        antennas_layout.addWidget(self.antennas_button)

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(theme.SPACING_PX // 2)
        per_column = -(-len(self.rows) // _COLUMNS)
        for index, row in enumerate(self.rows.values()):
            grid.addWidget(row, index % per_column, index // per_column)
        for number in range(per_column):
            grid.setRowStretch(number, 1)
        for column in range(_COLUMNS):
            grid.setColumnStretch(column, 1)
        grid.addWidget(antennas, per_column, 0, 1, _COLUMNS)
        self._show_antennas(False)

    def apply(self, snap: EngineSnapshot) -> None:
        views = {view.result.check_id: view for view in snap.preflight}
        for check_id, row in self.rows.items():
            row.set_view(views.get(check_id))
        self._show_antennas(snap.manual.get(_ANTENNAS, False))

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
        self.antennas_button.setText("Confirmed" if confirmed else "Not confirmed")


def _text(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setFont(theme.body_font())
    return label


def _row_margins() -> tuple[int, int, int, int]:
    side, end = theme.SPACING_PX, theme.SPACING_PX // 2
    return side, end, side, end
