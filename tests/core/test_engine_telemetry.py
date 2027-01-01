"""Telemetry in the engine, tested against the MAVLink simulator."""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from gcspanel.clock import FakeClock, SystemClock
from gcspanel.config import Config, load_config
from gcspanel.engine import Engine, EngineSnapshot
from gcspanel.mavlink.armed import LastKnownStore
from gcspanel.mavlink.listener import Datagram, MavListener
from gcspanel.mavlink.types import ArmedState, SourceStats, TelemetrySnapshot
from gcspanel.recorder import SessionRecorder
from gcspanel.sim.mavlink_sender import MavSender, MavStep, SendDatagram, mav_scenario
from gcspanel.system.readers import SystemReaders
from gcspanel.wfb.client import ClientEvent, StatsClient

ARMED, DISARMED, UNKNOWN = ArmedState.ARMED, ArmedState.DISARMED, ArmedState.UNKNOWN
VEHICLE, RADIO, GCS = (1, 1), (3, 68), (255, 190)
DEADLINE_S = 5.0

type Observed = list[tuple[float, TelemetrySnapshot]]


class SilentClient(StatsClient):
    def __init__(self, clock: FakeClock | SystemClock) -> None:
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


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    return load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path).config


class Bench:
    """An engine on a fake clock, with its fake listener and session file."""

    def __init__(self, cfg: Config, clock: FakeClock, directory: Path) -> None:
        self.clock = clock
        self.listener = FakeListener(clock)
        self.recorder = SessionRecorder(directory, clock=clock)
        self.engine = Engine(
            cfg,
            clock=clock,
            client=SilentClient(clock),
            recorder=self.recorder,
            readers=SystemReaders(),
            listener=self.listener,
            armed_store=LastKnownStore(directory / "state" / "armed.json"),
        )

    def step(self) -> TelemetrySnapshot:
        telemetry = self.engine.step().telemetry
        assert telemetry is not None
        return telemetry

    def play(self, steps: Iterator[MavStep]) -> Observed:
        """Step the engine at each pause, before the time moves on."""
        start, observed = self.clock.monotonic(), []
        for item in steps:
            if isinstance(item, SendDatagram):
                self.listener.waiting.append(item.data)
            else:
                observed.append((self.clock.monotonic() - start, self.step()))
                self.clock.advance(item.seconds)
        return observed

    def lines(self, kind: str) -> list[dict[str, Any]]:
        entries = [json.loads(line) for line in self.recorder.path.read_bytes().splitlines()]
        return [entry["data"] for entry in entries if entry["kind"] == kind]

    def armed_events(self) -> list[object]:
        return [e["state"] for e in self.lines("event") if e["event"] == "armed_change"]


@pytest.fixture
def bench(cfg: Config, fake_clock: FakeClock, tmp_path: Path) -> Bench:
    return Bench(cfg, fake_clock, tmp_path / "data")


def source(telemetry: TelemetrySnapshot, ids: tuple[int, int]) -> SourceStats:
    (found,) = [s for s in telemetry.inspector.sources if (s.sysid, s.compid) == ids]
    return found


# Armed state


def test_unknown_before_any_heartbeat(bench: Bench) -> None:
    armed = bench.step().armed
    assert (armed.state, armed.heartbeat_age_s) == (UNKNOWN, None)
    assert armed.last_known.state is UNKNOWN
    bench.play(mav_scenario("armed", cycles=0))
    assert bench.lines("armed") == []


@pytest.mark.parametrize(("name", "state"), [("disarmed", DISARMED), ("armed", ARMED)])
def test_steady_state(bench: Bench, name: str, state: ArmedState) -> None:
    observed = bench.play(mav_scenario(name, cycles=3))
    assert {telemetry.armed.state for _, telemetry in observed} == {state}
    assert bench.lines("armed") == [{"state": state.value, "last_known": state.value}]
    assert bench.armed_events() == [state.value]


def test_a_ground_station_heartbeat_does_not_change_the_state(bench: Bench) -> None:
    # The scenario sends one from system 255, with the armed bit set.
    observed = bench.play(mav_scenario("disarmed", cycles=2))
    last = observed[-1][1]
    assert source(last, GCS).role == "other" and source(last, GCS).received == 1
    assert {telemetry.armed.state for _, telemetry in observed} == {DISARMED}


def test_both_transitions_are_followed_within_one_heartbeat(bench: Bench) -> None:
    observed = bench.play(mav_scenario("arm_disarm", cycles=15))
    for t, telemetry in observed:
        assert telemetry.armed.state is (ARMED if 5 <= t < 10 else DISARMED), t
    states = ["DISARMED", "ARMED", "DISARMED"]
    assert [line["state"] for line in bench.lines("armed")] == states
    assert bench.armed_events() == states


def test_silence_gives_unknown_after_the_timeout_and_not_before(bench: Bench) -> None:
    # The last heartbeat is at 2 s.
    observed = bench.play(mav_scenario("silent", cycles=9))
    for t, telemetry in observed:
        assert telemetry.armed.state is (DISARMED if t <= 7 else UNKNOWN), t
    assert observed[-1][1].armed.last_known.state is DISARMED
    assert observed[-1][1].inspector.radio is not None
    assert bench.lines("armed") == [
        {"state": "DISARMED", "last_known": "DISARMED"},
        {"state": "UNKNOWN", "last_known": "DISARMED"},
    ]
    assert bench.armed_events() == ["DISARMED", "UNKNOWN"]


def test_a_timeout_that_ends_within_one_step_is_logged(bench: Bench) -> None:
    bench.play(mav_scenario("armed", cycles=1))
    bench.clock.advance(6)
    bench.play(mav_scenario("armed", cycles=1))
    assert [line["state"] for line in bench.lines("armed")] == ["ARMED", "UNKNOWN", "ARMED"]


def test_restart_does_not_restore_a_state_as_current(
    bench: Bench, cfg: Config, tmp_path: Path
) -> None:
    bench.play(mav_scenario("armed", cycles=1))
    bench.engine.close()
    armed = Bench(cfg, bench.clock, tmp_path / "data").step().armed
    assert (armed.state, armed.last_known.state) == (UNKNOWN, ARMED)
    assert armed.last_known_age_s == pytest.approx(1.0)


# Inspector


def test_the_radio_is_a_separate_source(bench: Bench) -> None:
    last = bench.play(mav_scenario("radio", cycles=4))[-1][1]
    vehicle, radio = source(last, VEHICLE), source(last, RADIO)
    assert (vehicle.role, vehicle.received, vehicle.gap_events) == ("vehicle", 36, 0)
    assert (radio.role, radio.received, radio.gap_events) == ("radio", 4, 0)
    assert last.inspector.radio is not None and last.inspector.radio.link_lost


def test_gaps(bench: Bench) -> None:
    vehicle = source(bench.play(mav_scenario("gaps", cycles=5))[-1][1], VEHICLE)
    assert (vehicle.gap_events, vehicle.gap_messages) == (4, 12)


def test_three_messages_in_each_datagram(bench: Bench) -> None:
    last = bench.play(mav_scenario("multiframe", cycles=2))[-1][1]
    assert (last.datagrams, source(last, VEHICLE).received) == (6, 18)


# Session log


@pytest.mark.parametrize("keep", [False, True])
def test_positions_are_logged_only_on_request(
    cfg: Config, fake_clock: FakeClock, tmp_path: Path, keep: bool
) -> None:
    cfg = replace(cfg, mavlink=replace(cfg.mavlink, log_position=keep))
    bench = Bench(cfg, fake_clock, tmp_path / "data")
    last = bench.play(mav_scenario("armed", cycles=2))[-1][1]
    bench.engine.close()
    lines = bench.lines("mavlink")
    assert len(lines) == 18
    positions = [line["fields"] for line in lines if line["name"] == "GLOBAL_POSITION_INT"]
    assert len(positions) == 8
    for fields in positions:
        for name in ("lat", "lon", "alt", "relative_alt"):
            assert type(fields[name]) is int if keep else fields[name] == "int"
        assert fields["vx"] == 0
    # The display is not affected.
    (row,) = [r for r in last.inspector.rows if r.name == "GLOBAL_POSITION_INT"]
    assert type(row.fields["lat"]) is int


def test_traffic_is_not_logged_when_that_is_off(
    cfg: Config, fake_clock: FakeClock, tmp_path: Path
) -> None:
    cfg = replace(cfg, mavlink=replace(cfg.mavlink, log_traffic=False))
    bench = Bench(cfg, fake_clock, tmp_path / "data")
    bench.play(mav_scenario("armed", cycles=1))
    bench.engine.close()
    assert bench.lines("mavlink") == []
    assert [line["state"] for line in bench.lines("armed")] == ["ARMED"]


def test_waiting_lines_reach_the_disk_within_a_second_without_new_traffic(bench: Bench) -> None:
    bench.play(mav_scenario("armed", cycles=1))
    bench.step()
    assert len(bench.lines("mavlink")) == 9


# Listener


def test_a_bind_failure_does_not_disturb_the_link(
    cfg: Config, fake_clock: FakeClock, tmp_path: Path
) -> None:
    def make(listener: MavListener | None) -> Engine:
        client = SilentClient(fake_clock)
        return Engine(
            cfg,
            clock=fake_clock,
            client=client,
            recorder=None,
            readers=SystemReaders(),
            listener=listener,
        )

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        engine = make(MavListener("127.0.0.1", port, clock=fake_clock))
        snapshot = engine.step()
        engine.close()
    assert snapshot.telemetry is not None
    assert not snapshot.telemetry.listener_ok
    assert str(port) in snapshot.telemetry.listener_detail
    assert snapshot.telemetry.armed.state is UNKNOWN
    assert snapshot.link == make(None).step().link


def test_over_loopback(cfg: Config) -> None:
    clock = SystemClock()
    listener = MavListener("127.0.0.1", 0, clock=clock)
    engine = Engine(
        cfg,
        clock=clock,
        client=SilentClient(clock),
        recorder=None,
        readers=SystemReaders(),
        listener=listener,
    )

    def step_until(done: Callable[[EngineSnapshot], bool]) -> None:
        deadline = time.monotonic() + DEADLINE_S
        while not done(engine.step()):
            assert time.monotonic() < deadline, "the expected snapshot did not arrive in time"
            time.sleep(0.001)

    def is_in(state: ArmedState) -> Callable[[EngineSnapshot], bool]:
        return lambda s: s.telemetry is not None and s.telemetry.armed.state is state

    sender = MavSender(listener.port, mav_scenario("arm_disarm", cycles=15), speed=20.0)
    thread = threading.Thread(target=sender.run)
    thread.start()
    try:
        for state in (DISARMED, ARMED, DISARMED):
            step_until(is_in(state))
    finally:
        thread.join()
        engine.close()
    assert not listener.ok
