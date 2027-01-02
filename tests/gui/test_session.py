from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from gcspanel.airunit.types import BenchOp
from gcspanel.clock import FakeClock
from gcspanel.config import Config, load_config
from gcspanel.control.types import Action
from gcspanel.engine import (
    Command,
    Engine,
    EngineSnapshot,
    LaunchApp,
    Mark,
    RunBench,
    RunControl,
    SetBenchActive,
    SetControlsActive,
    SetManual,
    SetNote,
    SetPreflightActive,
    SetWindow,
    StartRun,
    StopRun,
)
from gcspanel.recorder import ExportResult, SessionRecorder
from gcspanel.system.readers import SystemReaders
from gcspanel.wfb.client import ClientEvent, StatsClient
from gcspanel_app.session import Session


class SilentClient(StatsClient):
    def poll(self, timeout_s: float = 0.1) -> list[ClientEvent]:
        return []


class FakeEngine(Engine):
    """A real engine without a connection, with a set step duration."""

    def __init__(self, cfg: Config, clock: FakeClock, recorder: SessionRecorder | None) -> None:
        super().__init__(
            cfg,
            clock=clock,
            client=SilentClient("127.0.0.1", 18103, clock=clock),
            recorder=recorder,
            readers=SystemReaders(timeout_s=1.0),
        )
        self.step_s = 0.0
        self.error: Exception | None = None
        self.in_step = threading.Event()
        self.posted: list[Command] = []
        self.steps = 0
        self.closes = 0
        self.threads: set[int] = set()

    def post(self, command: Command) -> None:
        self.posted.append(command)

    def step(self, timeout_s: float = 0.1) -> EngineSnapshot:
        self.threads.add(threading.get_ident())
        self.in_step.set()
        time.sleep(self.step_s)
        self.in_step.clear()
        if self.error is not None:
            raise self.error
        self.steps += 1
        return super().step(timeout_s)

    def close(self) -> None:
        self.threads.add(threading.get_ident())
        self.closes += 1
        super().close()


type MakeSession = Callable[[FakeEngine, bool], Session]


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    cfg = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path).config
    return replace(cfg, paths=replace(cfg.paths, data_dir=str(tmp_path)))


@pytest.fixture
def engine(cfg: Config, fake_clock: FakeClock, tmp_path: Path) -> FakeEngine:
    return FakeEngine(cfg, fake_clock, SessionRecorder(tmp_path, clock=fake_clock))


@pytest.fixture
def make(qtbot: QtBot, cfg: Config) -> Iterator[MakeSession]:
    made: list[Session] = []

    def build(engine: FakeEngine, threaded: bool) -> Session:
        made.append(Session(engine, cfg, threaded=threaded))
        return made[-1]

    yield build
    for session in made:
        session.stop()


def test_pump_emits_one_snapshot(engine: FakeEngine, make: MakeSession) -> None:
    session = make(engine, False)
    received: list[object] = []
    session.snapshot.connect(received.append)
    session.start()
    assert received == []
    session.pump()
    assert len(received) == 1 and isinstance(received[0], EngineSnapshot)
    session.stop()
    session.stop()
    session.pump()
    assert len(received) == 1 and engine.closes == 1


def test_methods_post_commands(engine: FakeEngine, make: MakeSession) -> None:
    session = make(engine, False)
    session.mark()
    session.set_note(1, "freeze")
    session.set_window(15)
    session.set_preflight_active(True)
    session.set_manual("antennas", True)
    assert engine.posted == [
        Mark(),
        SetNote(1, "freeze"),
        SetWindow(15),
        SetPreflightActive(True),
        SetManual("antennas", True),
    ]


def test_control_methods_post_commands(engine: FakeEngine, make: MakeSession) -> None:
    session = make(engine, False)
    session.run_control("link-restart", -1, False)
    session.run_control("set-power", 2, False)
    session.run_control("reload-driver", -1, True)
    session.set_controls_active(True)
    session.set_controls_active(False)
    session.launch_app("qgc")
    assert engine.posted == [
        RunControl(Action.LINK_RESTART, None, False),
        RunControl(Action.SET_POWER, 2, False),
        RunControl(Action.RELOAD_DRIVER, None, True),
        SetControlsActive(True),
        SetControlsActive(False),
        LaunchApp("qgc"),
    ]


@pytest.mark.parametrize("text", ["", "LINK-START", "reboot", "link-start "])
def test_an_unknown_action_posts_nothing(engine: FakeEngine, make: MakeSession, text: str) -> None:
    session = make(engine, False)
    session.run_control(text, -1, False)
    assert engine.posted == []


def test_bench_methods_post_commands(engine: FakeEngine, make: MakeSession) -> None:
    session = make(engine, False)
    session.bench_read()
    session.bench_change("set-power", 20)
    session.bench_change("set-channel", 165)
    session.bench_restore()
    session.set_bench_active(True)
    session.set_bench_active(False)
    session.set_manual("props_off", True)
    assert engine.posted == [
        RunBench(BenchOp.READ),
        RunBench(BenchOp.SET_POWER, 20),
        RunBench(BenchOp.SET_CHANNEL, 165),
        RunBench(BenchOp.RESTORE),
        SetBenchActive(True),
        SetBenchActive(False),
        SetManual("props_off", True),
    ]


def test_thermal_methods_post_commands(engine: FakeEngine, make: MakeSession) -> None:
    session = make(engine, False)
    session.start_run()
    session.stop_run()
    assert engine.posted == [StartRun(), StopRun()]


@pytest.mark.parametrize("text", ["", "SET-POWER", "set-power ", "reboot", "read", "restore"])
def test_an_unknown_bench_change_posts_nothing(
    engine: FakeEngine, make: MakeSession, text: str
) -> None:
    session = make(engine, False)
    session.bench_change(text, 1)
    assert engine.posted == []


def test_threaded_snapshots_arrive_on_the_gui_thread(
    engine: FakeEngine, make: MakeSession, qtbot: QtBot
) -> None:
    engine.step_s = 0.01
    session = make(engine, True)
    threads: list[int] = []
    # A plain function, which Qt would call in the emitting thread.
    session.snapshot.connect(lambda _: threads.append(threading.get_ident()))
    session.start()
    qtbot.waitUntil(lambda: len(threads) >= 3)
    session.stop()
    steps, delivered = engine.steps, len(threads)
    session.stop()
    qtbot.wait(50)

    assert set(threads) == {threading.get_ident()}
    # The worker ended: no more steps, and nothing is delivered after `stop`.
    assert (engine.steps, len(threads), engine.closes) == (steps, delivered, 1)
    # The engine is used and closed from one thread, which is not this one.
    assert len(engine.threads) == 1 and threading.get_ident() not in engine.threads


def test_only_the_newest_undelivered_snapshot_is_kept(
    engine: FakeEngine, make: MakeSession, qtbot: QtBot
) -> None:
    engine.step_s = 0.01
    session = make(engine, True)
    seqs: list[int] = []
    session.snapshot.connect(lambda snap: seqs.append(snap.link.seq))
    session.start()
    deadline = time.monotonic() + 5
    while engine.steps < 5 and time.monotonic() < deadline:
        time.sleep(0.005)  # the event loop does not run
    qtbot.waitUntil(lambda: bool(seqs))
    assert seqs[0] >= 4


def test_a_blocked_step_does_not_delay_the_gui(engine: FakeEngine, make: MakeSession) -> None:
    engine.step_s = 0.15
    session = make(engine, True)
    session.start()
    assert engine.in_step.wait(5)
    start = time.monotonic()
    session.mark()
    session.sessions()
    assert time.monotonic() - start < 0.1
    assert engine.posted == [Mark()]


def test_stop_does_not_wait_for_a_step_that_hangs(engine: FakeEngine, make: MakeSession) -> None:
    engine.step_s = 2.5
    session = make(engine, True)
    session.start()
    assert engine.in_step.wait(5)
    start = time.monotonic()
    session.stop()
    assert time.monotonic() - start < 2.0


def test_stop_without_start_closes_the_engine(engine: FakeEngine, make: MakeSession) -> None:
    session = make(engine, True)
    session.stop()
    session.start()
    assert (engine.closes, engine.steps) == (1, 0)


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_an_engine_error_is_reported(engine: FakeEngine, make: MakeSession, qtbot: QtBot) -> None:
    engine.error = KeyError("x")
    session = make(engine, True)
    with qtbot.waitSignal(session.failed) as signal:
        session.start()
    assert signal.args == ["KeyError"]
    session.stop()
    assert engine.closes == 1


@pytest.mark.parametrize("threaded", [False, True])
def test_export(
    engine: FakeEngine, make: MakeSession, qtbot: QtBot, tmp_path: Path, threaded: bool
) -> None:
    engine.step_s = 0.01
    session = make(engine, threaded)
    with qtbot.waitSignal(session.snapshot):
        session.start()
        if not threaded:
            session.pump()
    qtbot.waitUntil(lambda: len(session.sessions()) == 1)
    current = session.sessions()[0].path

    threads: list[int] = []
    session.exportFinished.connect(lambda _: threads.append(threading.get_ident()))

    def export(path: Path | None) -> object:
        with qtbot.waitSignal(session.exportFinished) as signal:
            session.request_export(path)
            if not threaded:
                session.pump()
        assert signal.args is not None
        return signal.args[0]

    out = tmp_path / "exports" / f"{current.stem}.csv"
    for path in (None, current):
        result = export(path)
        assert isinstance(result, ExportResult)
        assert (result.out_path, result.rows) == (out, 1)  # the session_start event
        assert "session_start" in out.read_text()
        out.unlink()

    error = export(tmp_path / "sessions" / "missing.jsonl")
    assert isinstance(error, str)
    assert error.startswith("Export failed") and str(tmp_path) not in error
    assert list((tmp_path / "exports").iterdir()) == []
    assert set(threads) == {threading.get_ident()}


def test_export_without_a_recording(
    cfg: Config, fake_clock: FakeClock, make: MakeSession, qtbot: QtBot
) -> None:
    session = make(FakeEngine(cfg, fake_clock, None), False)
    results: list[object] = []
    session.exportFinished.connect(results.append)
    session.request_export(None)
    session.pump()
    assert results == ["Export failed: this session is not recorded"]
