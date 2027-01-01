"""Status strip for the primary stream, and one compact badge per stream."""

from __future__ import annotations

import time
from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from gcspanel.engine import EngineSnapshot
from gcspanel.mavlink.types import ArmedState, TelemetrySnapshot
from gcspanel.monitor import StreamView
from gcspanel.wfb.model import RxState
from gcspanel_app import theme
from gcspanel_app.widgets import Pager, StateBadge

_ROWS = 2
_COLUMNS = 4
_COLUMNS_WITH_PAGER = 3
_WIDEST_ID = "mavlink rx 0"  # a wider stream id is cut, so that four badges fit in a row


class StatusStrip(QWidget):
    """Values of a stale link are dimmed, next to the age of the last record.

    A disconnected link shows no values (PRD 6.2).
    """

    def __init__(self, *, stale_after_s: float, show_armed: bool) -> None:
        super().__init__()
        self._stale_after_s = stale_after_s
        # Text from the link must not widen the window.
        self.setMinimumWidth(1)
        self.badge = StateBadge()
        self.armed_badge = StateBadge() if show_armed else None
        self.mismatch_badge = StateBadge()
        self.mismatch_badge.hide()
        self.channel_label = _label()
        self.freq_label = _label()
        self.bandwidth_label = _label()
        self.bitrate_label = _label()
        self.snr_label = _label()
        self.clock_label = _label()
        # Two rows, because the states and the values do not fit side by side at the minimum width.
        states, values = QHBoxLayout(), QHBoxLayout()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACING_PX // 4)
        for row in (states, values):
            row.setSpacing(theme.SPACING_PX * 3)
            layout.addLayout(row)
        states.addWidget(self.badge)
        if self.armed_badge is not None:
            states.addWidget(self.armed_badge)
            self._show_armed(None)
        states.addWidget(self.mismatch_badge)
        states.addStretch(1)
        states.addWidget(self.clock_label)
        for widget in (
            self.channel_label,
            self.freq_label,
            self.bandwidth_label,
            self.bitrate_label,
            self.snr_label,
        ):
            values.addWidget(widget)
        values.addStretch(1)

    def apply(self, snap: EngineSnapshot) -> None:
        link = snap.link
        view = link.primary
        gone = view is not None and view.state == RxState.DISCONNECTED
        old = view is None or gone or view.state == RxState.STALE
        age = ""
        if view is not None and old and (view.rx or view.tx) and view.age_s is not None:
            age = f"{view.age_s:.0f} s old"
        self.badge.set_state("" if view is None else view.state, "" if gone else age)

        if gone:
            link = replace(link, channel=None, freq_mhz=None, bw_mhz=None)
            view = None
        channel, freq = _text(link.channel), _text(link.freq_mhz, "MHz")
        # A warning says something about now, so old values do not raise one.
        mismatch = link.channel_mismatch and not old
        self.mismatch_badge.set_state("WARN", f"channel {channel}, but receiving on {freq}")
        self.mismatch_badge.setVisible(mismatch)
        self.channel_label.setVisible(not mismatch)
        self.freq_label.setVisible(not mismatch)

        metrics = None if view is None else view.metrics
        bitrate = None if metrics is None else metrics.out_bitrate_bps
        best = None if view is None else view.best
        for label, text in (
            (self.channel_label, f"Channel {channel}"),
            (self.freq_label, freq),
            (self.bandwidth_label, f"BW {_text(link.bw_mhz, 'MHz')}"),
            (self.bitrate_label, _text(None if bitrate is None else bitrate / 1e6, "Mbit/s", 2)),
            (self.snr_label, f"SNR {_text(None if best is None else best.entry.snr_avg, 'dB')}"),
        ):
            label.setText(text)
            label.setStyleSheet(f"color: {theme.TEXT_DIM if old else theme.TEXT};")
        self.clock_label.setText(time.strftime("%H:%M:%S UTC", time.gmtime(link.t_utc)))
        self._show_armed(telemetry_of(snap))

    def _show_armed(self, telemetry: TelemetrySnapshot | None) -> None:
        if self.armed_badge is None:
            return
        if telemetry is None:
            self.armed_badge.set_state(ArmedState.UNKNOWN, "no telemetry")
            return
        armed = telemetry.armed
        age_s = armed.heartbeat_age_s
        detail = ""
        if armed.state is ArmedState.UNKNOWN:
            detail = "no heartbeat"
        elif age_s is None or age_s > self._stale_after_s:
            # The heartbeat timeout may be longer than the age at which a value is stale (rule 5).
            detail = "STALE" if age_s is None else f"STALE {age_s:.0f} s"
        self.armed_badge.set_state(armed.state, detail)


class StreamRow(QWidget):
    """Up to eight streams. A pager appears when there are more."""

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumWidth(1)
        self._streams: tuple[StreamView, ...] = ()
        self._shown_columns = 0
        self.badges = [StateBadge() for _ in range(_ROWS * _COLUMNS)]
        self._grid = QGridLayout()
        self._grid.setSpacing(theme.SPACING_PX // 2)
        for row in range(_ROWS):  # room for both rows, so that the page below does not move
            self._grid.setRowMinimumHeight(row, self.badges[0].sizeHint().height())
        self.pager = Pager()
        self.pager.hide()
        self.pager.pageChanged.connect(self._draw)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SPACING_PX)
        layout.addLayout(self._grid, 1)
        layout.addWidget(self.pager)
        self._draw()

    def apply(self, snap: EngineSnapshot) -> None:
        self._streams = snap.link.streams
        self._draw()

    def _draw(self) -> None:
        paged = len(self._streams) > len(self.badges)
        columns = _COLUMNS_WITH_PAGER if paged else _COLUMNS
        size = _ROWS * columns
        self.pager.setVisible(paged)
        # May emit pageChanged, which draws once more with the page that exists.
        self.pager.set_page_count(-(-len(self._streams) // size))
        if columns != self._shown_columns:
            self._shown_columns = columns
            for index, badge in enumerate(self.badges):
                self._grid.removeWidget(badge)
                if index < size:
                    self._grid.addWidget(badge, index // columns, index % columns)
            for column in range(_COLUMNS):
                self._grid.setColumnStretch(column, 1 if column < columns else 0)
        first = self.pager.page() * size
        views = self._streams[first : first + size]
        for index, badge in enumerate(self.badges):
            badge.setVisible(index < len(views))
            if index < len(views):
                metrics = QFontMetrics(theme.body_font())
                stream_id = metrics.elidedText(
                    views[index].stream_id,
                    Qt.TextElideMode.ElideRight,
                    metrics.horizontalAdvance(_WIDEST_ID),
                )
                badge.set_state(views[index].state, stream_id)


def telemetry_of(snap: EngineSnapshot) -> TelemetrySnapshot | None:
    telemetry = snap.telemetry
    return telemetry if isinstance(telemetry, TelemetrySnapshot) else None


def shorten(text: str, length: int) -> str:
    return text if len(text) <= length else f"{text[: length - 1]}\N{HORIZONTAL ELLIPSIS}"


def _label() -> QLabel:
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setFont(theme.body_font())
    return label


def _text(value: float | None, unit: str = "", decimals: int = 0) -> str:
    """A missing value has no unit, and a small value above 0 is not rounded to 0."""
    if value is None:
        return theme.NO_VALUE
    text = f"{value:.{decimals}f}"
    if value > 0 and float(text) == 0:
        text = f"<{10**-decimals:.{decimals}f}"
    return f"{text} {unit}".strip()
