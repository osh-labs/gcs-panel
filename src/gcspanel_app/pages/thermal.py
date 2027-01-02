"""Thermal page: the newest sample, two live plots, and the run control.

The page only formats numbers. Every value, age, dropout flag, span, and statistic comes from the
ThermalSnapshot. No value is colored or flagged by its size; the one color is DROPOUT, which the
sampler decides. Dropout spans are drawn red by the plot panel.
"""

from __future__ import annotations

import math

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from gcspanel.config import Config
from gcspanel.thermal.types import RunStats, RunView, ThermalPlot, ThermalSample, ThermalSnapshot
from gcspanel_app import theme
from gcspanel_app.widgets import ElidedLabel, PlotPanel, TouchButton, ValueCell, age_text, set_dim
from gcspanel_app.widgets.buttons import no_keyboard

NOT_AVAILABLE = "thermal log not available"
START_TEXT = "START RUN"
STOP_TEXT = "STOP RUN"
DROPOUT_TEXT = "DROPOUT"

TOOLBAR_PX = 56
VALUE_ROW_PX = 96
STATS_PX = 34

# Column key, label. The order is the order on screen.
COLUMNS: tuple[tuple[str, str], ...] = (
    ("air_temp", "AIR TEMP"),
    ("radio_temp", "RADIO TEMP"),
    ("power_on", "POWER-ON"),
    ("fc_hb", "FC HEARTBEAT"),
    ("air_msg", "AIR-UNIT MSG"),
    ("vcc", "5 V RAIL"),
    ("battery", "BATTERY"),
    ("loss", "LINK LOSS"),
)

# Series name, label, style index.
_TEMP_SERIES: tuple[tuple[str, str, int], ...] = (
    ("air_temp", "air unit", 0),
    ("radio_temp", "radio", 1),
    ("fc_imu_temp", "FC IMU", 2),
    ("fc_mcu_temp", "FC MCU", 3),
)
_LINK_SERIES: tuple[tuple[str, str, int], ...] = (
    ("fc_hb_age", "FC heartbeat age", 0),
    ("air_msg_age", "air unit msg age", 1),
)
_LOSS_SERIES = ("loss_after", "loss after FEC %")

_TEMP_SOURCE_TEXT = {
    "page": "from temperature page",
    "mavlink": "from MAVLink",
    "": "no source",
}
_T0_SOURCE_TEXT = {
    "fc_boot": "from FC boot time",
    "first_packet": "from first packet",
    "": "no reference yet",
}


class ThermalPage(QWidget):
    """Shows the last ThermalSnapshot it was given."""

    startRequested = Signal()
    stopRequested = Signal()

    def __init__(self, cfg: Config) -> None:
        super().__init__()
        self._stale_s = cfg.wfb.stale_after_s
        self._floor_c = cfg.thermal.temp_axis_floor_c
        self._data_seq: int | None = None
        self._active = False

        self._unavailable = ElidedLabel()
        self._unavailable.show_text(NOT_AVAILABLE)
        self._unavailable.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._body = QWidget()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._unavailable)
        outer.addWidget(self._body)

        layout = QVBoxLayout(self._body)
        layout.setContentsMargins(*(theme.SPACING_PX,) * 4)
        layout.setSpacing(theme.SPACING_PX)
        layout.addWidget(self._build_toolbar())
        layout.addWidget(self._build_values())

        self.temp_plot = PlotPanel(
            "TEMPERATURE (red: FC dropout)", "°C", strip=False, flags=False, time_axis=False
        )
        self.temp_plot.set_y_auto(self._floor_c)
        self.link_plot = PlotPanel(
            "LINK HEALTH (red: FC dropout)", "age s", strip=False, flags=False
        )
        self.temp_plot.link_x(self.link_plot)
        self.temp_plot.set_window(cfg.thermal.window_min * 60.0)
        layout.addWidget(self.temp_plot, 1)
        layout.addWidget(self.link_plot, 1)

        self.stats_label = ElidedLabel()
        self.stats_label.setFixedHeight(STATS_PX)
        layout.addWidget(self.stats_label)
        self.apply_thermal(None)

    # Construction

    def _build_toolbar(self) -> QWidget:
        bar = QWidget()
        bar.setFixedHeight(TOOLBAR_PX)
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.SPACING_PX)
        self.run_button = TouchButton(START_TEXT)
        self.run_button.setMinimumWidth(
            self.run_button.fontMetrics().horizontalAdvance(START_TEXT) + 4 * theme.SPACING_PX
        )
        no_keyboard(self.run_button)
        self.run_button.clicked.connect(self._on_run_clicked)
        self.run_status = ElidedLabel()
        self.page_state = ElidedLabel(dim=True)
        self.page_state.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.run_button, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.run_status, 3, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.page_state, 2, Qt.AlignmentFlag.AlignVCenter)
        return bar

    def _build_values(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("thermal_values")
        frame.setStyleSheet(
            f"QFrame#thermal_values {{ background: {theme.SURFACE};"
            f" border: 1px solid {theme.BORDER}; border-radius: {theme.RADIUS_PX}px; }}"
        )
        frame.setFixedHeight(VALUE_ROW_PX)
        row = QHBoxLayout(frame)
        row.setContentsMargins(theme.SPACING_PX, 4, theme.SPACING_PX, 4)
        row.setSpacing(theme.SPACING_PX // 2)
        self.cells: dict[str, ValueCell] = {}
        self.details: dict[str, ElidedLabel] = {}
        for key, label in COLUMNS:
            column = QVBoxLayout()
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(2)
            cell = ValueCell(label, value_font=theme.value_mid_font())
            detail = ElidedLabel(dim=True, font=theme.small_font())
            column.addWidget(cell)
            column.addWidget(detail)
            row.addLayout(column, 1)
            self.cells[key] = cell
            self.details[key] = detail
        return frame

    # Input

    def apply_thermal(self, thermal: ThermalSnapshot | None) -> None:
        self._unavailable.setVisible(thermal is None)
        self._body.setVisible(thermal is not None)
        if thermal is None:
            # A later snapshot may come from a new engine that counts from the start again.
            self._data_seq = None
            return
        self._show_run(thermal.run)
        self.page_state.show_text(f"temperature page: {thermal.page_detail}")
        self._show_sample(thermal.sample, thermal.sample_age_s)
        if thermal.plot.data_seq != self._data_seq:
            self._data_seq = thermal.plot.data_seq
            self._show_plot(thermal.plot)
        self._show_stats(thermal.run)

    def _on_run_clicked(self) -> None:
        # The text changes only with the next snapshot (rule 4).
        if self._active:
            self.stopRequested.emit()
        else:
            self.startRequested.emit()

    def _show_run(self, run: RunView) -> None:
        self._active = run.active
        self.run_button.setText(STOP_TEXT if run.active else START_TEXT)
        self.run_status.show_text(run_status_text(run))

    def _show_sample(self, sample: ThermalSample | None, age_s: float | None) -> None:
        stale = sample is None or age_s is None or age_s > self._stale_s
        values = _values(sample)
        details = _details(sample)
        if stale:
            text = "no sample" if sample is None or age_s is None else age_text(age_s)
            details = {key: text for key in details}
        for key, _ in COLUMNS:
            self.cells[key].set_value(values[key], dim=stale)
            detail = self.details[key]
            detail.show_text(details[key])
            if key == "fc_hb" and details[key] == DROPOUT_TEXT:
                detail.set_color(theme.RED)
            else:
                set_dim(detail, True)

    def _show_plot(self, plot: ThermalPlot) -> None:
        for name, label, index in _TEMP_SERIES:
            x, y = plot.series[name]
            self.temp_plot.set_series(name, x, y, label=label, style_index=index)
        for name, label, index in _LINK_SERIES:
            x, y = plot.series[name]
            self.link_plot.set_series(name, x, y, label=label, style_index=index)
        name, label = _LOSS_SERIES
        x, y = plot.series[name]
        self.link_plot.set_series(
            name,
            x,
            y,
            label=label,
            style_index=2,
            right_axis=True,
            style=theme.series_style("loss_after"),
        )
        self.temp_plot.set_spans(plot.dropouts)
        self.link_plot.set_spans(plot.dropouts)

    def _show_stats(self, run: RunView) -> None:
        self.stats_label.show_text(stats_text(run.stats, active=run.active))


# Formatting


def run_status_text(run: RunView) -> str:
    if run.error:
        return run.error
    if run.active:
        elapsed = clock_text(run.elapsed_s)
        name = f" {run.label}" if run.label else ""
        return f"recording{name} {elapsed}, {run.rows} rows"
    return "not recording"


def stats_text(stats: RunStats | None, *, active: bool) -> str:
    if stats is None:
        return "no run statistics yet"
    head = "this run" if active else "last run"
    peak = f"peak {temp_text(stats.peak_temp_c)}"
    if stats.peak_at_s is not None:
        peak += f" at {clock_text(stats.peak_at_s)}"
    if stats.first_dropout_at_s is None:
        first = "no dropout"
    else:
        first = (
            f"first dropout at {clock_text(stats.first_dropout_at_s)},"
            f" {temp_text(stats.temp_at_first_dropout_c)}"
        )
    count = f"dropouts {stats.dropout_count}, {seconds_text(stats.dropout_total_s)} in all"
    vcc = f"lowest 5 V {volts_text(stats.min_vcc_v)}"
    return f"{head}: {peak} | {first} | {count} | {vcc}"


def temp_text(value: float | None) -> str:
    return theme.NO_VALUE if value is None else f"{value:.1f} °C"


def volts_text(value: float | None) -> str:
    return theme.NO_VALUE if value is None else f"{value:.2f} V"


def percent_text(value: float | None) -> str:
    return theme.NO_VALUE if value is None else f"{value:.1f} %"


def seconds_text(value: float | None) -> str:
    """At most 8 characters: "999.9 s", then whole seconds."""
    if value is None or not math.isfinite(value):
        return theme.NO_VALUE
    if abs(value) < 1000:
        return f"{value:.1f} s"
    return f"{value:.0f} s"


def clock_text(value: float | None) -> str:
    """H:MM:SS. Negative before the power-on time."""
    if value is None or not math.isfinite(value):
        return theme.NO_VALUE
    sign = "-" if value < 0 else ""
    whole = int(abs(value))
    hours, rest = divmod(whole, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{sign}{hours}:{minutes:02d}:{seconds:02d}"


def _values(sample: ThermalSample | None) -> dict[str, str | None]:
    """Texts of the value cells. An em dash, never a number, for a value that is None."""
    if sample is None:
        return {key: None for key, _ in COLUMNS}
    return {
        "air_temp": temp_text(sample.air_temp_c),
        "radio_temp": temp_text(sample.radio_temp_c),
        "power_on": clock_text(sample.since_up_s),
        "fc_hb": seconds_text(sample.fc_hb_age_s),
        "air_msg": seconds_text(sample.air_msg_age_s),
        "vcc": volts_text(sample.fc_vcc_v),
        "battery": volts_text(sample.batt_v),
        "loss": percent_text(sample.loss_after_pct),
    }


def _details(sample: ThermalSample | None) -> dict[str, str]:
    if sample is None:
        return {key: "no sample" for key, _ in COLUMNS}
    if sample.dropout is None:
        heartbeat = "no heartbeat yet"
    elif sample.dropout:
        heartbeat = DROPOUT_TEXT
    else:
        heartbeat = f"{sample.fc_hb_count} in last sample"
    servo = "" if sample.fc_vservo_v is None else f"servo {volts_text(sample.fc_vservo_v)}"
    battery = "no value" if sample.batt_v is None else "flight controller"
    loss = "no value" if sample.loss_after_pct is None else (sample.link_state or "no link")
    return {
        "air_temp": _TEMP_SOURCE_TEXT.get(sample.air_temp_src, sample.air_temp_src),
        "radio_temp": "from temperature page" if sample.radio_temp_c is not None else "no value",
        "power_on": _T0_SOURCE_TEXT.get(sample.t0_source, sample.t0_source),
        "fc_hb": heartbeat,
        "air_msg": f"{sample.air_msg_count} in last sample",
        "vcc": servo,
        "battery": battery,
        "loss": loss,
    }
