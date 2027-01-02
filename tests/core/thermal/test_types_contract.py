"""Contract of `gcspanel.thermal.types`: field names, order, constants, and imports."""

from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError, fields
from pathlib import Path

import pytest

from gcspanel.thermal import types
from gcspanel.thermal.types import (
    EVENTS,
    SERIES,
    T0_SOURCES,
    TEMP_SOURCES,
    LinkInput,
    PageReading,
    Run,
    RunFile,
    RunStats,
    RunView,
    ThermalPlot,
    ThermalSample,
    ThermalSnapshot,
)

SAMPLE_FIELDS = (
    "t_utc",
    "run_s",
    "since_up_s",
    "t0_source",
    "air_temp_c",
    "air_temp_src",
    "air_temp_page_c",
    "air_temp_mav_c",
    "radio_temp_c",
    "page_age_s",
    "fc_hb_age_s",
    "fc_hb_count",
    "air_msg_age_s",
    "air_msg_count",
    "fc_gap_messages",
    "link_state",
    "link_age_s",
    "rx_packets",
    "loss_before_pct",
    "loss_after_pct",
    "fec_rec",
    "rssi_dbm",
    "snr_db",
    "fc_vcc_v",
    "fc_vservo_v",
    "batt_v",
    "fc_imu_temp_c",
    "fc_mcu_temp_c",
    "fc_mcu_v",
    "fc_boot_s",
    "armed",
    "dropout",
    "events",
)


def make_sample() -> ThermalSample:
    return ThermalSample(
        t_utc=1.0,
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


def make_stats() -> RunStats:
    return RunStats(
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


def make_plot() -> ThermalPlot:
    return ThermalPlot(
        window_s=600.0,
        data_seq=0,
        series={name: ((), ()) for name in SERIES},
        dropouts=(),
    )


def make_view() -> RunView:
    return RunView(
        active=False, label="", file=None, elapsed_s=None, rows=0, stats=None, error=""
    )


def names(cls: type) -> tuple[str, ...]:
    return tuple(field.name for field in fields(cls))


def test_constants() -> None:
    assert T0_SOURCES == ("", "fc_boot", "first_packet")
    assert TEMP_SOURCES == ("", "page", "mavlink")
    assert EVENTS == (
        "t0_fc_boot",
        "t0_first_packet",
        "fc_reboot",
        "dropout_start",
        "dropout_end",
        "run_start",
        "run_stop",
        "run_max_length",
    )
    assert SERIES == (
        "air_temp",
        "radio_temp",
        "fc_imu_temp",
        "fc_mcu_temp",
        "fc_hb_age",
        "air_msg_age",
        "loss_after",
        "fc_vcc",
    )


def test_sample_fields_in_column_order() -> None:
    assert names(ThermalSample) == SAMPLE_FIELDS
    assert make_sample().events == ()


def test_every_dataclass_takes_the_listed_fields() -> None:
    reading = PageReading(t_mono=1.0, soc_temp_c=50.0, radio_temp_c=None)
    link = LinkInput(
        state="OK",
        age_s=0.5,
        rx_packets=10,
        loss_before_pct=1.0,
        loss_after_pct=0.0,
        fec_rec=2,
        rssi_dbm=-60.0,
        snr_db=20.0,
    )
    file = RunFile(path=Path("run.csv"), name="run.csv", label="a", started_utc=None, size_bytes=0)
    run = Run(
        file=file,
        meta={"panel_version": "0"},
        samples=(make_sample(),),
        t0_utc=None,
        t0_source="",
        skipped_lines=0,
    )
    snapshot = ThermalSnapshot(
        sample=make_sample(),
        sample_age_s=0.0,
        plot=make_plot(),
        run=make_view(),
        page_ok=False,
        page_detail="waiting",
    )
    assert names(PageReading) == ("t_mono", "soc_temp_c", "radio_temp_c")
    assert names(LinkInput) == (
        "state",
        "age_s",
        "rx_packets",
        "loss_before_pct",
        "loss_after_pct",
        "fec_rec",
        "rssi_dbm",
        "snr_db",
    )
    assert names(RunStats) == (
        "samples",
        "duration_s",
        "peak_temp_c",
        "peak_at_s",
        "first_dropout_at_s",
        "temp_at_first_dropout_c",
        "dropout_count",
        "dropout_total_s",
        "min_vcc_v",
        "fc_reboots",
    )
    assert names(RunFile) == ("path", "name", "label", "started_utc", "size_bytes")
    assert names(Run) == ("file", "meta", "samples", "t0_utc", "t0_source", "skipped_lines")
    assert names(RunView) == ("active", "label", "file", "elapsed_s", "rows", "stats", "error")
    assert names(ThermalPlot) == ("window_s", "data_seq", "series", "dropouts")
    assert names(ThermalSnapshot) == (
        "sample",
        "sample_age_s",
        "plot",
        "run",
        "page_ok",
        "page_detail",
    )
    for value in (reading, link, file, run, snapshot, make_stats()):
        with pytest.raises(FrozenInstanceError):
            setattr(value, "label", "x")  # noqa: B010
    assert set(snapshot.plot.series) == set(SERIES)


def test_types_import_no_monitor_engine_or_pymavlink() -> None:
    tree = ast.parse(Path(types.__file__).read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            imported += [f"{node.module}.{alias.name}" for alias in node.names]
    forbidden = ("gcspanel.monitor", "gcspanel.engine", "pymavlink")
    for name in imported:
        assert not any(f"{name}.".startswith(f"{module}.") for module in forbidden), name
