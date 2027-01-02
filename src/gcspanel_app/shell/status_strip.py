"""Status line for the primary stream, the vehicle state, the link settings, and the clock."""

from __future__ import annotations

import time
from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from gcspanel.engine import EngineSnapshot
from gcspanel.mavlink.types import ArmedState, TelemetrySnapshot
from gcspanel.wfb.model import RxState
from gcspanel_app import theme
from gcspanel_app.widgets import StateBadge
from gcspanel_app.widgets.labels import set_sheet

STATUS_PX = 36
_GAP_PX = theme.SPACING_PX * 2


class StatusStrip(QWidget):
    """One line. Values of a stale link are dimmed, next to the age of the last record.

    A disconnected link shows no values (PRD 6.2). When the line does not fit, the bandwidth
    goes first and then the bitrate. A state, a warning, the SNR, and the clock always stay.
    """

    def __init__(self, *, stale_after_s: float, show_armed: bool) -> None:
        super().__init__()
        self._stale_after_s = stale_after_s
        # Text from the link must not widen the window.
        self.setMinimumWidth(1)
        self.setFixedHeight(STATUS_PX)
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
        self._mismatch = False
        self._layout = layout = QHBoxLayout(self)
        layout.setContentsMargins(theme.SPACING_PX, 0, theme.SPACING_PX, 0)
        layout.setSpacing(_GAP_PX)
        layout.addWidget(self.badge)
        if self.armed_badge is not None:
            layout.addWidget(self.armed_badge)
            self._show_armed(None)
        layout.addWidget(self.mismatch_badge)
        for widget in (
            self.channel_label,
            self.freq_label,
            self.bandwidth_label,
            self.bitrate_label,
            self.snr_label,
        ):
            layout.addWidget(widget)
        layout.addStretch(1)
        layout.addWidget(self.clock_label)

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
        self._mismatch = link.channel_mismatch and not old
        self.mismatch_badge.set_state("WARN", f"CH {channel}, RX {freq}")

        metrics = None if view is None else view.metrics
        bitrate = None if metrics is None else metrics.out_bitrate_bps
        best = None if view is None else view.best
        for label, text in (
            (self.channel_label, f"CH {channel}"),
            (self.freq_label, freq),
            (self.bandwidth_label, f"BW {_text(link.bw_mhz, 'MHz')}"),
            (
                self.bitrate_label,
                f"VIDEO {_text(None if bitrate is None else bitrate / 1e6, 'Mbit/s', 2)}",
            ),
            (self.snr_label, f"SNR {_text(None if best is None else best.entry.snr_avg, 'dB')}"),
        ):
            label.setText(text)
            set_sheet(label, f"color: {theme.TEXT_DIM if old else theme.TEXT};")
        self.clock_label.setText(time.strftime("%H:%M:%S UTC", time.gmtime(link.t_utc)))
        self._show_armed(telemetry_of(snap))
        self._fit()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        """Show what fits, in the order of importance."""
        self.mismatch_badge.setVisible(self._mismatch)
        self.channel_label.setVisible(not self._mismatch)
        self.freq_label.setVisible(not self._mismatch)
        optional = (self.bandwidth_label, self.bitrate_label)
        for label in optional:
            label.setVisible(True)
        for label in optional:
            if self._needed_px() <= self.width():
                break
            label.hide()

    def _needed_px(self) -> int:
        margins = self.contentsMargins()
        shown = [
            widget.sizeHint().width()
            for widget in (
                self.badge,
                self.armed_badge,
                self.mismatch_badge,
                self.channel_label,
                self.freq_label,
                self.bandwidth_label,
                self.bitrate_label,
                self.snr_label,
                self.clock_label,
            )
            if widget is not None and not widget.isHidden()
        ]
        inner = self._layout.contentsMargins()
        edges = margins.left() + margins.right() + inner.left() + inner.right()
        return edges + sum(shown) + _GAP_PX * len(shown)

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
