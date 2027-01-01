"""The bench page in the engine: held commands, the armed view of the step, and the demo path."""

from __future__ import annotations

import json
import subprocess
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from gcspanel import engine as engine_module
from gcspanel.airunit.service import BenchService
from gcspanel.airunit.types import (
    Apply,
    BenchOp,
    BenchOutcome,
    BenchResult,
    BenchSnapshot,
    ReadFiles,
)
from gcspanel.clock import FakeClock
from gcspanel.config import Config, load_config
from gcspanel.control.actionlog import ActionLog
from gcspanel.control.types import Permit
from gcspanel.engine import (
    Engine,
    EngineSnapshot,
    RunBench,
    SetBenchActive,
    SetManual,
    build_engine,
)
from gcspanel.mavlink.armed import LastKnownStore
from gcspanel.mavlink.listener import Datagram, MavListener
from gcspanel.mavlink.types import ArmedState
from gcspanel.recorder import SessionRecorder
from gcspanel.sim.airunit import FakeAirUnit
from gcspanel.sim.mavlink_sender import MavStep, SendDatagram, mav_scenario
from gcspanel.sim.scenarios import settings_line
from gcspanel.system.readers import CommandResult
from gcspanel.wfb.client import ClientEvent, Connected, Line, StatsClient

FINAL = set(BenchOutcome) - {BenchOutcome.RUNNING}
ANTENNA = {"freq": 5825, "mcs": 1, "bw": 20, "pkt_recv": 9, "rssi_avg": -50, "snr_avg": 30}


def record(t_utc: float) -> bytes:
    return json.dumps(
        {
            "type": "rx",
            "id": "video rx",
            "timestamp": t_utc,
            "packets": {
                "all": [9, 9],
                "out": [8, 8],
                "lost": [0, 0],
                "out_bytes": [800, 800],
                "frags": [12, 12],
                "frags_lost": [0, 0],
                "fec_rec": [0, 0],
            },
            "rx_ant_stats": [{"ant": 0, **ANTENNA}],
            "session": {"fec_type": "VDM_RS", "fec_k": 8, "fec_n": 12},
        }
    ).encode()


class LinkClient(StatsClient):
    """A primary stream on 5825 MHz (channel 165), with a new record at every poll."""

    def __init__(self, clock: FakeClock) -> None:
        super().__init__("127.0.0.1", 18103, clock=clock)
        self._fake_clock = clock
        self._started = False

    def poll(self, timeout_s: float = 0.1) -> list[ClientEvent]:
        mono, utc = self._fake_clock.monotonic(), self._fake_clock.utc()
        events: list[ClientEvent] = []
        if not self._started:
            self._started = True
            events += [Connected(mono, utc), Line(mono, utc, settings_line().strip())]
        events.append(Line(mono, utc, record(utc)))
        return events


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


def base_cfg(tmp_path: Path) -> Config:
    cfg = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path).config
    return replace(
        cfg,
        mavlink=replace(cfg.mavlink, listen_port=0),
        paths=replace(cfg.paths, data_dir=str(tmp_path / "data")),
    )


def unlocked(cfg: Config) -> Config:
    return replace(cfg, validation=replace(cfg.validation, air_unit="stage4:2027-01-01"))


class Rig:
    def __init__(self, cfg: Config, clock: FakeClock, directory: Path) -> None:
        self.cfg = cfg
        self.clock = clock
        self.fake = FakeAirUnit(clock=clock)
        self.listener = FakeListener(clock)
        self.recorder = SessionRecorder(directory, clock=clock)
        self.bench = BenchService(
            cfg,
            clock=clock,
            transport=self.fake,
            log=ActionLog(directory, clock=clock),
            sleep=clock.advance,
            threaded=False,
        )
        self.engine = Engine(
            cfg,
            clock=clock,
            client=LinkClient(clock),
            recorder=self.recorder,
            readers=NoReaders(),
            listener=self.listener,
            armed_store=LastKnownStore(directory / "state" / "armed.json"),
            bench=self.bench,
        )
        self.last: EngineSnapshot | None = None

    def step(self) -> BenchSnapshot:
        self.last = self.engine.step()
        assert self.last.bench is not None
        return self.last.bench

    def play(self, steps: Iterator[MavStep]) -> None:
        for item in steps:
            if isinstance(item, SendDatagram):
                self.listener.waiting.append(item.data)
            else:
                self.step()
                self.clock.advance(item.seconds)

    def run(self, command: RunBench) -> BenchResult:
        """Post the command and step, with a newer link each time, until its result is final."""
        self.engine.post(command)
        for _ in range(50):
            last = self.step().last
            if last is not None and last.outcome in FINAL:
                return last
            self.clock.advance(0.5)
        raise AssertionError("no final result")

    def manual(self, check_id: str) -> bool:
        assert self.last is not None
        return self.last.manual[check_id]

    def events(self, name: str) -> list[dict[str, Any]]:
        self.recorder.flush_if_due()
        entries = [json.loads(line) for line in self.recorder.path.read_bytes().splitlines()]
        data = [e["data"] for e in entries if e["kind"] == "event"]
        return [d for d in data if d["event"] == name]


@pytest.fixture
def rig(tmp_path: Path, fake_clock: FakeClock) -> Iterator[Rig]:
    rig = Rig(unlocked(base_cfg(tmp_path)), fake_clock, tmp_path / "data")
    yield rig
    rig.engine.close()


# Operations and the gate


def test_read_then_set_channel_confirms(rig: Rig) -> None:
    rig.play(mav_scenario("disarmed", cycles=2))
    read = rig.run(RunBench(BenchOp.READ))
    files = rig.step().files
    assert read.outcome is BenchOutcome.CONFIRMED
    assert files is not None and files.channel == 132
    assert rig.fake.ops == [ReadFiles()]

    rig.engine.post(SetManual("props_off", True))
    result = rig.run(RunBench(BenchOp.SET_CHANNEL, 165))
    assert result.outcome is BenchOutcome.CONFIRMED, result.detail
    assert result.file_value == 165 and rig.fake.radio_channel == 165
    assert Apply() in rig.fake.ops
    assert rig.manual("props_off") is True


def test_armed_blocks_and_resets_props_off(rig: Rig) -> None:
    rig.play(mav_scenario("armed", cycles=2))
    rig.engine.post(SetManual("props_off", True))
    result = rig.run(RunBench(BenchOp.SET_CHANNEL, 165))
    bench = rig.step()
    assert bench.gate.permit is Permit.BLOCKED
    assert result.outcome is BenchOutcome.REFUSED
    assert result.detail.startswith("vehicle is ARMED")
    assert bench.props_off is False and rig.manual("props_off") is False
    assert rig.fake.ops == []


def test_telemetry_off_blocks_even_a_read(tmp_path: Path, fake_clock: FakeClock) -> None:
    cfg = unlocked(base_cfg(tmp_path))
    cfg = replace(cfg, mavlink=replace(cfg.mavlink, enabled=False))
    rig = Rig(cfg, fake_clock, tmp_path / "data")
    try:
        rig.engine.post(SetBenchActive(True))
        bench = rig.step()
        assert rig.last is not None and rig.last.telemetry is None
        assert bench.gate.permit is Permit.BLOCKED
        assert bench.gate.reason.startswith("telemetry is off")
        read = rig.run(RunBench(BenchOp.READ))
        assert read.outcome is BenchOutcome.REFUSED
        rig.engine.post(SetManual("props_off", True))
        change = rig.run(RunBench(BenchOp.SET_CHANNEL, 165))
        assert change.outcome is BenchOutcome.REFUSED
    finally:
        rig.engine.close()
    assert rig.fake.ops == []


def test_no_heartbeat_ever_allows_but_needs_props_off(rig: Rig) -> None:
    bench = rig.step()
    assert rig.last is not None and rig.last.telemetry is not None
    assert rig.last.telemetry.armed.state is ArmedState.UNKNOWN
    assert bench.gate.permit is Permit.ALLOWED
    result = rig.run(RunBench(BenchOp.SET_CHANNEL, 165))
    assert result.outcome is BenchOutcome.REFUSED
    assert result.detail == "confirm that the propellers are off"
    assert rig.fake.ops == []


def test_stored_armed_blocks_until_a_disarmed_heartbeat(
    tmp_path: Path, fake_clock: FakeClock
) -> None:
    directory = tmp_path / "data"
    LastKnownStore(directory / "state" / "armed.json").save(ArmedState.ARMED, fake_clock.utc())
    rig = Rig(unlocked(base_cfg(tmp_path)), fake_clock, directory)
    try:
        bench = rig.step()
        assert bench.gate.permit is Permit.BLOCKED
        assert bench.gate.reason.startswith("last known state is ARMED")
        read = rig.run(RunBench(BenchOp.READ))
        assert read.outcome is BenchOutcome.REFUSED and rig.fake.ops == []
        rig.play(mav_scenario("disarmed", cycles=1))
        fake_clock.advance(rig.cfg.mavlink.heartbeat_timeout_s + 1)
        bench = rig.step()
        assert rig.last is not None and rig.last.telemetry is not None
        assert rig.last.telemetry.armed.state is ArmedState.UNKNOWN
        assert bench.gate.permit is Permit.ALLOWED
    finally:
        rig.engine.close()


# Age and shutdown


def test_an_old_command_expires(rig: Rig) -> None:
    rig.engine.post(RunBench(BenchOp.READ))
    rig.clock.advance(rig.cfg.controls.command_max_age_s + 0.5)
    last = rig.step().last
    assert last is not None and last.outcome is BenchOutcome.REFUSED
    assert last.detail == "command expired"
    assert rig.fake.ops == []


def test_a_queued_command_sends_nothing_at_close(rig: Rig) -> None:
    rig.step()
    rig.engine.post(SetManual("props_off", True))
    rig.engine.post(RunBench(BenchOp.READ))
    rig.engine.post(RunBench(BenchOp.SET_CHANNEL, 165))
    rig.engine.close()
    assert rig.fake.ops == []


# Session events


def test_a_final_result_writes_one_bench_event(rig: Rig) -> None:
    rig.engine.post(SetManual("props_off", True))
    result = rig.run(RunBench(BenchOp.SET_CHANNEL, 165))
    for _ in range(3):
        rig.clock.advance(0.5)
        rig.step()
    events = rig.events("bench")
    assert [(e["number"], e["action"], e["outcome"]) for e in events] == [
        (result.number, "set-channel", result.outcome.value)
    ]


# build_engine


def test_build_engine_tracked_defaults(
    tmp_path: Path, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("an unconfigured air unit must not build a transport")

    monkeypatch.setattr(engine_module, "SshTransport", refuse)
    engine = build_engine(base_cfg(tmp_path), clock=fake_clock)
    try:
        snapshot = engine.step(0)
    finally:
        engine.close()
    bench = snapshot.bench
    assert bench is not None and bench.locked and not bench.configured and not bench.demo
    assert dict(snapshot.manual) == {"antennas": False, "props_off": False}


def test_build_engine_demo_runs_a_change(
    tmp_path: Path, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("demo mode must not start a process")

    monkeypatch.setattr(subprocess, "run", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)
    engine = build_engine(base_cfg(tmp_path), clock=fake_clock, demo=True)
    bench_service = engine._bench
    assert bench_service is not None
    bench_service._sleep = fake_clock.advance  # the worker's waits use the fake clock
    result: BenchResult | None = None
    try:
        first = engine.step(0).bench
        assert first is not None and (first.locked, first.demo, first.configured) == (
            False,
            True,
            True,
        )
        assert first.gate.permit is Permit.ALLOWED  # telemetry on, no heartbeat
        engine.post(SetManual("props_off", True))
        engine.post(RunBench(BenchOp.SET_CHANNEL, 165))
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            bench = engine.step(0).bench
            assert bench is not None
            if bench.last is not None and bench.last.outcome in FINAL:
                result = bench.last
                break
            fake_clock.advance(0.5)
            time.sleep(0.001)
    finally:
        engine.close()
    assert result is not None
    # No ground link in this test, so the file is changed and the radio is not observed.
    assert result.outcome is BenchOutcome.FILE_ONLY, result.detail
    assert result.file_value == 165
    assert [step.name for step in result.steps if step.state == "done"][:5] == [
        "read",
        "backup",
        "write",
        "check file",
        "restart",
    ]
    log = tmp_path / "data" / "actions" / "actions.jsonl"
    lines = [json.loads(line) for line in log.read_text().splitlines()]
    assert lines and all(line["demo"] is True for line in lines if "demo" in line)
