"""Per-run statistics, against values worked out by hand."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from gcspanel.config import ThermalConfig
from gcspanel.thermal.runlog import load_run
from gcspanel.thermal.stats import run_stats
from gcspanel.thermal.types import RunStats, ThermalSample

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "thermal_run_small.csv"
BASE = 1767225600.0

THERMAL = ThermalConfig(
    enabled=True,
    air_sysid=1,
    air_compid=250,
    page_url="",
    page_interval_s=2.0,
    page_timeout_s=1.5,
    sample_interval_s=1.0,
    value_max_age_s=3.0,
    dropout_after_s=2.5,
    window_min=10,
    temp_axis_floor_c=60.0,
    max_run_minutes=60,
)

BLANK = ThermalSample(
    t_utc=BASE,
    run_s=None,
    since_up_s=None,
    t0_source="",
    air_temp_c=None,
    air_temp_src="",
    air_temp_page_c=None,
    air_temp_mav_c=None,
    radio_temp_c=None,
    page_age_s=None,
    fc_hb_age_s=None,
    fc_hb_count=0,
    air_msg_age_s=None,
    air_msg_count=0,
    fc_gap_messages=None,
    link_state="",
    link_age_s=None,
    rx_packets=None,
    loss_before_pct=None,
    loss_after_pct=None,
    fec_rec=None,
    rssi_dbm=None,
    snr_db=None,
    fc_vcc_v=None,
    fc_vservo_v=None,
    batt_v=None,
    fc_imu_temp_c=None,
    fc_mcu_temp_c=None,
    fc_mcu_v=None,
    fc_boot_s=None,
    armed="",
    dropout=None,
    events=(),
)


def s(i: float, **changes: object) -> ThermalSample:
    """A sample `i` seconds after BASE."""
    return replace(BLANK, t_utc=BASE + i, **changes)  # type: ignore[arg-type]


def test_empty_run() -> None:
    assert run_stats([], THERMAL) == RunStats(
        samples=0,
        duration_s=None,
        peak_temp_c=None,
        peak_at_s=None,
        first_dropout_at_s=None,
        temp_at_first_dropout_c=None,
        dropout_count=0,
        dropout_total_s=0.0,
        min_vcc_v=None,
        fc_reboots=0,
    )


def test_no_temperature_at_all() -> None:
    samples = [s(i, dropout=i == 2) for i in range(5)]
    stats = run_stats(samples, THERMAL)
    assert stats.samples == 5
    assert stats.duration_s == 4.0
    assert stats.peak_temp_c is None
    assert stats.peak_at_s is None
    assert stats.first_dropout_at_s == 2.0
    assert stats.temp_at_first_dropout_c is None
    assert stats.min_vcc_v is None


def test_peak_uses_since_up_as_x() -> None:
    temps = [40.0, 45.5, 52.25, 52.25, 50.0]
    samples = [s(i, since_up_s=10.0 + i, air_temp_c=t) for i, t in enumerate(temps)]
    stats = run_stats(samples, THERMAL)
    assert stats.peak_temp_c == 52.25
    assert stats.peak_at_s == 12.0  # the first of two equal peaks


def test_peak_without_since_up_uses_seconds_since_first_sample() -> None:
    samples = [s(5 + i, air_temp_c=t) for i, t in enumerate([40.0, 61.5, None, 55.0])]
    stats = run_stats(samples, THERMAL)
    assert stats.peak_temp_c == 61.5
    assert stats.peak_at_s == 1.0


def test_first_dropout_and_its_temperature() -> None:
    samples = [
        s(0, air_temp_c=50.0, dropout=False),
        s(1, air_temp_c=51.0, dropout=False),
        s(2, dropout=False),
        s(3, dropout=True),
        s(4, dropout=True),
        s(5, dropout=False),
    ]
    stats = run_stats(samples, THERMAL)
    assert stats.first_dropout_at_s == 3.0
    assert stats.temp_at_first_dropout_c == 51.0  # 2 s before, within 2 * 3.0 s
    assert stats.dropout_count == 1
    assert stats.dropout_total_s == 2.0


def test_temperature_at_the_dropout_sample_itself() -> None:
    samples = [s(0, air_temp_c=50.0, dropout=False), s(1, air_temp_c=53.0, dropout=True)]
    assert run_stats(samples, THERMAL).temp_at_first_dropout_c == 53.0


def test_temperature_too_old_for_first_dropout() -> None:
    samples = [s(0, air_temp_c=50.0, dropout=False)]
    samples += [s(i, dropout=False) for i in range(1, 7)]
    samples += [s(7, dropout=True), s(8, dropout=False)]
    stats = run_stats(samples, THERMAL)
    assert stats.first_dropout_at_s == 7.0
    assert stats.temp_at_first_dropout_c is None  # 7 s earlier, more than 6 s
    exact = [s(0, air_temp_c=50.0, dropout=False), s(6, dropout=True)]
    assert run_stats(exact, THERMAL).temp_at_first_dropout_c == 50.0


def test_two_dropouts_total_length() -> None:
    flags = [False, True, True, False, False, True, False, False]
    samples = [s(i * 1.5, dropout=f) for i, f in enumerate(flags)]
    stats = run_stats(samples, THERMAL)
    assert stats.dropout_count == 2
    assert stats.first_dropout_at_s == 1.5
    # 1.5 s to 4.5 s, and 7.5 s to 9.0 s
    assert stats.dropout_total_s == pytest.approx(4.5)


def test_open_dropout_ends_at_last_sample() -> None:
    flags = [None, False, True, False, True, True, True]
    samples = [s(i, dropout=f) for i, f in enumerate(flags)]
    stats = run_stats(samples, THERMAL)
    assert stats.dropout_count == 2
    assert stats.dropout_total_s == pytest.approx(1.0 + 2.0)


def test_min_vcc_and_restarts() -> None:
    samples = [
        s(0, fc_vcc_v=5.125),
        s(1, fc_vcc_v=None, events=("fc_reboot",)),
        s(2, fc_vcc_v=4.875),
        s(3, fc_vcc_v=5.0, events=("dropout_end", "fc_reboot")),
    ]
    stats = run_stats(samples, THERMAL)
    assert stats.min_vcc_v == 4.875
    assert stats.fc_reboots == 2


def test_fixture_stats() -> None:
    run = load_run(FIXTURE)
    stats = run_stats(run.samples, THERMAL)
    assert stats == RunStats(
        samples=30,
        duration_s=29.0,
        peak_temp_c=61.25,
        peak_at_s=21.5,
        first_dropout_at_s=14.5,
        temp_at_first_dropout_c=48.75,
        dropout_count=2,
        dropout_total_s=5.0,
        min_vcc_v=4.875,
        fc_reboots=1,
    )
