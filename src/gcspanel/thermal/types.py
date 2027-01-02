"""Data types shared by the thermal sampler, run log, service, engine, and GUI.

This module imports nothing from the monitor, the engine, or pymavlink, so that every part of
the thermal package can use it without a cycle.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

# Where the power-on reference came from; "" when there is none.
T0_SOURCES: tuple[str, ...] = ("", "fc_boot", "first_packet")
# Where the air unit temperature came from; "" when there is none.
TEMP_SOURCES: tuple[str, ...] = ("", "page", "mavlink")
EVENTS: tuple[str, ...] = (
    "t0_fc_boot",
    "t0_first_packet",
    "fc_reboot",
    "dropout_start",
    "dropout_end",
    "run_start",
    "run_stop",
    "run_max_length",
)
# Plot series. Temperatures in degrees C, ages in s, loss_after in percent, fc_vcc in V.
SERIES: tuple[str, ...] = (
    "air_temp",
    "radio_temp",
    "fc_imu_temp",
    "fc_mcu_temp",
    "fc_hb_age",
    "air_msg_age",
    "loss_after",
    "fc_vcc",
)


@dataclass(frozen=True)
class PageReading:
    """One answer of the temperature page. `t_mono` is when the answer was complete."""

    t_mono: float
    soc_temp_c: float | None
    radio_temp_c: float | None


@dataclass(frozen=True)
class LinkInput:
    """The primary WFB-ng stream as the sampler needs it."""

    state: str
    age_s: float | None
    rx_packets: int | None
    loss_before_pct: float | None
    loss_after_pct: float | None
    fec_rec: int | None
    rssi_dbm: float | None
    snr_db: float | None


@dataclass(frozen=True)
class ThermalSample:
    """One row. The field order is the CSV column order after t_utc and iso_utc.

    `run_s` is None outside a run. `armed` is "ARMED", "DISARMED", "UNKNOWN", or "" when
    telemetry is off. `dropout` is None until the first flight-controller heartbeat.
    """

    t_utc: float
    run_s: float | None
    since_up_s: float | None
    t0_source: str
    air_temp_c: float | None
    air_temp_src: str
    air_temp_page_c: float | None
    air_temp_mav_c: float | None
    radio_temp_c: float | None
    page_age_s: float | None
    fc_hb_age_s: float | None
    fc_hb_count: int
    air_msg_age_s: float | None
    air_msg_count: int
    fc_gap_messages: int | None
    link_state: str
    link_age_s: float | None
    rx_packets: int | None
    loss_before_pct: float | None
    loss_after_pct: float | None
    fec_rec: int | None
    rssi_dbm: float | None
    snr_db: float | None
    fc_vcc_v: float | None
    fc_vservo_v: float | None
    batt_v: float | None
    fc_imu_temp_c: float | None
    fc_mcu_temp_c: float | None
    fc_mcu_v: float | None
    fc_boot_s: float | None
    armed: str
    dropout: bool | None
    events: tuple[str, ...]


@dataclass(frozen=True)
class RunStats:
    samples: int
    duration_s: float | None
    peak_temp_c: float | None
    peak_at_s: float | None
    first_dropout_at_s: float | None
    temp_at_first_dropout_c: float | None
    dropout_count: int
    dropout_total_s: float
    min_vcc_v: float | None
    fc_reboots: int


@dataclass(frozen=True)
class RunFile:
    path: Path
    name: str
    label: str
    started_utc: float | None
    size_bytes: int


@dataclass(frozen=True)
class Run:
    file: RunFile
    meta: Mapping[str, str]
    samples: tuple[ThermalSample, ...]
    t0_utc: float | None
    t0_source: str
    skipped_lines: int


@dataclass(frozen=True)
class RunView:
    """`file` is the file name only, without a directory."""

    active: bool
    label: str
    file: str | None
    elapsed_s: float | None
    rows: int
    stats: RunStats | None
    error: str


@dataclass(frozen=True)
class ThermalPlot:
    """`series` holds every name of SERIES, always. `dropouts` are (start, end) as x relative
    to now; an open dropout ends at 0.
    """

    window_s: float
    data_seq: int
    series: Mapping[str, tuple[tuple[float, ...], tuple[float | None, ...]]]
    dropouts: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class ThermalSnapshot:
    """`page_detail` never holds an address."""

    sample: ThermalSample | None
    sample_age_s: float | None
    plot: ThermalPlot
    run: RunView
    page_ok: bool
    page_detail: str
