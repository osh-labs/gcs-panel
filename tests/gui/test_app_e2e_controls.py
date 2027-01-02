"""Ground controls through the window, with a real engine, the root helper, and the fake system.

Tested against simulator: the helper's `main` runs in this process against `FakeGroundSystem`.
Nothing here starts a process or touches the real system.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from pytestqt.qtbot import QtBot

from gcspanel.clock import FakeClock
from gcspanel.config import data_dir, load_config
from gcspanel.control import helper
from gcspanel.control.actionlog import ActionLog
from gcspanel.control.client import HelperClient
from gcspanel.control.service import GroundControls
from gcspanel.control.types import Action, ControlsSnapshot, Outcome, Permit
from gcspanel.engine import Engine, EngineSnapshot
from gcspanel.mavlink.armed import LastKnownStore
from gcspanel.mavlink.listener import Datagram, MavListener
from gcspanel.mavlink.types import ArmedState
from gcspanel.recorder import SessionRecorder
from gcspanel.sim.ground import (
    DRIVER,
    INTERFACE_GLOB,
    MODULE,
    POWER_PARAM,
    WORKER_SERVICE,
    FakeGroundSystem,
)
from gcspanel.sim.mavlink_sender import SendDatagram, mav_scenario
from gcspanel.sim.scenarios import Step, Wait, scenario
from gcspanel.sim.wfb_server import SimServer
from gcspanel.system.readers import SystemReaders
from gcspanel.wfb.client import StatsClient
from gcspanel_app.app import build_window
from gcspanel_app.pages.controls import (
    LINK_ROWS,
    OVERRIDE_BUTTON_TEXT,
    ControlsPage,
    preset_text,
)
from gcspanel_app.session import Session
from gcspanel_app.shell import MainWindow
from gcspanel_app.widgets import ConfirmHoldDialog, HoldButton, TouchButton

STAMP = "stage3:2026-12-31"
HOLD_MS = 30
OVERRIDE_HOLD_MS = 40
CONFIRM_TIMEOUT_S = 2.0
GATE_POLL_S = 0.05
MAX_PUMPS = 100
LEFT = Qt.MouseButton.LeftButton
FINAL = frozenset({Outcome.CONFIRMED, Outcome.NOT_CONFIRMED, Outcome.FAILED, Outcome.REFUSED})
ACTION_TEXTS = {name for _action, name, _hold in LINK_ROWS} | {
    hold for _action, _name, hold in LINK_ROWS
}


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
    """The window, a real engine with ground controls, the fake ground system, and the helper."""

    def __init__(
        self,
        qtbot: QtBot,
        tmp_path: Path,
        *,
        stamp: bool = True,
        stored: ArmedState | None = None,
        **fake: Any,
    ) -> None:
        self.qtbot = qtbot
        self.clock = FakeClock()
        self.listener = FakeListener(self.clock)
        self.fake = FakeGroundSystem(clock=self.clock, **fake)
        self._gate = threading.Semaphore(0)
        self._ending = threading.Event()
        self.server = SimServer(0, self._link_steps(), sleep=lambda _seconds: None)
        self.server.start()
        loaded = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path)
        base = loaded.config
        self.config = replace(
            base,
            wfb=replace(base.wfb, port=self.server.port),
            paths=replace(base.paths, data_dir=str(tmp_path / "data")),
            # Each pump is checked at once; pacing has its own tests (plan gui-cpu S2).
            ui=replace(base.ui, render_interval_ms=0),
            preflight=replace(
                base.preflight,
                worker_service=WORKER_SERVICE,
                module=MODULE,
                driver=DRIVER,
                power_param=POWER_PARAM,
                interface_glob=INTERFACE_GLOB,
            ),
            controls=replace(
                base.controls,
                hold_ms=HOLD_MS,
                override_hold_ms=OVERRIDE_HOLD_MS,
                confirm_timeout_s=CONFIRM_TIMEOUT_S,
            ),
            validation=replace(base.validation, ground_controls=STAMP if stamp else ""),
        )
        self.directory = data_dir(self.config)
        self.directory.mkdir()
        store = LastKnownStore(self.directory / "state" / "armed.json")
        if stored is not None:
            store.save(stored, self.clock.utc() - 30.0)
        client = HelperClient(
            self.config.controls.launch,
            launcher=self.fake.launcher(helper.main),
            timeout_s=self.config.controls.helper_timeout_s,
        )
        controls = GroundControls(
            self.config,
            clock=self.clock,
            readers=self.fake.readers,
            client=client,
            log=ActionLog(self.directory, clock=self.clock),
            threaded=False,
        )
        engine = Engine(
            self.config,
            clock=self.clock,
            client=StatsClient(self.config.wfb.host, self.server.port, clock=self.clock),
            recorder=SessionRecorder(self.directory, clock=self.clock),
            readers=SystemReaders(),
            listener=self.listener,
            armed_store=store,
            controls=controls,
        )
        self.session = Session(engine, self.config, threaded=False)
        self.window: MainWindow = build_window(replace(loaded, config=self.config), self.session)
        qtbot.addWidget(self.window)
        self.snaps: list[EngineSnapshot] = []
        self.session.snapshot.connect(self.snaps.append)
        self.window.show()
        (self.page,) = self.window.findChildren(ControlsPage)
        self.window.stack.setCurrentWidget(self.page)
        QApplication.processEvents()

    # The WFB simulator, one interval per gate release

    def _link_steps(self) -> Iterator[Step]:
        if not self._wait_for_gate():
            return
        elapsed = 0.0
        for step in scenario("clean"):
            yield step
            if isinstance(step, Wait):
                elapsed += step.seconds
                interval_ends = abs(elapsed - round(elapsed)) < 1e-6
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
        self.session.stop()

    # Driving the engine

    def beat(self, name: str) -> None:
        """Queue one second of heartbeats of a MAVLink scenario."""
        for step in mav_scenario(name, cycles=1):
            if isinstance(step, SendDatagram):
                self.listener.waiting.append(step.data)

    def pump(self, *, beat: str | None = None, advance_s: float = 0.0) -> EngineSnapshot:
        if beat is not None:
            self.beat(beat)
        self.session.pump()
        QApplication.processEvents()
        self.clock.advance(advance_s)
        return self.snaps[-1]

    def pump_until(
        self,
        done: Callable[[EngineSnapshot], bool],
        *,
        beat: str | None = None,
        advance_s: float = 0.0,
    ) -> EngineSnapshot:
        for _ in range(MAX_PUMPS):
            snap = self.pump(beat=beat, advance_s=advance_s)
            if done(snap):
                return snap
        raise AssertionError(f"not reached; last controls: {self.snaps[-1].controls}")

    def connect(self) -> None:
        self.pump_until(lambda snap: snap.link.connected and snap.link.channel is not None)

    def play_link(self) -> None:
        """Let the WFB simulator send one interval, and take it in."""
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

    # Reading the window

    def controls(self) -> ControlsSnapshot:
        controls = self.snaps[-1].controls
        assert controls is not None
        return controls

    def badges(self) -> tuple[str, str]:
        """The link badge and the armed badge of the status strip."""
        strip = self.window.strip
        assert strip.armed_badge is not None
        return strip.badge.state_text(), strip.armed_badge.state_text()

    def buttons(self, text: str) -> list[TouchButton]:
        return [b for b in self.page.findChildren(TouchButton) if b.text() == text]

    def button(self, text: str) -> TouchButton:
        found = self.buttons(text)
        assert len(found) == 1, text
        return found[0]

    def tile(self, key: str) -> str:
        """A read-back value: the read-back row, or the index of panel 02 for "power"."""
        page = self.page
        cell = page._power_cell if key == "power" else page._cells[key]
        assert cell is not None
        return cell.value_text()

    def result_text(self) -> str:
        page = self.page
        return "\n".join(
            (
                page._result_badge.state_text(),
                page._result_detail.full_text,
                page._result_before.full_text,
                page._result_after.full_text,
            )
        )

    def hold(self, button: QPushButton) -> None:
        """A full hold: the page emits its request, then the button is let go."""
        assert button.isEnabled()
        with self.qtbot.waitSignal(self.page.actionRequested, timeout=1000):
            QTest.mousePress(button, LEFT)
        if button.isVisible():
            QTest.mouseRelease(button, LEFT)

    def log_lines(self) -> list[dict[str, Any]]:
        path = self.directory / "actions" / "actions.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line]


@pytest.fixture
def make_panel(qtbot: QtBot, tmp_path: Path) -> Iterator[Callable[..., Panel]]:
    made: list[Panel] = []

    def make(**options: Any) -> Panel:
        panel = Panel(qtbot, tmp_path, **options)
        made.append(panel)
        return panel

    yield make
    for panel in made:
        panel.close()


def _final(snap: EngineSnapshot) -> bool:
    controls = snap.controls
    return (
        controls is not None
        and controls.busy is None
        and controls.last is not None
        and controls.last.outcome in FINAL
    )


def _disarmed(panel: Panel) -> None:
    panel.pump_until(lambda _snap: panel.badges()[1] == "DISARMED", beat="disarmed")
    panel.pump_until(
        lambda snap: snap.controls is not None and snap.controls.ground is not None,
        beat="disarmed",
    )


def test_restart_held_while_disarmed_ends_confirmed_and_badges_stay(
    make_panel: Callable[..., Panel],
) -> None:
    panel = make_panel(service="inactive")
    panel.connect()
    panel.play_link()
    _disarmed(panel)
    assert panel.tile("service") == "inactive"
    before = panel.badges()
    assert before == ("OK", "DISARMED")

    panel.hold(panel.button("HOLD TO RESTART LINK"))
    seen = []
    for _ in range(MAX_PUMPS):
        panel.beat("disarmed")
        panel.play_link()
        seen.append(panel.badges())
        if _final(panel.snaps[-1]):
            break
        panel.clock.advance(1.0)
    last = panel.controls().last
    assert last is not None and last.action is Action.LINK_RESTART
    assert last.outcome is Outcome.CONFIRMED
    assert panel.page._result_badge.state_text() == "CONFIRMED"
    assert panel.fake.service == "active"
    assert panel.tile("service") == "active"
    assert set(seen) == {before}
    assert panel.badges() == before
    assert len(panel.fake.launches) == 1


def test_power_hold_sets_the_index_and_the_tile_shows_the_read_back(
    make_panel: Callable[..., Panel],
) -> None:
    panel = make_panel(power_index=5)
    _disarmed(panel)
    assert panel.tile("power") == "5"
    panel.hold(panel.button(preset_text(1)))
    panel.pump_until(_final, beat="disarmed", advance_s=0.1)
    last = panel.controls().last
    assert last is not None and last.outcome is Outcome.CONFIRMED
    assert panel.fake.power_index == 1
    assert panel.tile("power") == "1"
    assert panel.badges()[1] == "DISARMED"


def test_armed_disables_every_action_control(make_panel: Callable[..., Panel]) -> None:
    panel = make_panel()
    panel.pump_until(lambda _snap: panel.badges()[1] == "ARMED", beat="armed")
    panel.pump(beat="armed")
    buttons = panel.page.findChildren(TouchButton)
    assert buttons
    assert not [b.text() for b in buttons if b.isEnabled()]
    assert panel.buttons(OVERRIDE_BUTTON_TEXT) == []
    assert panel.page.findChildren(HoldButton) == []
    for button in buttons:
        QTest.mousePress(button, LEFT)
        panel.qtbot.wait(2 * HOLD_MS)
        QTest.mouseRelease(button, LEFT)
        panel.pump(beat="armed")
    assert panel.fake.commands == []
    assert panel.fake.launches == []
    assert panel.badges()[1] == "ARMED"


def test_silence_after_disarmed_offers_the_override_once(
    make_panel: Callable[..., Panel],
) -> None:
    panel = make_panel()
    _disarmed(panel)
    heartbeat_timeout_s = panel.config.mavlink.heartbeat_timeout_s
    panel.clock.advance(heartbeat_timeout_s + 1.0)
    panel.pump_until(lambda _snap: panel.badges()[1] == "UNKNOWN", advance_s=0.1)
    panel.pump()
    permits = panel.controls().permits
    for action in (Action.LINK_START, Action.LINK_RESTART, Action.RELOAD_DRIVER):
        assert permits[action.value].permit is Permit.OVERRIDE
    overrides = panel.buttons(OVERRIDE_BUTTON_TEXT)
    assert len(overrides) == 3  # start, restart, reload
    assert not panel.button("HOLD TO STOP LINK").isEnabled()
    assert not panel.button(preset_text(1)).isEnabled()

    QTest.mouseClick(overrides[1], LEFT)  # restart
    dialog = panel.page._dialog
    assert isinstance(dialog, ConfirmHoldDialog)
    assert dialog.isVisible()
    assert "RESTART LINK" in dialog._lines.text()
    assert "last heartbeat: DISARMED" in dialog._lines.text()
    assert not dialog.hold_button.isEnabled()
    QTest.mouseClick(dialog.statement_button, LEFT)
    with panel.qtbot.waitSignal(panel.page.actionRequested, timeout=1000):
        QTest.mousePress(dialog.hold_button, LEFT)
    assert not dialog.isVisible()
    panel.pump_until(_final, advance_s=0.1)

    last = panel.controls().last
    assert last is not None and last.action is Action.LINK_RESTART and last.override
    assert last.outcome is Outcome.CONFIRMED
    assert len(panel.fake.launches) == 1
    changes = [argv for argv in panel.fake.commands if argv[1] != "is-active"]
    assert [argv[:2] for argv in changes] == [("systemctl", "restart")]
    intents = [line for line in panel.log_lines() if line["kind"] == "intent"]
    assert len(intents) == 1
    assert intents[0]["override"] is True
    assert intents[0]["action"] == "link-restart"
    results = [line for line in panel.log_lines() if line["kind"] == "result"]
    assert [line["override"] for line in results] == [True]


def test_stored_armed_and_silence_offer_no_override(make_panel: Callable[..., Panel]) -> None:
    panel = make_panel(stored=ArmedState.ARMED)
    panel.pump_until(lambda snap: snap.controls is not None, advance_s=0.1)
    panel.pump()
    assert panel.badges()[1] == "UNKNOWN"
    permits = panel.controls().permits
    assert {decision.permit for decision in permits.values()} == {Permit.BLOCKED}
    assert panel.buttons(OVERRIDE_BUTTON_TEXT) == []
    assert not [b for b in panel.page.findChildren(TouchButton) if b.isEnabled()]
    assert panel.fake.commands == []


def test_ignored_change_shows_not_confirmed_and_the_value_read(
    make_panel: Callable[..., Panel],
) -> None:
    panel = make_panel(service="inactive")
    _disarmed(panel)
    panel.fake.fail_next("systemctl", "restart", exit_status=0)  # succeeds and changes nothing
    panel.hold(panel.button("HOLD TO RESTART LINK"))
    panel.pump_until(_final, beat="disarmed", advance_s=0.5)
    last = panel.controls().last
    assert last is not None and last.outcome is Outcome.NOT_CONFIRMED
    assert last.after is not None and last.after.service == "inactive"
    assert panel.fake.service == "inactive"
    assert panel.page._result_badge.state_text() == "NOT CONFIRMED"
    assert "after: service inactive" in panel.result_text()
    assert panel.tile("service") == "inactive"


def test_tracked_defaults_show_no_action_control_and_run_nothing(
    make_panel: Callable[..., Panel],
) -> None:
    panel = make_panel(stamp=False)
    _disarmed(panel)
    controls = panel.controls()
    assert controls.locked
    assert panel.page.findChildren(HoldButton) == []
    texts = {b.text() for b in panel.page.findChildren(QPushButton)}
    assert not texts & (ACTION_TEXTS | {OVERRIDE_BUTTON_TEXT, preset_text(1)})
    labels = "\n".join(label.text() for label in panel.page.findChildren(QLabel))
    assert "LOCKED" in panel.page._lock_badge.state_text() or "LOCKED" in labels

    page = panel.page
    for action in Action:
        index = 1 if action is Action.SET_POWER else -1
        for override in (False, True):
            page.actionRequested.emit(action.value, index, override)
            panel.pump(beat="disarmed", advance_s=0.1)
    for name in ("qgc", "viewer"):
        page.launchRequested.emit(name)
        panel.pump(beat="disarmed", advance_s=0.1)
    for active in (False, True):
        page.activeChanged.emit(active)
        panel.pump(beat="disarmed", advance_s=0.1)
    panel.pump(beat="disarmed")
    assert panel.fake.commands == []
    assert panel.fake.launches == []
    assert panel.page.findChildren(HoldButton) == []
    assert panel.badges()[1] == "DISARMED"
