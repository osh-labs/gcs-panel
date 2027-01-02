"""`ThermalService` (plan Ref T-C.6): fake clock, simulated MAVLink, a temporary run directory."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from gcspanel.clock import FakeClock
from gcspanel.config import Config, load_config
from gcspanel.mavlink.decoder import MavDecoder
from gcspanel.monitor import LinkSnapshot, PlotData, StreamView
from gcspanel.sim.mavlink_sender import SendDatagram, mav_scenario
from gcspanel.thermal import runlog
from gcspanel.thermal.page import TemperaturePage
from gcspanel.thermal.runlog import load_run
from gcspanel.thermal.service import PAGE_NOT_CONFIGURED, ThermalService, link_input
from gcspanel.thermal.types import SERIES, ThermalSample, ThermalSnapshot
from gcspanel.wfb.model import AntennaEntry, AntennaView, RxMetrics, RxRecord

PAGE_BODY = b'{"soc":52,"radio":41}'
LABEL = "bench one"


def make_link(t_mono: float, *, traffic: bool = True) -> LinkSnapshot:
    stream: StreamView | None = None
    if traffic:
        entry = AntennaEntry(0, 5825, 1, 20, 100, -61, -60, -59, 20, 25, 30)
        best = AntennaView(0, 0, 0, entry)
        rx = RxRecord("video rx", 1.0, {"all": 100}, {"all": 1000}, (entry,), None, False)
        metrics = RxMetrics(0.02, 0.001, 3, 0, 1e6, 1.0, False)
        stream = StreamView("video rx", "rx", "OK", 0.5, rx, None, metrics, (best,), best)
    return LinkSnapshot(
        seq=1,
        t_mono=t_mono,
        t_utc=1_800_000_000.0,
        connected=traffic,
        primary_id="video rx",
        primary=stream,
        streams=() if stream is None else (stream,),
        wfb_version=None,
        channel=None,
        region=None,
        freq_mhz=None,
        bw_mhz=None,
        mcs=None,
        channel_mismatch=False,
        interval_s=1.0,
        interval_assumed=False,
        last_record_age_s=0.5,
        markers=(),
        plots=PlotData(60.0, 0, {}, {}, ()),
        recording=False,
        rec_elapsed_s=None,
        rec_file=None,
        parse_errors=0,
    )


def base_cfg(tmp_path: Path, **thermal: object) -> Config:
    cfg = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path).config
    section = dataclasses.replace(cfg.thermal, **thermal)  # type: ignore[arg-type]
    return dataclasses.replace(cfg, thermal=section)


class Rig:
    """Drives a service with scenario traffic; `step` is called every `step_dt` of clock time."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        page_body: bytes | None = None,
        run_dir: Path | None | str = "default",
        step_dt: float = 1.0,
        traffic: bool = True,
        **thermal: object,
    ) -> None:
        self.clock = FakeClock()
        self.mono0 = self.clock.monotonic()
        self.utc0 = self.clock.utc()
        cfg = base_cfg(tmp_path, **thermal)
        self.page = None
        if page_body is not None:
            body = page_body
            self.page = TemperaturePage(
                "http://127.0.0.1/temp",
                clock=self.clock,
                interval_s=cfg.thermal.page_interval_s,
                timeout_s=cfg.thermal.page_timeout_s,
                fetch=lambda _url, _timeout: body,
                threaded=False,
            )
        self.run_dir: Path | None = tmp_path / "thermal" if isinstance(run_dir, str) else run_dir
        self.events: list[tuple[str, dict[str, object]]] = []
        self.service = ThermalService(cfg, run_dir=self.run_dir, page=self.page, record=self.record)
        self.decoder = MavDecoder()
        self.step_dt = step_dt
        self.next_step = self.mono0
        self.traffic = traffic
        self.snaps: list[ThermalSnapshot] = []
        self.air_at_step: list[float | None] = []
        self.last_air: float | None = None

    # A fake session recorder.
    def record(self, write: object) -> None:
        write(self)  # type: ignore[operator]

    def write_event(self, t_utc: float, event: str, **fields: object) -> None:
        self.events.append((event, fields))

    def link(self) -> LinkSnapshot:
        return make_link(self.clock.monotonic(), traffic=self.traffic)

    def start(self, label: str = LABEL) -> None:
        self.service.start_run(label, self.clock.monotonic(), self.clock.utc(), self.link())

    def step(self) -> ThermalSnapshot:
        snap = self.service.step(self.clock.monotonic(), self.clock.utc(), self.link(), None)
        self.snaps.append(snap)
        self.air_at_step.append(self.last_air)
        return snap

    def idle(self, seconds: float) -> None:
        end = self.clock.monotonic() + seconds
        while self.next_step <= end + 1e-9:
            self.clock.advance(max(0.0, self.next_step - self.clock.monotonic()))
            self.step()
            self.next_step += self.step_dt
        self.clock.advance(max(0.0, end - self.clock.monotonic()))

    def play(self, name: str, cycles: int) -> None:
        for item in mav_scenario(name, cycles=cycles):
            if isinstance(item, SendDatagram):
                messages = self.decoder.feed(
                    item.data, t_mono=self.clock.monotonic(), t_utc=self.clock.utc()
                )
                for msg in messages:
                    if msg.name == "RAW_IMU" and msg.compid == 250:
                        temperature = msg.fields["temperature"]
                        assert isinstance(temperature, int)
                        self.last_air = temperature / 100
                    self.service.on_message(msg)
            else:
                self.idle(item.seconds)

    def rows(self) -> list[ThermalSample]:
        file = self.snaps[-1].run.file
        assert file is not None and self.run_dir is not None
        run = load_run(self.run_dir / file)
        assert run.skipped_lines == 0
        return list(run.samples)


def rel(sample: ThermalSample, rig: Rig) -> float:
    return sample.t_utc - rig.utc0


def test_link_input_maps_the_primary_stream() -> None:
    value = link_input(make_link(1000.0))
    assert value is not None
    assert value.state == "OK" and value.rx_packets == 100
    assert value.loss_before_pct == pytest.approx(2.0)
    assert value.loss_after_pct == pytest.approx(0.1)
    assert value.fec_rec == 3 and value.rssi_dbm == -60.0 and value.snr_db == 25.0
    assert link_input(make_link(1000.0, traffic=False)) is None


def test_thermal_fields_and_one_row_per_second(tmp_path: Path) -> None:
    rig = Rig(tmp_path, page_body=PAGE_BODY, step_dt=0.3)
    rig.start()
    rig.play("thermal", 30)
    newest = rig.snaps[-1].sample
    assert newest is not None
    assert newest.air_temp_page_c == 52.0 and newest.radio_temp_c == 41.0
    assert newest.air_temp_c == 52.0 and newest.air_temp_src == "page"
    index = max(i for i, s in enumerate(rig.snaps) if s.sample is newest)
    assert newest.air_temp_mav_c == rig.air_at_step[index]
    assert newest.air_temp_mav_c is not None
    assert newest.fc_imu_temp_c == 35.0
    assert newest.t0_source == "fc_boot"
    assert newest.since_up_s == pytest.approx(rel(newest, rig), abs=0.01)
    rows = rig.rows()
    assert abs(len(rows) - 30) <= 1
    gaps = [b.t_utc - a.t_utc for a, b in zip(rows, rows[1:], strict=False)]
    assert all(0.8 < gap < 1.3 for gap in gaps)
    assert sum(gaps) / len(gaps) == pytest.approx(1.0, abs=0.05)
    assert rows[0].events[0] == "run_start"
    assert rig.snaps[-1].page_ok and rig.snaps[-1].page_detail == "answering"


def _silent_blocks(cycles: int) -> list[tuple[int, int]]:
    """(first silent cycle, first talking cycle after it) of `thermal_dropout`."""
    return [(start + 6, start + 10) for start in range(60, cycles, 10) if start + 6 < cycles]


def test_dropout_without_page(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.start()
    rig.play("thermal_dropout", 100)
    rows = rig.rows()
    blocks = _silent_blocks(100)
    after = 2.5
    blank_seen = False
    for row in rows:
        r = rel(row, rig)
        inside = [(s, e) for s, e in blocks if s - 1 + after - 1 <= r <= e + 1]
        if row.dropout:
            assert inside, f"dropout at {r}"
        for s, e in blocks:
            if s - 1 + after + 1 <= r <= e - 1:
                assert row.dropout is True, f"no dropout at {r}"
            if s - 1 + 3.0 + 0.01 < r < e:
                assert row.air_temp_c is None and row.air_temp_mav_c is None
                blank_seen = blank_seen or row.dropout is True
    assert blank_seen
    # Plot spans match the dropout rows.
    snap = rig.snaps[-1]
    newest = rows[-1].t_utc
    expected: list[tuple[float, float]] = []
    start: float | None = None
    for row in rows:
        if row.dropout and start is None:
            start = row.t_utc - newest
        elif not row.dropout and start is not None:
            expected.append((start, row.t_utc - newest))
            start = None
    if start is not None:
        expected.append((start, 0.0))
    assert len(expected) == len(blocks)
    assert len(snap.plot.dropouts) == len(expected)
    flat = [x for span in snap.plot.dropouts for x in span]
    assert flat == pytest.approx([x for span in expected for x in span], abs=1e-6)
    stats = snap.run.stats
    assert stats is not None
    assert stats.first_dropout_at_s is not None
    assert stats.temp_at_first_dropout_c is not None
    assert stats.dropout_count == len(blocks)


def test_dropout_with_page_keeps_the_temperature(tmp_path: Path) -> None:
    rig = Rig(tmp_path, page_body=PAGE_BODY)
    rig.start()
    rig.play("thermal_dropout", 90)
    dropped = [row for row in rig.rows() if row.dropout]
    assert dropped
    assert all(row.air_temp_c == 52.0 and row.air_temp_src == "page" for row in dropped)


def test_brownout(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.start()
    rig.play("brownout", 60)
    rows = rig.rows()
    stats = rig.snaps[-1].run.stats
    assert stats is not None
    assert stats.min_vcc_v == pytest.approx(4.5)
    assert stats.fc_reboots == 1
    assert sum(row.events.count("fc_reboot") for row in rows) == 1
    up = [row for row in rows if row.since_up_s is not None]
    for a, b in zip(up, up[1:], strict=False):
        assert b.since_up_s is not None and a.since_up_s is not None
        assert b.since_up_s - a.since_up_s == pytest.approx(b.t_utc - a.t_utc, abs=0.01)


def test_run_before_traffic_has_no_dropout_until_heartbeat(tmp_path: Path) -> None:
    rig = Rig(tmp_path, traffic=False)
    rig.start()
    rig.idle(6.0)
    rig.play("thermal", 6)
    rows = rig.rows()
    assert all(row.dropout is None for row in rows[:5])
    assert not any(row.dropout for row in rows)
    assert rows[-1].dropout is False


def test_plot_unchanged_between_samples(tmp_path: Path) -> None:
    rig = Rig(tmp_path, step_dt=0.3)
    rig.play("thermal", 5)
    same = 0
    for a, b in zip(rig.snaps, rig.snaps[1:], strict=False):
        if a.plot.data_seq == b.plot.data_seq:
            assert a.plot is b.plot
            same += 1
        else:
            assert b.plot.data_seq == a.plot.data_seq + 1
    assert same > 0
    assert set(rig.snaps[-1].plot.series) == set(SERIES)


def test_history_is_bounded(tmp_path: Path) -> None:
    rig = Rig(tmp_path, window_min=1)
    capacity = rig.service._capacity
    rig.idle(10.0 * capacity)
    assert len(rig.snaps) >= 10 * capacity
    for name in SERIES:
        series = rig.service._history.series(name)
        assert series is not None and len(series) <= capacity
        xs, ys = rig.snaps[-1].plot.series[name]
        assert len(xs) == len(ys) <= capacity


def test_run_stops_at_max_length(tmp_path: Path) -> None:
    rig = Rig(tmp_path, max_run_minutes=1)
    rig.start()
    rig.idle(75.0)
    run = rig.snaps[-1].run
    assert not run.active and run.error == ""
    rows = rig.rows()
    assert abs(len(rows) - 61) <= 1
    assert "run_max_length" in rows[-1].events and "run_stop" in rows[-1].events
    assert [name for name, _ in rig.events] == ["thermal_run_start", "thermal_run_stop"]


def test_start_without_run_dir_gives_error(tmp_path: Path) -> None:
    rig = Rig(tmp_path, run_dir=None)
    rig.start()
    snap = rig.step()
    assert not snap.run.active
    assert snap.run.error and "/" not in snap.run.error
    assert not snap.page_ok and snap.page_detail == PAGE_NOT_CONFIGURED


def test_write_failure_stops_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(tmp_path)
    rig.start()
    rig.idle(3.0)
    assert rig.snaps[-1].run.active

    def fail(self: runlog.RunWriter, sample: ThermalSample) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(runlog.RunWriter, "write", fail)
    rig.idle(2.0)
    run = rig.snaps[-1].run
    assert not run.active
    assert run.error and "/" not in run.error
    assert [name for name, _ in rig.events] == ["thermal_run_start", "thermal_run_stop"]


def test_record_events_and_close_during_run(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.start()
    rig.play("thermal", 5)
    file = rig.snaps[-1].run.file
    assert file is not None
    rows_before = rig.snaps[-1].run.rows
    rig.service.close()
    assert rig.run_dir is not None
    run = load_run(rig.run_dir / file)
    assert run.skipped_lines == 0
    assert len(run.samples) == rows_before + 1
    assert "run_stop" in run.samples[-1].events
    assert run.meta.get("air_source") == "1/250"
    assert [name for name, _ in rig.events] == ["thermal_run_start", "thermal_run_stop"]
    for _, fields in rig.events:
        assert fields == {"label": LABEL, "file": file}
        assert all(str(tmp_path) not in str(value) for value in fields.values())


def test_stop_row_ages_the_last_link_values(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.start()
    rig.step()
    rig.service.stop_run(rig.clock.utc() + 1.0)
    last = rig.rows()[-1]
    assert "run_stop" in last.events
    assert last.link_age_s == pytest.approx(1.5)  # 0.5 at the last step, one second later
    assert last.rssi_dbm is not None and last.link_state == "OK"


def test_stop_row_long_after_the_last_step_has_no_link_values(tmp_path: Path) -> None:
    rig = Rig(tmp_path, value_max_age_s=3.0)
    rig.start()
    rig.step()
    rig.service.stop_run(rig.clock.utc() + 10.0)
    last = rig.rows()[-1]
    assert "run_stop" in last.events and last.link_state == "STALE"
    assert last.link_age_s is None and last.rx_packets is None and last.rssi_dbm is None
