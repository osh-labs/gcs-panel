"""The thermal service in the engine, tested against the MAVLink simulator."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import gcspanel.engine as engine_module
from gcspanel.clock import Clock, FakeClock
from gcspanel.config import Config, load_config
from gcspanel.engine import Engine, EngineSnapshot, StartRun, StopRun, build_engine
from gcspanel.mavlink.listener import Datagram, MavListener
from gcspanel.recorder import SessionRecorder
from gcspanel.sim.mavlink_sender import (
    DROPOUT_FROM_CYCLE,
    THERMAL_START_C,
    MavStep,
    SendDatagram,
    mav_scenario,
)
from gcspanel.system.readers import CommandResult
from gcspanel.thermal.runlog import list_runs, load_run
from gcspanel.thermal.service import ERROR_NO_DIR, PAGE_NOT_CONFIGURED, ThermalService
from gcspanel.thermal.types import PageReading, ThermalSnapshot
from gcspanel.wfb.client import ClientEvent, StatsClient

PAGE_URL = "http://127.0.0.1:18999/temp"


class SilentClient(StatsClient):
    def __init__(self, clock: FakeClock) -> None:
        super().__init__("127.0.0.1", 18103, clock=clock)

    def poll(self, timeout_s: float = 0.1) -> list[ClientEvent]:
        return []


class FakeListener(MavListener):
    """Hands out the datagrams in `waiting`. Opens no socket."""

    def __init__(self, clock: FakeClock) -> None:
        self._fake_clock = clock
        self.waiting: list[bytes] = []

    @property
    def ok(self) -> bool:
        return True

    @property
    def detail(self) -> str:
        return "fake"

    def poll(self) -> list[Datagram]:
        waiting, self.waiting = self.waiting, []
        now, utc = self._fake_clock.monotonic(), self._fake_clock.utc()
        return [Datagram(now, utc, data) for data in waiting]

    def close(self) -> None:
        pass


class NoReaders:
    def run(self, argv: tuple[str, ...]) -> CommandResult | None:
        return None

    def read_text(self, path: str) -> str | None:
        return None

    def list_dir(self, path: str) -> tuple[str, ...] | None:
        return None

    def read_link(self, path: str) -> str | None:
        return None

    def disk_free_mb(self, path: str) -> float | None:
        return None

    def kernel_release(self) -> str | None:
        return None


class FakePage:
    """Stands in for `TemperaturePage` in `build_engine`; records its construction."""

    made: list[FakePage] = []

    def __init__(self, url: str, *, clock: Clock, interval_s: float, timeout_s: float) -> None:
        self.url = url
        self.closed = False
        FakePage.made.append(self)

    @property
    def ok(self) -> bool:
        return False

    @property
    def detail(self) -> str:
        return "waiting"

    def poll(self) -> list[PageReading]:
        return []

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    return load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path).config


class Bench:
    """An engine on a fake clock, with its fake listener, session file, and run directory."""

    def __init__(self, cfg: Config, clock: FakeClock, directory: Path) -> None:
        self.clock = clock
        self.run_dir = directory / "thermal"
        self.listener = FakeListener(clock)
        self.recorder = SessionRecorder(directory, clock=clock)
        self.engine = Engine(
            cfg,
            clock=clock,
            client=SilentClient(clock),
            recorder=self.recorder,
            readers=NoReaders(),
            listener=self.listener,
            run_dir=self.run_dir,
        )

    def step(self) -> ThermalSnapshot:
        thermal = self.engine.step().thermal
        assert thermal is not None
        return thermal

    def play(self, steps: Iterator[MavStep]) -> ThermalSnapshot | None:
        last = None
        for item in steps:
            if isinstance(item, SendDatagram):
                self.listener.waiting.append(item.data)
            else:
                last = self.step()
                self.clock.advance(item.seconds)
        return last

    def events(self) -> list[dict[str, Any]]:
        entries = [json.loads(line) for line in self.recorder.path.read_bytes().splitlines()]
        return [e["data"] for e in entries if e["kind"] == "event"]


@pytest.fixture
def bench(cfg: Config, fake_clock: FakeClock, tmp_path: Path) -> Bench:
    return Bench(cfg, fake_clock, tmp_path / "data")


def test_messages_reach_the_service(bench: Bench) -> None:
    bench.play(mav_scenario("thermal", cycles=5))
    thermal = bench.step()
    bench.engine.close()
    sample = thermal.sample
    assert sample is not None
    assert sample.fc_imu_temp_c == 35.0
    assert sample.air_temp_mav_c is not None
    assert THERMAL_START_C <= sample.air_temp_mav_c <= THERMAL_START_C + 2
    assert sample.air_temp_c == sample.air_temp_mav_c and sample.air_temp_src == "mavlink"
    assert sample.armed == "DISARMED"


def test_a_run_with_dropouts(bench: Bench) -> None:
    bench.engine.post(StartRun("dropout run"))
    bench.play(mav_scenario("thermal_dropout", cycles=DROPOUT_FROM_CYCLE + 20))
    bench.engine.post(StopRun())
    thermal = bench.step()
    bench.engine.close()
    assert not thermal.run.active and thermal.run.error == ""
    (run_file,) = list_runs(bench.run_dir)
    run = load_run(run_file.path)
    assert run.skipped_lines == 0
    assert any(sample.dropout for sample in run.samples)
    assert "run_start" in run.samples[0].events and "run_stop" in run.samples[-1].events
    events = [e for e in bench.events() if str(e["event"]).startswith("thermal_run")]
    assert [e["event"] for e in events] == ["thermal_run_start", "thermal_run_stop"]
    assert {e["file"] for e in events} == {run_file.name}
    text = bench.recorder.path.read_text()
    assert str(bench.run_dir) not in text and "/" not in run_file.name


def test_run_commands_of_one_step_are_applied_in_order(bench: Bench) -> None:
    bench.engine.post(StartRun("short"))
    bench.engine.post(StopRun())
    thermal = bench.step()
    assert not thermal.run.active and thermal.run.label == "short"
    (run_file,) = list_runs(bench.run_dir)
    samples = load_run(run_file.path).samples
    assert len(samples) == 1
    assert samples[0].events[:2] == ("run_start", "run_stop")
    bench.engine.close()


def test_a_run_posted_before_close_starts_nothing(bench: Bench) -> None:
    bench.step()
    bench.engine.post(StartRun("late"))
    bench.engine.close()
    assert not bench.run_dir.exists() or list_runs(bench.run_dir) == ()
    assert not [e for e in bench.events() if e["event"] == "thermal_run_start"]


def test_close_during_a_run_completes_the_file(bench: Bench) -> None:
    bench.engine.post(StartRun("open"))
    bench.play(mav_scenario("thermal", cycles=3))
    assert bench.step().run.active
    bench.engine.close()
    (run_file,) = list_runs(bench.run_dir)
    run = load_run(run_file.path)
    assert run.skipped_lines == 0 and "run_stop" in run.samples[-1].events
    events = [e["event"] for e in bench.events()]
    assert events.count("thermal_run_stop") == 1


def test_telemetry_off(cfg: Config, fake_clock: FakeClock, tmp_path: Path) -> None:
    cfg = replace(cfg, mavlink=replace(cfg.mavlink, enabled=False))
    bench = Bench(cfg, fake_clock, tmp_path / "data")
    bench.play(mav_scenario("thermal", cycles=2))
    snapshot: EngineSnapshot = bench.engine.step()
    bench.engine.close()
    assert snapshot.telemetry is None
    assert snapshot.thermal is not None and snapshot.thermal.sample is not None
    assert snapshot.thermal.sample.armed == ""
    assert snapshot.thermal.sample.fc_imu_temp_c is None


def test_thermal_disabled(cfg: Config, fake_clock: FakeClock, tmp_path: Path) -> None:
    cfg = replace(cfg, thermal=replace(cfg.thermal, enabled=False))
    bench = Bench(cfg, fake_clock, tmp_path / "data")
    bench.engine.post(StartRun("none"))
    snapshot = bench.engine.step()
    bench.engine.close()
    assert snapshot.thermal is None
    assert not bench.run_dir.exists()


def _offline(cfg: Config, **thermal: Any) -> Config:
    # No listener port is bound by these engines.
    return replace(
        cfg,
        mavlink=replace(cfg.mavlink, enabled=False),
        thermal=replace(cfg.thermal, **thermal),
    )


def test_build_engine_without_recording_starts_no_run(cfg: Config, fake_clock: FakeClock) -> None:
    engine = build_engine(_offline(cfg), clock=fake_clock, record=False)
    engine.post(StartRun("x"))
    thermal = engine.step(0.0).thermal
    engine.close()
    assert thermal is not None
    assert not thermal.run.active and thermal.run.error == ERROR_NO_DIR


@pytest.mark.parametrize(
    ("url", "demo", "made"),
    [("", False, False), (PAGE_URL, False, True), (PAGE_URL, True, False)],
)
def test_build_engine_page(
    cfg: Config,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    url: str,
    demo: bool,
    made: bool,
) -> None:
    FakePage.made = []
    monkeypatch.setattr(engine_module, "TemperaturePage", FakePage)
    engine = build_engine(_offline(cfg, page_url=url), clock=fake_clock, record=False, demo=demo)
    thermal = engine.step(0.0).thermal
    engine.close()
    assert thermal is not None
    if made:
        (page,) = FakePage.made
        assert page.url == PAGE_URL and page.closed
        assert thermal.page_detail == "waiting"
    else:
        assert FakePage.made == []
        assert thermal.page_detail == PAGE_NOT_CONFIGURED


def _broken(*_args: object, **_kwargs: object) -> Any:
    raise RuntimeError("thermal fault")


def test_a_fault_in_thermal_step_leaves_the_engine_running(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench.engine.post(StartRun("faulty"))
    bench.play(mav_scenario("thermal", cycles=2))
    monkeypatch.setattr(ThermalService, "step", _broken)
    snapshot = bench.engine.step()
    assert snapshot.thermal is None and snapshot.link is not None
    bench.engine.post(StartRun("after"))
    assert bench.engine.step().thermal is None
    bench.engine.close()
    events = [e["event"] for e in bench.events()]
    assert events.count("thermal_error") == 1
    assert events.count("thermal_run_start") == 1 and events.count("thermal_run_stop") == 1
    (run_file,) = list_runs(bench.run_dir)
    assert "run_stop" in load_run(run_file.path).samples[-1].events


def test_a_fault_in_thermal_messages_leaves_telemetry_running(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ThermalService, "on_message", _broken)
    for item in mav_scenario("thermal", cycles=2):
        if isinstance(item, SendDatagram):
            bench.listener.waiting.append(item.data)
    snapshot = bench.engine.step()
    bench.engine.close()
    assert snapshot.thermal is None
    assert snapshot.telemetry is not None and snapshot.telemetry.armed is not None
    assert [e["event"] for e in bench.events()].count("thermal_error") == 1


def test_a_failed_construction_closes_the_page(
    cfg: Config, fake_clock: FakeClock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = FakePage(PAGE_URL, clock=fake_clock, interval_s=1.0, timeout_s=1.0)
    monkeypatch.setattr(engine_module, "ThermalService", _broken)
    with pytest.raises(RuntimeError):
        Engine(
            cfg,
            clock=fake_clock,
            client=SilentClient(fake_clock),
            recorder=None,
            readers=NoReaders(),
            run_dir=tmp_path / "thermal",
            temperature_page=page,  # type: ignore[arg-type]
        )
    assert page.closed
