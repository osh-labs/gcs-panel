from __future__ import annotations

import json
import platform
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from gcspanel.clock import FakeClock, SystemClock
from gcspanel.config import Config, load_config
from gcspanel.engine import (
    Engine,
    EngineSnapshot,
    Mark,
    SetManual,
    SetNote,
    SetPreflightActive,
    build_engine,
)
from gcspanel.sim.scenarios import scenario
from gcspanel.sim.wfb_server import SimServer
from gcspanel.system.checks import Status
from gcspanel.system.readers import CommandResult
from gcspanel.wfb.client import ClientEvent, StatsClient

DEADLINE_S = 5.0
HOST = "test-host-name"


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    cfg = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path).config
    # These tests cover the link only, and must not hold the default MAVLink port.
    mavlink = replace(cfg.mavlink, enabled=False)
    return replace(cfg, paths=replace(cfg.paths, data_dir=str(tmp_path / "data")), mavlink=mavlink)


@pytest.fixture(autouse=True)
def host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(platform, "node", lambda: HOST)


class SilentClient(StatsClient):
    def __init__(self, clock: FakeClock) -> None:
        super().__init__("127.0.0.1", 18103, clock=clock)

    def poll(self, timeout_s: float = 0.1) -> list[ClientEvent]:
        return []


class GatedReaders:
    """Nothing can be read. While `gate` is clear, a run stops at its first check."""

    def __init__(self) -> None:
        self.gate = threading.Event()
        self.gate.set()
        self.entered = threading.Event()
        self.runs = 0
        self.error: Exception | None = None

    def kernel_release(self) -> str | None:
        self.runs += 1
        self.entered.set()
        assert self.gate.wait(DEADLINE_S)
        if self.error is not None:
            raise self.error
        return "1.2.3-test"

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


@pytest.fixture
def readers() -> Iterator[GatedReaders]:
    readers = GatedReaders()
    yield readers
    readers.gate.set()


@pytest.fixture
def engine(cfg: Config, fake_clock: FakeClock, readers: GatedReaders) -> Engine:
    client = SilentClient(fake_clock)
    return Engine(cfg, clock=fake_clock, client=client, recorder=None, readers=readers)


def step_until(engine: Engine, done: Callable[[EngineSnapshot], bool]) -> EngineSnapshot:
    deadline = time.monotonic() + DEADLINE_S
    while time.monotonic() < deadline:
        snapshot = engine.step(0.01)
        if done(snapshot):
            return snapshot
        time.sleep(0.001)
    raise AssertionError("the expected snapshot did not arrive in time")


def ran_at(snapshot: EngineSnapshot) -> float | None:
    return snapshot.preflight[0].result.ran_mono if snapshot.preflight else None


# Preflight scheduling


def test_no_preflight_run_while_inactive(
    engine: Engine, fake_clock: FakeClock, readers: GatedReaders
) -> None:
    for _ in range(5):
        fake_clock.advance(2.0)
        engine.step()
    assert readers.runs == 0


def test_preflight_runs_at_the_interval_until_deactivated(
    engine: Engine, fake_clock: FakeClock, readers: GatedReaders
) -> None:
    engine.post(SetPreflightActive(True))
    start = fake_clock.monotonic()
    step_until(engine, lambda s: ran_at(s) == start)
    fake_clock.advance(1.9)
    engine.step()
    assert readers.runs == 1
    fake_clock.advance(0.1)
    step_until(engine, lambda s: ran_at(s) == start + 2.0)
    assert readers.runs == 2

    engine.post(SetPreflightActive(False))
    fake_clock.advance(3.0)
    snapshot = engine.step()
    assert [view.stale for view in snapshot.preflight] == [False] * 12
    fake_clock.advance(0.1)
    snapshot = engine.step()
    assert [view.stale for view in snapshot.preflight] == [True] * 12
    assert snapshot.preflight[0].age_s == pytest.approx(3.1)
    assert readers.runs == 2


def test_a_slow_run_does_not_block_steps_or_overlap(
    engine: Engine, fake_clock: FakeClock, readers: GatedReaders
) -> None:
    readers.gate.clear()
    engine.post(SetPreflightActive(True))
    engine.step()
    assert readers.entered.wait(DEADLINE_S)
    started = time.monotonic()
    for _ in range(10):
        fake_clock.advance(1.0)
        assert engine.step().preflight == ()
    assert time.monotonic() - started < 1.0
    assert readers.runs == 1
    engine.post(SetPreflightActive(False))
    readers.gate.set()
    snapshot = step_until(engine, lambda s: bool(s.preflight))
    assert snapshot.preflight[0].stale  # its value was read 10 s ago


def test_preflight_continues_after_a_failed_run(
    engine: Engine, fake_clock: FakeClock, readers: GatedReaders, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(threading, "excepthook", lambda args: None)
    readers.error = RuntimeError("test")
    engine.post(SetPreflightActive(True))
    engine.step()
    assert readers.entered.wait(DEADLINE_S)
    fake_clock.advance(2.0)
    step_until(engine, lambda s: readers.runs >= 2)
    readers.error = None
    fake_clock.advance(2.0)
    step_until(engine, lambda s: bool(s.preflight))


# Over loopback, against the simulator


def connected_engine(cfg: Config, server: SimServer) -> Engine:
    clock = SystemClock()
    client = StatsClient("127.0.0.1", server.port, clock=clock)
    return Engine(cfg, clock=clock, client=client, recorder=None, readers=GatedReaders())


@pytest.mark.parametrize(
    ("name", "state"),
    [
        ("clean", "OK"),
        ("fec", "FEC ACTIVE"),
        ("loss", "LOSS"),
        ("nosignal", "NO SIGNAL"),
        ("malformed", "OK"),
    ],
)
def test_scenario_reaches_its_state(cfg: Config, name: str, state: str) -> None:
    server = SimServer(0, scenario(name, interval_s=0.05))
    server.start()
    engine = connected_engine(cfg, server)
    try:
        snapshot = step_until(
            engine, lambda s: s.link.primary is not None and s.link.primary.state == state
        )
        assert snapshot.link.wfb_version == "26.11"
        if name == "malformed":
            step_until(engine, lambda s: s.link.parse_errors >= 3)
    finally:
        engine.close()
        server.stop()


def test_service_restart(cfg: Config) -> None:
    server = SimServer(0, scenario("restart", interval_s=0.1))
    server.start()
    engine = connected_engine(cfg, server)

    def is_ok(snapshot: EngineSnapshot) -> bool:
        primary = snapshot.link.primary
        return primary is not None and primary.state == "OK" and primary.age_s is not None

    try:
        step_until(engine, is_ok)
        down = step_until(engine, lambda s: not s.link.connected)
        assert down.link.primary is not None and down.link.primary.state == "DISCONNECTED"
        lost_at = down.link.t_mono

        def has_new_record(snapshot: EngineSnapshot) -> bool:
            # The age of the primary stream itself: the others may report first.
            primary = snapshot.link.primary
            if primary is None or primary.age_s is None:
                return False
            return primary.state == "OK" and snapshot.link.t_mono - primary.age_s > lost_at

        back = step_until(engine, has_new_record)
        assert back.link.t_mono - lost_at < 5.0
        for name in ("loss_before", "loss_after", "fec_rec", "bitrate"):
            values = back.link.plots.series[name][1]
            assert None in values
            assert all(value >= 0 for value in values if value is not None)
    finally:
        engine.close()
        server.stop()


# Recording


def test_session_file(cfg: Config, tmp_path: Path) -> None:
    server = SimServer(0, scenario("clean", interval_s=0.05))
    server.start()
    cfg = replace(cfg, wfb=replace(cfg.wfb, port=server.port))
    engine = build_engine(cfg)
    try:
        snapshot = step_until(engine, lambda s: len(s.link.streams) == 5)
        assert snapshot.host == HOST
        assert snapshot.link.recording
        engine.post(Mark())
        engine.post(SetNote(1, "flicker"))
        engine.post(SetManual("antennas", True))
        engine.post(SetManual("antennas", True))  # no change, not logged again
        engine.step(0.01)
        engine.post(Mark())  # still queued when the engine closes
    finally:
        engine.close()
        engine.close()
        server.stop()

    assert snapshot.link.rec_file is not None
    text = (tmp_path / "data" / "sessions" / snapshot.link.rec_file).read_text(encoding="utf-8")
    entries = [json.loads(line) for line in text.splitlines()]
    data: dict[str, list[dict[str, object]]] = {}
    for entry in entries:
        data.setdefault(entry["kind"], []).append(entry["data"])
    assert [item["event"] for item in data["event"]] == [
        "session_start",
        "connected",
        "session_end",
    ]
    assert entries[0]["kind"] == "event" and entries[-1]["data"] == {"event": "session_end"}
    assert data["settings"][0]["wlans"] == "list"
    assert "xxxx" not in text  # the padding value, which is not on the allowlist
    assert {item["id"] for item in data["rx"]} == {"video rx", "mavlink rx", "tunnel rx"}
    assert {item["id"] for item in data["tx"]} == {"mavlink tx", "tunnel tx"}
    assert data["marker"] == [
        {"number": 1, "note": None},
        {"number": 1, "note": "flicker"},
        {"number": 2, "note": None},
    ]
    assert data["check"] == [{"id": "antennas", "value": True}]
    assert HOST not in text


def test_build_engine_without_recording(cfg: Config, tmp_path: Path) -> None:
    engine = build_engine(cfg, clock=FakeClock(), record=False)
    engine.close()
    assert (tmp_path / "data").is_dir()
    assert not (tmp_path / "data" / "sessions").exists()


def test_feed_checks_are_unknown_without_a_connection(engine: Engine) -> None:
    engine.post(SetPreflightActive(True))
    snapshot = step_until(engine, lambda s: bool(s.preflight))
    status = {view.result.check_id: view.result.status for view in snapshot.preflight}
    assert status["stats_api"] is status["wfb_version"] is Status.UNKNOWN
