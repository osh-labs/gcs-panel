"""Telemetry through the window, with a real engine and a fake clock. Tested against simulator."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from itertools import chain
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPushButton
from pytestqt.qtbot import QtBot

from gcspanel.clock import FakeClock
from gcspanel.config import data_dir, load_config
from gcspanel.engine import Engine, EngineSnapshot
from gcspanel.mavlink.armed import LastKnownStore
from gcspanel.mavlink.listener import Datagram, MavListener
from gcspanel.mavlink.types import TelemetrySnapshot
from gcspanel.recorder import SessionRecorder
from gcspanel.sim.mavlink_sender import MavStep, Pause, SendDatagram, mav_scenario
from gcspanel.sim.scenarios import Step, Wait, scenario
from gcspanel.sim.wfb_server import SimServer
from gcspanel.system.readers import SystemReaders
from gcspanel.wfb.client import StatsClient
from gcspanel_app.app import build_window
from gcspanel_app.pages.telemetry import ROWS_PER_PAGE, TelemetryPage
from gcspanel_app.session import Session
from gcspanel_app.shell import MainWindow

GATE_POLL_S = 0.05
MAX_PUMPS = 100
MESSAGES = 10_000
MESSAGES_PER_CYCLE = 9
TYPES_PER_SOURCE = 3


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


class Panel:
    """The panel, a fake MAVLink listener, and a WFB simulator that sends one interval per call."""

    def __init__(self, qtbot: QtBot, tmp_path: Path) -> None:
        self.clock = FakeClock()
        self.listener = FakeListener(self.clock)
        self._gate = threading.Semaphore(0)
        self._ending = threading.Event()
        self.server = SimServer(0, self._link_steps(), sleep=lambda _seconds: None)
        self.server.start()
        loaded = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path)
        self.config = replace(
            loaded.config,
            wfb=replace(loaded.config.wfb, port=self.server.port),
            paths=replace(loaded.config.paths, data_dir=str(tmp_path / "data")),
            # Each pump is checked at once; pacing has its own tests (plan gui-cpu S2).
            ui=replace(loaded.config.ui, render_interval_ms=0),
        )
        directory = data_dir(self.config)
        directory.mkdir()
        engine = Engine(
            self.config,
            clock=self.clock,
            client=StatsClient(self.config.wfb.host, self.server.port, clock=self.clock),
            recorder=SessionRecorder(directory, clock=self.clock),
            readers=SystemReaders(),
            listener=self.listener,
            armed_store=LastKnownStore(directory / "state" / "armed.json"),
        )
        self.session = Session(engine, self.config, threaded=False)
        self.window: MainWindow = build_window(replace(loaded, config=self.config), self.session)
        qtbot.addWidget(self.window)
        self.snaps: list[EngineSnapshot] = []
        self.session.snapshot.connect(self.snaps.append)
        self.window.show()
        (self.page,) = self.window.findChildren(TelemetryPage)
        self.window.stack.setCurrentWidget(self.page)

    def _link_steps(self) -> Iterator[Step]:
        if not self._wait_for_gate():
            return
        elapsed = 0.0
        for step in scenario("clean"):
            yield step
            if isinstance(step, Wait):
                elapsed += step.seconds
                interval_ends = abs(elapsed - round(elapsed)) < 1e-6  # an interval is one second
                if interval_ends and not self._wait_for_gate():
                    return

    def _wait_for_gate(self) -> bool:
        while not self._gate.acquire(timeout=GATE_POLL_S):
            if self._ending.is_set():
                return False
        return True

    def stop_server(self) -> None:
        self._ending.set()
        self.server.stop()

    def close(self) -> None:
        self.stop_server()
        self.session.stop()

    def pump(self) -> TelemetrySnapshot:
        self.session.pump()
        telemetry = self.snaps[-1].telemetry
        assert telemetry is not None
        return telemetry

    def pump_until(self, done: Callable[[EngineSnapshot], bool], *, advance_s: float = 0.0) -> None:
        for _ in range(MAX_PUMPS):
            self.pump()
            if done(self.snaps[-1]):
                return
            self.clock.advance(advance_s)
        raise AssertionError(f"not reached; the shown states are {self.shown()}")

    def connect(self) -> None:
        # The settings line shows that the simulator has accepted the connection.
        self.pump_until(
            lambda snap: snap.link.connected and snap.link.channel is not None, advance_s=0.5
        )

    def play_link(self) -> None:
        """Let the WFB simulator send one interval, and take it in."""
        started = self.clock.monotonic()
        self._gate.release()
        # `tunnel tx` comes last in an interval.
        self.pump_until(
            lambda snap: any(
                view.stream_id == "tunnel tx"
                and view.age_s is not None
                and snap.link.t_mono - view.age_s >= started
                for view in snap.link.streams
            )
        )

    def play(
        self, steps: Iterable[MavStep], *, link: bool = True
    ) -> Iterator[tuple[float, tuple[str, str, str]]]:
        """Yield the shown states at each full second. The time moves on after that."""
        elapsed = 0.0
        for step in steps:
            if isinstance(step, SendDatagram):
                self.listener.waiting.append(step.data)
                continue
            if elapsed.is_integer():
                if link:
                    self.play_link()
                else:
                    self.pump()
                yield elapsed, self.shown()
            self.clock.advance(step.seconds)
            elapsed += step.seconds

    def shown(self) -> tuple[str, str, str]:
        """The link badge, and the armed badges of the strip and of the page."""
        strip = self.window.strip
        assert strip.armed_badge is not None
        return (
            strip.badge.state_text(),
            strip.armed_badge.state_text(),
            self.page._armed.state_text(),
        )

    def page_text(self) -> str:
        return "\n".join(w.text() for w in self.page.findChildren(QLabel) if w.isVisible())

    def click(self, text: str) -> None:
        (button,) = [b for b in self.page.findChildren(QPushButton) if b.text() == text]
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)


@pytest.fixture
def panel(qtbot: QtBot, tmp_path: Path) -> Iterator[Panel]:
    made = Panel(qtbot, tmp_path)
    yield made
    made.close()


def test_armed_state_is_followed_and_the_link_badge_stays(panel: Panel) -> None:
    panel.connect()
    assert panel.shown()[1:] == ("UNKNOWN", "UNKNOWN")
    assert "last heartbeat: never seen" in panel.page_text()

    # 5 s disarmed, 5 s armed, 5 s disarmed, then silence. The last heartbeat is at 14 s.
    steps = chain(mav_scenario("arm_disarm", cycles=15), [Pause(1.0)] * 7)
    seen = []
    for t, shown in panel.play(steps):
        armed = "UNKNOWN" if t > 19 else "ARMED" if 5 <= t < 10 else "DISARMED"
        assert shown == ("OK", armed, armed), t
        seen.append(armed)
    assert len(seen) == 22 and seen[-1] == "UNKNOWN"
    assert "last heartbeat: DISARMED, 7.0 s ago" in panel.page_text()


def test_the_link_badge_is_not_covered_up_by_telemetry(panel: Panel) -> None:
    panel.connect()
    panel.play_link()
    panel.stop_server()
    panel.pump_until(lambda snap: not snap.link.connected)
    steps = chain(mav_scenario("armed", cycles=1), [Pause(1.0)] * 6)
    shown = [states for _, states in panel.play(steps, link=False)]
    assert shown[0] == ("DISCONNECTED", "ARMED", "ARMED")
    assert shown[-1] == ("DISCONNECTED", "UNKNOWN", "UNKNOWN")
    assert {states[0] for states in shown} == {"DISCONNECTED"}


def test_the_injected_radio_source_is_a_separate_block(panel: Panel) -> None:
    for _ in panel.play(mav_scenario("radio", cycles=4), link=False):
        pass
    panel.pump()
    page = panel.page
    assert page._vehicle_id.full_text == "1/1"
    assert page._vehicle_stats.full_text == "received 36, MAVLink gaps: 0 events, 0 messages"
    assert page._source_title.full_text == "no other MAVLink source"
    assert "3/68" not in page._source_stats.full_text
    assert page._radio_title.full_text.startswith("3/68")
    assert "received 4" in page._radio_stats.full_text
    assert page._lost.text() == "YES"


def test_buffers_are_bounded(panel: Panel) -> None:
    limits = panel.config.mavlink
    cycles = -(-MESSAGES // MESSAGES_PER_CYCLE)
    # Every cycle comes from another source, so that there are more rows than the limit.
    assert cycles * TYPES_PER_SOURCE > limits.max_rows
    for index in range(cycles):
        vehicle = (1 + index // 200, 1 + index % 200)
        for step in mav_scenario("armed", vehicle=vehicle, cycles=1):
            if isinstance(step, SendDatagram):
                panel.listener.waiting.append(step.data)
        if index % 100 == 0:
            panel.pump()
            panel.clock.advance(0.1)
    telemetry = panel.pump()

    assert telemetry.datagrams == cycles * MESSAGES_PER_CYCLE >= MESSAGES
    assert len(telemetry.inspector.rows) == limits.max_rows
    assert len(telemetry.inspector.log) == limits.log_ring
    dropped = cycles * TYPES_PER_SOURCE - limits.max_rows
    assert f"Message types: {limits.max_rows}, {dropped} more not shown" in panel.page_text()
    panel.click("LOG")
    assert f"Log, newest first: {limits.log_ring} messages" in panel.page_text()
    assert len(panel.page._rows) == ROWS_PER_PAGE
