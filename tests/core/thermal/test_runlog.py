"""The thermal run log: cells, file layout, names, reading back, and normalization."""

from __future__ import annotations

import csv
import io
from dataclasses import fields, replace
from pathlib import Path

import pytest

from gcspanel.thermal.runlog import (
    COLUMNS,
    FORMAT_LINE,
    RunWriter,
    clean_label,
    list_runs,
    load_run,
    row_to_sample,
    run_slug,
    sample_to_row,
)
from gcspanel.thermal.types import ThermalSample

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "thermal_run_small.csv"
BASE = 1767225600.0  # 2026-01-01T00:00:00Z, synthetic
META = {
    "sample_interval_s": "1.0",
    "dropout_after_s": "2.5",
    "value_max_age_s": "3.0",
    "air_source": "1/250",
    "panel_version": "0.0.0",
}

FULL = ThermalSample(
    t_utc=BASE + 1.25,
    run_s=1.25,
    since_up_s=10.5,
    t0_source="fc_boot",
    air_temp_c=51.25,
    air_temp_src="page",
    air_temp_page_c=51.25,
    air_temp_mav_c=49.5,
    radio_temp_c=45.75,
    page_age_s=0.5,
    fc_hb_age_s=0.125,
    fc_hb_count=2,
    air_msg_age_s=0.25,
    air_msg_count=7,
    fc_gap_messages=3,
    link_state="OK",
    link_age_s=0.375,
    rx_packets=1234,
    loss_before_pct=2.5,
    loss_after_pct=0.125,
    fec_rec=5,
    rssi_dbm=-61.0,
    snr_db=18.5,
    fc_vcc_v=5.125,
    fc_vservo_v=5.25,
    batt_v=12.375,
    fc_imu_temp_c=36.5,
    fc_mcu_temp_c=44.25,
    fc_mcu_v=3.25,
    fc_boot_s=10.5,
    armed="DISARMED",
    dropout=False,
    events=("t0_fc_boot", "dropout_end"),
)

OPTIONAL = tuple(
    f.name
    for f in fields(ThermalSample)
    if f.name not in ("t_utc", "t0_source", "air_temp_src", "link_state", "armed", "events")
    and f.name not in ("fc_hb_count", "air_msg_count")
)
EMPTY = replace(
    FULL,
    t0_source="",
    air_temp_src="",
    link_state="",
    armed="",
    fc_hb_count=0,
    air_msg_count=0,
    events=(),
    **dict.fromkeys(OPTIONAL),  # type: ignore[arg-type]
)


def sample_at(t_utc: float, **changes: object) -> ThermalSample:
    return replace(FULL, t_utc=t_utc, **changes)  # type: ignore[arg-type]


def write_run(directory: Path, label: str, started: float, samples: list[ThermalSample]) -> Path:
    writer = RunWriter(directory, label, started_utc=started, meta=META)
    for sample in samples:
        writer.write(sample)
    writer.close()
    return directory / writer.name


# -- cells --------------------------------------------------------------------------------


def test_columns_are_times_then_sample_fields_in_order() -> None:
    names = [f.name for f in fields(ThermalSample)]
    assert COLUMNS == ("t_utc", "iso_utc", *names[1:])
    assert len(COLUMNS) == len(set(COLUMNS))


@pytest.mark.parametrize("sample", [FULL, EMPTY], ids=["full", "empty"])
def test_sample_survives_row_and_back(sample: ThermalSample) -> None:
    row = sample_to_row(sample)
    assert tuple(row) == COLUMNS
    assert row_to_sample(row) == sample


def test_none_is_empty_cell_and_zero_count_is_zero() -> None:
    row = sample_to_row(EMPTY)
    for name in OPTIONAL:
        assert row[name] == "", name
    assert row["fc_hb_count"] == "0"
    assert row["air_msg_count"] == "0"
    back = row_to_sample(row)
    assert back.fc_gap_messages is None
    assert back.rx_packets is None
    assert back.dropout is None
    zero = sample_to_row(replace(FULL, fc_gap_messages=0, rx_packets=0, dropout=False))
    assert zero["fc_gap_messages"] == "0"
    assert zero["rx_packets"] == "0"
    assert zero["dropout"] == "0"
    assert row_to_sample(zero).fc_gap_messages == 0


def test_cell_forms() -> None:
    row = sample_to_row(replace(FULL, dropout=True))
    assert row["t_utc"] == "1767225601.250"
    assert row["iso_utc"] == "2026-01-01T00:00:01.250Z"
    assert row["air_temp_c"] == "51.25"
    assert row["fc_vcc_v"] == "5.125"
    assert row["loss_after_pct"] == "0.125"
    assert row["dropout"] == "1"
    assert row["events"] == "t0_fc_boot;dropout_end"


@pytest.mark.parametrize(
    ("name", "cell"),
    [
        ("t_utc", ""),
        ("t_utc", "abc"),
        ("fc_hb_count", ""),
        ("fc_hb_count", "1.5"),
        ("air_temp_c", "nan"),
        ("dropout", "yes"),
        ("t0_source", "guess"),
        ("air_temp_src", "other"),
        ("armed", "maybe"),
    ],
)
def test_unreadable_cell_is_value_error(name: str, cell: str) -> None:
    row = sample_to_row(FULL)
    row[name] = cell
    with pytest.raises(ValueError):
        row_to_sample(row)


def test_missing_column_is_value_error() -> None:
    row = sample_to_row(FULL)
    del row["events"]
    with pytest.raises(ValueError):
        row_to_sample(row)


# -- labels and names ---------------------------------------------------------------------


def test_clean_label() -> None:
    assert clean_label("  bench\tsoak \n run\r\n2  ") == "bench soak run 2"
    assert clean_label("a\x00b\x1bc\x7fd") == "abcd"
    assert clean_label("hot, fan off") == "hot, fan off"
    assert clean_label("") == "unlabeled"
    assert clean_label(" \n\x01 ") == "unlabeled"
    assert clean_label("x" * 100) == "x" * 60


def test_run_slug() -> None:
    assert run_slug("Bench Soak, fan off!") == "bench-soak-fan-off"
    assert run_slug("line\nbreak") == "line-break"
    assert run_slug("--a__b--") == "a-b"
    assert run_slug("Über 50°C") == "ber-50-c"
    assert run_slug("!!!") == "unlabeled"
    slug = run_slug("a very long label that goes on and on")
    assert len(slug) <= 24
    assert slug == "a-very-long-label-that-g"
    assert not run_slug("abcdefghijklmnopqrstuvw x").endswith("-")


def test_file_name_and_same_second(tmp_path: Path) -> None:
    first = RunWriter(tmp_path, "Soak, 1", started_utc=BASE + 0.2, meta=META)
    second = RunWriter(tmp_path, "Soak, 1", started_utc=BASE + 0.7, meta=META)
    third = RunWriter(tmp_path, "Soak, 1", started_utc=BASE + 0.9, meta=META)
    for writer in (first, second, third):
        writer.close()
    assert first.name == "run-20260101T000000Z-soak-1.csv"
    assert second.name == "run-20260101T000000Z-soak-1-2.csv"
    assert third.name == "run-20260101T000000Z-soak-1-3.csv"
    assert len({first.name, second.name, third.name}) == 3


# -- the file -----------------------------------------------------------------------------


def test_layout_and_rows_on_disk_after_each_write(tmp_path: Path) -> None:
    meta = {**META, "note": "two\nlines"}
    writer = RunWriter(tmp_path, "hot,\nbench\x07 run", started_utc=BASE, meta=meta)
    path = tmp_path / writer.name
    writer.write(FULL)
    with path.open(encoding="utf-8", newline="") as other:
        text = other.read()
    lines = text.split("\n")
    assert lines[0] == FORMAT_LINE
    assert lines[1] == "# label: hot, bench run"
    assert lines[2] == "# started_utc: 2026-01-01T00:00:00.000Z"
    assert lines[3:8] == [f"# {k}: {v}" for k, v in META.items()]
    assert lines[8] == "# note: two lines"
    assert lines[9] == ",".join(COLUMNS)
    assert text.endswith("\n")
    assert len(lines) == 12  # ten header lines, one row, and the empty end
    assert writer.rows == 1
    writer.write(EMPTY)
    with path.open(encoding="utf-8", newline="") as other:
        rows = list(csv.DictReader(io.StringIO(other.read().split("\n", 9)[9])))
    assert writer.rows == 2
    assert [row_to_sample(r) for r in rows] == [FULL, EMPTY]
    writer.close()
    writer.close()


def test_file_holds_no_directory_or_home(tmp_path: Path) -> None:
    directory = tmp_path / "secret-dir-name"
    path = write_run(directory, "soak", BASE, [FULL, EMPTY])
    text = path.read_text(encoding="utf-8")
    assert "secret-dir-name" not in text
    assert str(Path.home()) not in text
    assert str(tmp_path) not in text


def test_writer_cannot_create_file(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(OSError):
        RunWriter(blocker, "soak", started_utc=BASE, meta=META)


def test_round_trip_through_file(tmp_path: Path) -> None:
    path = write_run(tmp_path, "soak", BASE, [FULL, replace(EMPTY, t_utc=BASE + 2)])
    run = load_run(path)
    assert run.skipped_lines == 0
    assert run.samples[0] == FULL
    assert run.samples[1].since_up_s == pytest.approx(BASE + 2 - (FULL.t_utc - 10.5))
    assert run.meta["label"] == "soak"
    assert run.meta["air_source"] == "1/250"
    assert run.file.label == "soak"
    assert run.file.started_utc == BASE
    assert run.file.size_bytes == path.stat().st_size


def test_truncated_last_line_is_skipped_and_counted(tmp_path: Path) -> None:
    path = write_run(tmp_path, "soak", BASE, [FULL, sample_at(BASE + 2), sample_at(BASE + 3)])
    text = path.read_text(encoding="utf-8")
    path.write_text(text[: len(text) - 5], encoding="utf-8")
    run = load_run(path)
    assert run.skipped_lines == 1
    assert [s.t_utc for s in run.samples] == [FULL.t_utc, BASE + 2]


def test_bad_rows_are_skipped_and_counted(tmp_path: Path) -> None:
    path = write_run(tmp_path, "soak", BASE, [FULL])
    with path.open("a", encoding="utf-8") as handle:
        handle.write("1,2,3\n")
        handle.write(",".join(["x"] * len(COLUMNS)) + "\n")
        handle.write("\n")
    run = load_run(path)
    assert run.skipped_lines == 2
    assert run.samples == (FULL,)


def test_unreadable_file_raises_os_error(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        load_run(tmp_path / "missing.csv")
    with pytest.raises(OSError):
        load_run(tmp_path)


def test_list_runs_order_and_labels(tmp_path: Path) -> None:
    write_run(tmp_path, "middle", BASE + 60, [FULL])
    write_run(tmp_path, "Old, one", BASE, [FULL])
    write_run(tmp_path, "newest", BASE + 120, [])
    (tmp_path / "notes.txt").write_text("not a run")
    runs = list_runs(tmp_path)
    assert [r.label for r in runs] == ["newest", "middle", "Old, one"]
    assert [r.started_utc for r in runs] == [BASE + 120, BASE + 60, BASE]
    assert runs[2].name == "run-20260101T000000Z-old-one.csv"
    assert all(r.size_bytes == r.path.stat().st_size for r in runs)
    assert list_runs(tmp_path / "absent") == ()


# -- power-on normalization -------------------------------------------------------------


def test_load_run_normalizes_fc_boot(tmp_path: Path) -> None:
    samples = [
        sample_at(BASE + 0, since_up_s=None, t0_source=""),
        sample_at(BASE + 1, since_up_s=20.0, t0_source="fc_boot"),
        sample_at(BASE + 2, since_up_s=21.0, t0_source="fc_boot"),
    ]
    run = load_run(write_run(tmp_path, "soak", BASE, samples))
    assert run.t0_source == "fc_boot"
    assert run.t0_utc == BASE - 19.0
    assert [s.since_up_s for s in run.samples] == [19.0, 20.0, 21.0]


def test_load_run_normalizes_first_packet(tmp_path: Path) -> None:
    samples = [
        sample_at(BASE + 0, since_up_s=None, t0_source=""),
        sample_at(BASE + 1, since_up_s=None, t0_source=""),
        sample_at(BASE + 2, since_up_s=0.0, t0_source="first_packet"),
        sample_at(BASE + 3, since_up_s=1.0, t0_source="first_packet"),
    ]
    run = load_run(write_run(tmp_path, "soak", BASE, samples))
    assert run.t0_source == "first_packet"
    assert run.t0_utc == BASE + 2
    assert [s.since_up_s for s in run.samples] == [-2.0, -1.0, 0.0, 1.0]


def test_load_run_prefers_later_fc_boot_over_first_packet(tmp_path: Path) -> None:
    samples = [
        sample_at(BASE + 0, since_up_s=None, t0_source=""),
        sample_at(BASE + 1, since_up_s=0.0, t0_source="first_packet"),
        sample_at(BASE + 2, since_up_s=1.0, t0_source="first_packet"),
        sample_at(BASE + 3, since_up_s=3.5, t0_source="fc_boot"),
        sample_at(BASE + 4, since_up_s=4.5, t0_source="fc_boot"),
    ]
    run = load_run(write_run(tmp_path, "soak", BASE, samples))
    assert run.t0_source == "fc_boot"
    assert run.t0_utc == BASE - 0.5
    assert [s.since_up_s for s in run.samples] == [0.5, 1.5, 2.5, 3.5, 4.5]


def test_load_run_without_power_on(tmp_path: Path) -> None:
    samples = [sample_at(BASE + i, since_up_s=None, t0_source="") for i in range(3)]
    run = load_run(write_run(tmp_path, "soak", BASE, samples))
    assert run.t0_utc is None
    assert run.t0_source == ""
    assert [s.since_up_s for s in run.samples] == [None, None, None]


def test_fixture_loads_and_normalizes() -> None:
    run = load_run(FIXTURE)
    assert run.skipped_lines == 0
    assert len(run.samples) == 30
    assert run.file.label == "Bench soak, small"
    assert run.file.started_utc == BASE
    assert run.meta["air_source"] == "1/250"
    assert run.t0_source == "fc_boot"
    assert run.t0_utc == BASE + 0.5
    assert run.samples[0].since_up_s == -0.5
    assert run.samples[3].since_up_s == 2.5
    assert run.samples[29].since_up_s == 28.5


# -- damaged files and writer failures ----------------------------------------------------


def test_stray_quote_costs_only_its_own_line(tmp_path: Path) -> None:
    samples = [sample_at(BASE + i) for i in range(6)]
    path = write_run(tmp_path, "soak", BASE, samples)
    lines = path.read_text(encoding="utf-8").split("\n")
    lines.insert(12, '1767225602.500,"unclosed quote,' + "," * (len(COLUMNS) - 3))
    path.write_text("\n".join(lines), encoding="utf-8")
    run = load_run(path)
    assert run.skipped_lines == 1
    assert [s.t_utc for s in run.samples] == [s.t_utc for s in samples]


@pytest.mark.parametrize("line", ['"' + "x" * 200_000, "x" * 200_000, "1,\x00,2"])
def test_overlong_or_odd_line_is_skipped_without_csv_error(tmp_path: Path, line: str) -> None:
    path = write_run(tmp_path, "soak", BASE, [FULL])
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
        handle.write(",".join(sample_to_row(sample_at(BASE + 9)).values()) + "\n")
    run = load_run(path)
    assert run.skipped_lines == 1
    assert [s.t_utc for s in run.samples] == [FULL.t_utc, BASE + 9]


def test_text_cell_line_breaks_become_spaces(tmp_path: Path) -> None:
    sample = replace(FULL, link_state="OK\nNEXT", armed="DISARMED")
    assert sample_to_row(sample)["link_state"] == "OK NEXT"
    run = load_run(write_run(tmp_path, "soak", BASE, [sample, FULL]))
    assert run.skipped_lines == 0
    assert [s.link_state for s in run.samples] == ["OK NEXT", "OK"]


def test_nan_and_infinity_are_blank_cells() -> None:
    row = sample_to_row(replace(FULL, air_temp_c=float("nan"), fc_vcc_v=float("inf")))
    assert row["air_temp_c"] == ""
    assert row["fc_vcc_v"] == ""
    assert "nan" not in ",".join(row.values()).lower()


def test_write_raises_only_os_error(tmp_path: Path) -> None:
    writer = RunWriter(tmp_path, "soak", started_utc=BASE, meta=META)
    writer.write(FULL)
    for t_utc in (float("nan"), float("inf"), 1e300):
        with pytest.raises(OSError):
            writer.write(replace(FULL, t_utc=t_utc))
    assert writer.rows == 1
    writer.close()
    with pytest.raises(OSError):
        writer.write(FULL)
    run = load_run(tmp_path / writer.name)
    assert run.skipped_lines == 0
    assert run.samples == (FULL,)


@pytest.mark.parametrize("started", [float("nan"), float("inf"), 1e300])
def test_absurd_start_is_os_error_and_leaves_no_file(tmp_path: Path, started: float) -> None:
    with pytest.raises(OSError):
        RunWriter(tmp_path, "soak", started_utc=started, meta=META)
    assert list(tmp_path.iterdir()) == []


class _FailingFile:
    def __init__(self, error: BaseException) -> None:
        self.error = error
        self.closed = False

    def write(self, text: str) -> int:
        raise self.error

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


@pytest.mark.parametrize(
    "error", [OSError(28, "No space left"), UnicodeEncodeError("utf-8", "x", 0, 1, "bad")]
)
def test_failed_header_write_leaves_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    failing = _FailingFile(error)

    def create(directory: Path, stem: str) -> tuple[_FailingFile, str]:
        (directory / f"{stem}.csv").write_text("")
        return failing, f"{stem}.csv"

    monkeypatch.setattr(RunWriter, "_create", staticmethod(create))
    with pytest.raises(OSError):
        RunWriter(tmp_path, "soak", started_utc=BASE, meta=META)
    assert failing.closed
    assert list(tmp_path.iterdir()) == []
