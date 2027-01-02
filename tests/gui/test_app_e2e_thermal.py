"""The Thermal page through the window, with a real engine, a fake clock, and a simulated
temperature page on loopback. Tested against simulator."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from pytestqt.qtbot import QtBot

from gcspanel.clock import FakeClock
from gcspanel.config import data_dir, load_config
from gcspanel.engine import Engine, EngineSnapshot
from gcspanel.mavlink.armed import LastKnownStore
from gcspanel.mavlink.listener import Datagram, MavListener
from gcspanel.recorder import SessionRecorder
from gcspanel.sim.mavlink_sender import DROPOUT_FROM_CYCLE, MavStep, SendDatagram, mav_scenario
from gcspanel.sim.scenarios import Step, Wait, scenario
from gcspanel.sim.temperature_page import TemperaturePageServer, page_body
from gcspanel.sim.wfb_server import SimServer
from gcspanel.system.readers import SystemReaders
from gcspanel.thermal.page import TemperaturePage
from gcspanel.thermal.runlog import list_runs, load_run
from gcspanel.wfb.client import StatsClient
from gcspanel_app.app import build_window, show_page
from gcspanel_app.pages.thermal import DROPOUT_TEXT, START_TEXT, STOP_TEXT, ThermalPage
from gcspanel_app.session import Session
from gcspanel_app.shell import MainWindow

GATE_POLL_S = 0.05
PUMP_DEADLINE_S = 10.0  # wall-clock limit of pump_until, so that a slow runner is not a failure
PUMP_PAUSE_S = 0.01  # lets the simulator thread run between pumps
PAGE_SOC_C = 50
PAGE_RADIO_C = 43
PAGE_SOC_TEXT = "50.0 °C"
PAGE_RADIO_TEXT = "43.0 °C"

# `thermal_dropout`: cycles 60 to 65 carry traffic, 66 to 69 are silent, 70 to 75 carry traffic.
SILENT_FROM = DROPOUT_FROM_CYCLE + 6
DROPOUT_SHOWN_AT = SILENT_FROM + 3  # the last heartbeat is more than 2.5 s old
PAGE_STOP_AT = SILENT_FROM + 4  # traffic is back
MAVLINK_SOURCE_AT = SILENT_FROM + 9  # page values older than 3 s are gone; traffic still flows
CYCLES = MAVLINK_SOURCE_AT + 1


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
    """The panel with a fake MAVLink listener, a gated WFB simulator, and a simulated page."""

    def __init__(self, qtbot: QtBot, tmp_path: Path) -> None:
        self.clock = FakeClock()
        self.listener = FakeListener(self.clock)
        self._gate = threading.Semaphore(0)
        self._ending = threading.Event()
        self.server = SimServer(0, self._link_steps(), sleep=lambda _seconds: None)
        self.server.start()
        self.page_server = TemperaturePageServer(0, lambda: page_body(PAGE_SOC_C, PAGE_RADIO_C))
        self.page_server.start()
        loaded = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path)
        self.config = replace(
            loaded.config,
            wfb=replace(loaded.config.wfb, port=self.server.port),
            paths=replace(loaded.config.paths, data_dir=str(tmp_path / "data")),
            # Each pump is checked at once.
            ui=replace(loaded.config.ui, render_interval_ms=0),
        )
        thermal = self.config.thermal
        directory = data_dir(self.config)
        directory.mkdir()
        self.run_dir = directory / "thermal"
        temperature_page = TemperaturePage(
            self.page_server.url,
            clock=self.clock,
            interval_s=thermal.page_interval_s,
            timeout_s=thermal.page_timeout_s,
            threaded=False,
        )
        engine = Engine(
            self.config,
            clock=self.clock,
            client=StatsClient(self.config.wfb.host, self.server.port, clock=self.clock),
            recorder=SessionRecorder(directory, clock=self.clock),
            readers=SystemReaders(),
            listener=self.listener,
            armed_store=LastKnownStore(directory / "state" / "armed.json"),
            run_dir=self.run_dir,
            temperature_page=temperature_page,
        )
        self.session = Session(engine, self.config, threaded=False)
        self.window: MainWindow = build_window(replace(loaded, config=self.config), self.session)
        qtbot.addWidget(self.window)
        self.snaps: list[EngineSnapshot] = []
        self.session.snapshot.connect(self.snaps.append)
        self.window.show()
        (self.page,) = self.window.findChildren(ThermalPage)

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

    def close(self) -> None:
        self._ending.set()
        self.server.stop()
        self.page_server.stop()
        self.session.stop()

    def pump(self) -> EngineSnapshot:
        self.session.pump()
        return self.snaps[-1]

    def pump_until(self, done: Callable[[EngineSnapshot], bool], *, advance_s: float = 0.0) -> None:
        deadline = time.monotonic() + PUMP_DEADLINE_S
        while not done(self.pump()):
            if time.monotonic() > deadline:
                raise AssertionError(f"not reached within {PUMP_DEADLINE_S} s")
            self.clock.advance(advance_s)
            time.sleep(PUMP_PAUSE_S)

    def connect(self) -> None:
        """Connect to the WFB simulator and take in one interval."""
        self.pump_until(
            lambda snap: snap.link.connected and snap.link.channel is not None, advance_s=0.5
        )
        started = self.clock.monotonic()
        self._gate.release()
        self.pump_until(
            lambda snap: any(
                view.stream_id == "tunnel tx"
                and view.age_s is not None
                and snap.link.t_mono - view.age_s >= started
                for view in snap.link.streams
            )
        )

    def play(self, steps: Iterable[MavStep]) -> Iterator[int]:
        """Pump at each full second and yield it. The time moves on after that."""
        elapsed = 0.0
        for step in steps:
            if isinstance(step, SendDatagram):
                self.listener.waiting.append(step.data)
                continue
            if elapsed.is_integer():
                self.pump()
                yield int(elapsed)
            self.clock.advance(step.seconds)
            elapsed += step.seconds

    def value(self, key: str) -> str:
        return self.page.cells[key].value_text()

    def detail(self, key: str) -> str:
        return self.page.details[key].full_text

    def click_run(self) -> None:
        QTest.mouseClick(self.page.run_button, Qt.MouseButton.LeftButton)
        self.pump()


@pytest.fixture
def panel(qtbot: QtBot, tmp_path: Path) -> Iterator[Panel]:
    made = Panel(qtbot, tmp_path)
    yield made
    made.close()


def test_a_run_through_a_dropout_and_a_lost_page(panel: Panel) -> None:
    assert show_page(panel.window, "Thermal")
    assert panel.window.stack.currentWidget() is panel.page
    panel.connect()

    seen: set[int] = set()
    for t in panel.play(mav_scenario("thermal_dropout", cycles=CYCLES)):
        seen.add(t)
        if t == 2:
            assert panel.page.run_button.text() == START_TEXT
            panel.click_run()
            assert panel.page.run_button.text() == STOP_TEXT
        if t == 5:
            assert panel.value("air_temp") == PAGE_SOC_TEXT
            assert panel.detail("air_temp") == "from temperature page"
            assert panel.value("radio_temp") == PAGE_RADIO_TEXT
            assert panel.detail("fc_hb") != DROPOUT_TEXT
            assert panel.page.temp_plot.span_count() == 0
            assert panel.page.link_plot.span_count() == 0
        if t == DROPOUT_SHOWN_AT:
            assert panel.detail("fc_hb") == DROPOUT_TEXT
            assert panel.page.temp_plot.span_count() >= 1
            assert panel.page.link_plot.span_count() >= 1
            # The temperature goes on through the dropout, from the page.
            assert panel.value("air_temp") == PAGE_SOC_TEXT
            assert panel.detail("air_temp") == "from temperature page"
            assert panel.value("radio_temp") == PAGE_RADIO_TEXT
        if t == PAGE_STOP_AT:
            assert panel.detail("fc_hb") != DROPOUT_TEXT
            panel.page_server.stop()
        if t == MAVLINK_SOURCE_AT:
            assert panel.detail("air_temp") == "from MAVLink"
            shown = panel.value("air_temp")
            assert shown.endswith("°C") and shown != PAGE_SOC_TEXT
            sample = panel.snaps[-1].thermal
            assert sample is not None and sample.sample is not None
            assert sample.sample.air_temp_src == "mavlink"
            assert sample.sample.radio_temp_c is None
    assert {2, 5, DROPOUT_SHOWN_AT, PAGE_STOP_AT, MAVLINK_SOURCE_AT} <= seen

    panel.click_run()
    assert panel.page.run_button.text() == START_TEXT

    files = list_runs(panel.run_dir)
    assert len(files) == 1
    assert [p.name for p in panel.run_dir.iterdir()] == [files[0].path.name]
    run = load_run(files[0].path)
    assert run.skipped_lines == 0
    assert any(sample.dropout is True for sample in run.samples)
    events = [event for sample in run.samples for event in sample.events]
    assert events.count("dropout_start") == 1
    assert events.count("dropout_end") == 1
    assert events[0] == "run_start" and events[-1] == "run_stop"
    assert {sample.air_temp_src for sample in run.samples} >= {"page", "mavlink"}


def test_the_page_opened_later_shows_the_newest_sample_at_once(panel: Panel) -> None:
    assert panel.window.stack.currentWidget() is not panel.page
    panel.connect()
    for _ in panel.play(mav_scenario("thermal_dropout", cycles=5)):
        pass
    thermal = panel.pump().thermal
    assert thermal is not None and thermal.sample is not None
    # A hidden page gets nothing.
    assert panel.value("air_temp") != PAGE_SOC_TEXT

    assert show_page(panel.window, "Thermal")
    assert panel.value("air_temp") == PAGE_SOC_TEXT
    assert panel.value("radio_temp") == PAGE_RADIO_TEXT
    assert panel.detail("air_temp") == "from temperature page"
