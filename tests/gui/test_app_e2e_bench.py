"""The bench page through the window, with a real engine, the bench service, and the fake air unit.

Tested against simulator: `FakeAirUnit` stands in for the SSH transport, and `SimServer` plays the
WFB-ng link. Nothing here starts a process, opens an air unit file, or reaches an air unit. The air
unit address is `127.0.0.2`, and the file paths are under `tmp_path` and never opened.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget
from pytestqt.qtbot import QtBot

from gcspanel.airunit.ops import KEY_CHANNEL, KEY_POWER
from gcspanel.airunit.service import BenchService
from gcspanel.airunit.types import (
    Apply,
    Backup,
    BenchOp,
    BenchOutcome,
    BenchResult,
    BenchSnapshot,
    ReadFiles,
    SetKey,
)
from gcspanel.clock import FakeClock
from gcspanel.config import data_dir, load_config
from gcspanel.control.actionlog import ActionLog
from gcspanel.control.types import Permit
from gcspanel.engine import Engine, EngineSnapshot
from gcspanel.mavlink.armed import LastKnownStore
from gcspanel.mavlink.listener import Datagram, MavListener
from gcspanel.mavlink.types import ArmedState
from gcspanel.recorder import SessionRecorder
from gcspanel.sim.airunit import FakeAirUnit
from gcspanel.sim.mavlink_sender import SendDatagram, mav_scenario
from gcspanel.sim.scenarios import Step, Wait, scenario
from gcspanel.sim.wfb_server import SimServer
from gcspanel.system.readers import SystemReaders
from gcspanel.wfb.client import StatsClient
from gcspanel_app.app import build_window
from gcspanel_app.pages.bench import PROPS_TEXT, READ_TEXT, RESTORE_BUTTON_TEXT, BenchPage
from gcspanel_app.session import Session
from gcspanel_app.shell import MainWindow
from gcspanel_app.widgets import ConfirmHoldDialog, HoldButton, TouchButton

STAMP = "stage4:2027-01-01"
AIR_HOST = "127.0.0.2"
HOLD_MS = 40
LINK_WAIT_S = 5.0
GATE_POLL_S = 0.05
MAX_PUMPS = 100
LEFT = Qt.MouseButton.LeftButton
FINAL = frozenset(set(BenchOutcome) - {BenchOutcome.RUNNING})
SET_STEPS = (
    "read",
    "backup",
    "write",
    "check file",
    "restart",
    "wait",
    "check file again",
    "ground link",
)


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
    """The window, a real engine with the bench service, the fake air unit, and the simulator."""

    def __init__(
        self,
        qtbot: QtBot,
        tmp_path: Path,
        *,
        stamp: bool = True,
        link: bool = True,
        stored: ArmedState | None = None,
        **fake: Any,
    ) -> None:
        self.qtbot = qtbot
        self.clock = FakeClock()
        self.listener = FakeListener(self.clock)
        self.fake = FakeAirUnit(clock=self.clock, **fake)
        self._gate = threading.Semaphore(0)
        self._ending = threading.Event()
        self.server = SimServer(0, self._link_steps(), sleep=lambda _seconds: None)
        self.server.start()
        self.link = link
        if not link:
            self.server.stop()  # the port is closed: no simulator connection
        loaded = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path)
        base = loaded.config
        air = tmp_path / "air"
        self.config = replace(
            base,
            wfb=replace(base.wfb, port=self.server.port),
            paths=replace(base.paths, data_dir=str(tmp_path / "data")),
            # Each pump is checked at once; pacing has its own tests (plan gui-cpu S2).
            ui=replace(base.ui, render_interval_ms=0),
            controls=replace(base.controls, hold_ms=HOLD_MS, override_hold_ms=HOLD_MS),
            air_unit=replace(
                base.air_unit,
                host=AIR_HOST,
                identity_file=str(tmp_path / "keys" / "id_test"),
                known_hosts_file=str(tmp_path / "keys" / "known_hosts"),
                wfb_file=str(air / "wfb.conf"),
                telemetry_file=str(air / "telemetry.conf"),
                power_allowlist=(5, 10),
                link_wait_s=LINK_WAIT_S,
            ),
            validation=replace(base.validation, air_unit=STAMP if stamp else ""),
        )
        self.directory = data_dir(self.config)
        self.directory.mkdir()
        store = LastKnownStore(self.directory / "state" / "armed.json")
        if stored is not None:
            store.save(stored, self.clock.utc() - 30.0)
        bench = BenchService(
            self.config,
            clock=self.clock,
            transport=self.fake,
            log=ActionLog(self.directory, clock=self.clock),
            sleep=self.clock.advance,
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
            bench=bench,
        )
        self.session = Session(engine, self.config, threaded=False)
        self.window: MainWindow = build_window(replace(loaded, config=self.config), self.session)
        qtbot.addWidget(self.window)
        self.snaps: list[EngineSnapshot] = []
        self.session.snapshot.connect(self.snaps.append)
        self.window.show()
        (self.page,) = self.window.findChildren(BenchPage)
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
        raise AssertionError(f"not reached; last bench: {self.snaps[-1].bench}")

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

    def run_to_end(self, *, beat: str | None = "disarmed") -> BenchResult:
        """Step until the last operation is final, with a new link interval each time."""
        for _ in range(MAX_PUMPS):
            if self.link:
                if beat is not None:
                    self.beat(beat)
                self.play_link()
            else:
                self.pump(beat=beat)
            last = self.bench().last
            if self.bench().busy is None and last is not None and last.outcome in FINAL:
                return last
            self.clock.advance(1.0)
        raise AssertionError(f"no final result; last bench: {self.snaps[-1].bench}")

    # Reading the window

    def bench(self) -> BenchSnapshot:
        bench = self.snaps[-1].bench
        assert bench is not None
        return bench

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

    def props_off(self) -> None:
        props = self.button(PROPS_TEXT)
        assert props.isEnabled()
        QTest.mouseClick(props, LEFT)
        self.pump_until(lambda snap: snap.bench is not None and snap.bench.props_off)

    def confirm(self, button: QPushButton) -> None:
        """Open the dialog from `button` and hold until the page emits its request."""
        assert button.isEnabled(), button.text()
        QTest.mouseClick(button, LEFT)
        dialog = self.page._dialog
        assert isinstance(dialog, ConfirmHoldDialog)
        assert dialog.isVisible()
        hold = dialog.hold_button
        assert hold.isEnabled()
        signal = (
            self.page.restoreRequested
            if button.text() == RESTORE_BUTTON_TEXT
            else self.page.changeRequested
        )
        with self.qtbot.waitSignal(signal, timeout=1000):
            QTest.mousePress(hold, LEFT)
        if hold.isVisible():
            QTest.mouseRelease(hold, LEFT)
        assert not dialog.isVisible()

    def window_text(self) -> str:
        texts: list[str] = []
        for widget in self.window.findChildren(QWidget):
            if isinstance(widget, QLabel):
                texts.append(widget.text())
            if isinstance(widget, QPushButton):
                texts.append(widget.text())
            full = getattr(widget, "full_text", None)
            if isinstance(full, str):
                texts.append(full)
        return "\n".join(texts)

    def step_texts(self) -> list[str]:
        return [label.full_text for label in self.page._steps if label.isVisibleTo(self.page)]

    def log_lines(self) -> list[dict[str, Any]]:
        path = self.directory / "actions" / "actions.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line]

    def log_text(self) -> str:
        path = self.directory / "actions" / "actions.jsonl"
        return path.read_text() if path.exists() else ""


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


def _disarmed(panel: Panel) -> None:
    panel.pump_until(lambda _snap: panel.badges()[1] == "DISARMED", beat="disarmed")
    panel.pump_until(
        lambda snap: snap.bench is not None and snap.bench.files is not None,
        beat="disarmed",
    )


def _reads(panel: Panel) -> int:
    return sum(isinstance(op, ReadFiles) for op in panel.fake.ops)


def _all_disabled(panel: Panel) -> None:
    buttons = panel.page.findChildren(TouchButton)
    assert buttons
    assert not [b.text() for b in buttons if b.isEnabled()]
    assert panel.page.findChildren(HoldButton) == []


def _press_everything(panel: Panel, beat: str | None) -> None:
    for button in panel.page.findChildren(TouchButton):
        QTest.mouseClick(button, LEFT)
        panel.pump(beat=beat)
    dialog = panel.page._dialog
    assert dialog is None or not dialog.isVisible()


def test_opening_reads_once_and_shows_display_keys_only(
    make_panel: Callable[..., Panel],
) -> None:
    panel = make_panel()
    _disarmed(panel)
    for _ in range(5):
        panel.pump(beat="disarmed", advance_s=0.5)
    assert _reads(panel) == 1
    assert panel.fake.ops == [ReadFiles()]
    rows = panel.page._values.texts()
    assert (KEY_CHANNEL, "132") in rows
    assert (KEY_POWER, "58") in rows
    assert ("router", "mavfwd") in rows and ("channels", "8") in rows
    text = panel.window_text()
    assert "SYNTHETIC" not in text
    assert "link_id" not in text
    assert AIR_HOST not in text
    assert "bandwidth" not in text  # not a display key


def test_change_buttons_need_the_propellers_confirmation(
    make_panel: Callable[..., Panel],
) -> None:
    panel = make_panel()
    _disarmed(panel)
    change = panel.button("TO 165...")
    assert not change.isEnabled()
    QTest.mouseClick(change, LEFT)
    panel.pump(beat="disarmed")
    assert panel.page._dialog is None or not panel.page._dialog.isVisible()
    assert panel.fake.ops == [ReadFiles()]
    panel.props_off()
    assert panel.button("TO 165...").isEnabled()


def test_channel_change_shows_each_step_and_ends_confirmed(
    make_panel: Callable[..., Panel],
) -> None:
    panel = make_panel()
    _disarmed(panel)
    panel.props_off()
    panel.confirm(panel.button("TO 165..."))
    seen: set[str] = set()
    last: BenchResult | None = None
    for _ in range(MAX_PUMPS):
        panel.beat("disarmed")
        panel.play_link()
        seen.add(panel.page._result_badge.state_text())
        last = panel.bench().last
        if panel.bench().busy is None and last is not None and last.outcome in FINAL:
            break
        panel.clock.advance(1.0)
    assert last is not None and last.op is BenchOp.SET_CHANNEL
    assert last.outcome is BenchOutcome.CONFIRMED, last.detail
    assert "RUNNING" in seen
    assert panel.page._result_badge.state_text() == "CONFIRMED"
    shown = [text.split(" (")[0] for text in panel.step_texts()]
    assert shown == [f"{name}: done" for name in SET_STEPS]
    assert panel.fake.radio_channel == 165
    assert panel.page._channel_read is not None
    assert panel.page._channel_read.text() == "165"
    kinds = [type(op) for op in panel.fake.ops]
    assert Backup in kinds and Apply in kinds
    assert SetKey(KEY_CHANNEL, 165) in panel.fake.ops


def test_channel_change_without_the_simulator_ends_file_only(
    make_panel: Callable[..., Panel],
) -> None:
    panel = make_panel(link=False)
    _disarmed(panel)
    panel.props_off()
    panel.confirm(panel.button("TO 165..."))
    last = panel.run_to_end()
    assert last.outcome is BenchOutcome.FILE_ONLY, last.detail
    assert panel.page._result_badge.state_text() == "FILE ONLY"
    assert last.file_value == 165
    assert panel.fake.radio_channel == 165


def test_power_change_shows_the_file_value_first_and_the_ground_note_below(
    make_panel: Callable[..., Panel],
) -> None:
    panel = make_panel(channel=165, power_index=5)
    _disarmed(panel)
    panel.props_off()
    panel.confirm(panel.button("TO 10..."))
    last = panel.run_to_end()
    assert last.op is BenchOp.SET_POWER
    assert last.outcome is BenchOutcome.CONFIRMED, last.detail
    assert last.file_value == 10
    page = panel.page
    assert page._power_read is not None and page._power_read.text() == "10"
    assert page._result_file.full_text == "file value: 10"
    ground = page._result_ground.full_text
    assert ground.startswith("ground: ") and "RSSI" in ground
    origin = QPoint(0, 0)
    file_y = page._result_file.mapTo(page, origin).y()
    ground_y = page._result_ground.mapTo(page, origin).y()
    assert ground_y > file_y
    assert "dBm" not in page._power_read.text() and "mW" not in page._power_read.text()


def test_restore_after_a_power_change_returns_the_earlier_value(
    make_panel: Callable[..., Panel],
) -> None:
    panel = make_panel(channel=165, power_index=5)
    _disarmed(panel)
    panel.props_off()
    panel.confirm(panel.button("TO 10..."))
    assert panel.run_to_end().outcome is BenchOutcome.CONFIRMED
    assert panel.fake.radio_power_index == 10
    if not panel.bench().props_off:
        panel.props_off()
    panel.confirm(panel.button(RESTORE_BUTTON_TEXT))
    last = panel.run_to_end()
    assert last.op is BenchOp.RESTORE
    assert last.outcome is BenchOutcome.CONFIRMED, last.detail
    assert panel.fake.radio_power_index == 5
    assert panel.page._power_read is not None and panel.page._power_read.text() == "5"


def test_restore_of_a_backup_with_channel_132_fails_at_the_read_step_with_the_reason(
    make_panel: Callable[..., Panel],
) -> None:
    panel = make_panel(power_index=5)
    _disarmed(panel)
    panel.props_off()
    panel.confirm(panel.button("TO 165..."))
    assert panel.run_to_end().outcome is BenchOutcome.CONFIRMED
    files = panel.bench().files
    assert files is not None and files.backup_channel == 132
    if not panel.bench().props_off:
        panel.props_off()
    before = list(panel.fake.ops)
    wfb_before = panel.fake.wfb_text
    panel.confirm(panel.button(RESTORE_BUTTON_TEXT))
    last = panel.run_to_end()
    assert last.op is BenchOp.RESTORE
    # Ref F.4: the read step checks the backup against the allowlists and ends FAILED (O13).
    assert last.outcome is BenchOutcome.FAILED
    assert "132" in last.detail and "refused" in last.detail
    assert "132" in panel.page._result_detail.full_text
    assert [step.state for step in last.steps][0] == "failed"
    # The read step issues one read and nothing else: no backup, write, restore, or restart.
    assert panel.fake.ops[len(before) :] == [ReadFiles()]
    assert panel.fake.ops[: len(before)] == before
    assert panel.fake.wfb_text == wfb_before
    assert panel.fake.radio_channel == 165


def test_armed_heartbeats_block_and_disable_every_control(
    make_panel: Callable[..., Panel],
) -> None:
    panel = make_panel()
    panel.pump_until(lambda _snap: panel.badges()[1] == "ARMED", beat="armed")
    panel.pump(beat="armed")
    assert panel.bench().gate.permit is Permit.BLOCKED
    assert panel.page._gate_badge.state_text() == "BLOCKED"
    _all_disabled(panel)
    before = list(panel.fake.ops)
    _press_everything(panel, "armed")
    assert panel.fake.ops == before
    assert panel.badges()[1] == "ARMED"


def test_last_known_armed_blocks_until_a_disarmed_heartbeat(
    make_panel: Callable[..., Panel],
) -> None:
    panel = make_panel(stored=ArmedState.ARMED)
    panel.pump_until(lambda snap: snap.bench is not None, advance_s=0.1)
    panel.pump()
    assert panel.badges()[1] == "UNKNOWN"
    assert panel.page._gate_badge.state_text() == "BLOCKED"
    assert "last known state is ARMED" in " ".join(panel.page._banner.line_texts())
    _all_disabled(panel)
    _press_everything(panel, None)
    assert panel.fake.ops == []

    # O12: a DISARMED heartbeat unblocks, and silence after it needs the confirmation.
    panel.pump_until(lambda _snap: panel.badges()[1] == "DISARMED", beat="disarmed")
    panel.clock.advance(panel.config.mavlink.heartbeat_timeout_s + 1.0)
    panel.pump_until(lambda _snap: panel.badges()[1] == "UNKNOWN", advance_s=0.1)
    panel.pump()
    assert panel.bench().gate.permit is Permit.ALLOWED
    assert panel.page._banner.line_texts()[0].startswith("no heartbeat")
    assert panel.fake.ops == []  # the read at opening was blocked
    QTest.mouseClick(panel.button(READ_TEXT), LEFT)
    panel.pump_until(lambda snap: snap.bench is not None and snap.bench.files is not None)
    assert panel.fake.ops == [ReadFiles()]
    assert not panel.button("TO 165...").isEnabled()
    panel.props_off()
    panel.confirm(panel.button("TO 165..."))
    last = panel.run_to_end(beat=None)
    assert last.op is BenchOp.SET_CHANNEL
    assert last.outcome not in {BenchOutcome.REFUSED, BenchOutcome.FAILED}, last.detail
    assert SetKey(KEY_CHANNEL, 165) in panel.fake.ops


def test_tracked_defaults_show_no_control_and_run_nothing(
    make_panel: Callable[..., Panel],
) -> None:
    panel = make_panel(stamp=False)
    panel.pump_until(lambda _snap: panel.badges()[1] == "DISARMED", beat="disarmed")
    panel.pump(beat="disarmed")
    assert panel.bench().locked
    texts = {b.text() for b in panel.page.findChildren(QPushButton)}
    assert not texts & {
        PROPS_TEXT,
        READ_TEXT,
        RESTORE_BUTTON_TEXT,
        "TO 165...",
        "TO 5...",
        "TO 10...",
    }
    assert panel.page.findChildren(HoldButton) == []
    assert "LOCKED" in panel.page._lock_badge.state_text()

    page = panel.page
    page.readRequested.emit()
    page.propsToggled.emit(True)
    page.changeRequested.emit(BenchOp.SET_CHANNEL.value, 165)
    page.changeRequested.emit(BenchOp.SET_POWER.value, 10)
    page.restoreRequested.emit()
    for active in (False, True):
        page.activeChanged.emit(active)
    for _ in range(3):
        panel.pump(beat="disarmed", advance_s=0.1)
    assert panel.fake.ops == []
    assert panel.page.findChildren(HoldButton) == []


def test_action_log_holds_intent_steps_and_result_without_the_address(
    make_panel: Callable[..., Panel],
) -> None:
    panel = make_panel(channel=165, power_index=5)
    _disarmed(panel)
    panel.props_off()
    panel.confirm(panel.button("TO 10..."))
    panel.run_to_end()
    if not panel.bench().props_off:
        panel.props_off()
    panel.confirm(panel.button("TO 165..."))  # already set: nothing changed on the air unit
    panel.run_to_end()
    lines = panel.log_lines()
    numbers = sorted({line["number"] for line in lines if line["kind"] == "bench_intent"})
    assert len(numbers) == 2
    for number in numbers:
        kinds = [line["kind"] for line in lines if line.get("number") == number]
        assert kinds[0] == "bench_intent"
        assert "bench_step" in kinds
        assert kinds[-1] == "bench_result"
    power = [line for line in lines if line.get("number") == numbers[0]]
    assert {line["key"] for line in power if "key" in line} <= {KEY_POWER}
    text = panel.log_text()
    assert AIR_HOST not in text
    assert "SYNTHETIC" not in text
    assert str(panel.config.air_unit.wfb_file) not in text
