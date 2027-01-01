"""The engine with ground controls: the order inside `step`, the session events, and demo mode."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from gcspanel.clock import FakeClock
from gcspanel.config import Config, load_config
from gcspanel.control.actionlog import ActionLog
from gcspanel.control.client import HelperClient
from gcspanel.control.helper import main as helper_main
from gcspanel.control.launch import AppLauncher
from gcspanel.control.service import GroundControls
from gcspanel.control.types import Action, ActionResult, ControlsSnapshot, Outcome, Permit
from gcspanel.engine import (
    Engine,
    EngineSnapshot,
    LaunchApp,
    RunControl,
    SetControlsActive,
    build_engine,
)
from gcspanel.mavlink.armed import LastKnownStore
from gcspanel.mavlink.listener import Datagram, MavListener
from gcspanel.mavlink.types import ArmedState
from gcspanel.recorder import SessionRecorder
from gcspanel.sim import ground
from gcspanel.sim.ground import FakeGroundSystem
from gcspanel.sim.mavlink_sender import MavStep, SendDatagram, mav_scenario
from gcspanel.system.readers import CommandResult
from gcspanel.wfb.client import ClientEvent, StatsClient

FINAL = {Outcome.CONFIRMED, Outcome.NOT_CONFIRMED, Outcome.FAILED, Outcome.REFUSED}
RESTART = ("systemctl", "restart", ground.WORKER_SERVICE)
UDP_HEADER = "  sl  local_address rem_address   st tx_queue rx_queue\n"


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


class UdpReaders:
    """Only the UDP tables, with no port bound."""

    def run(self, argv: tuple[str, ...]) -> CommandResult | None:
        return None

    def read_text(self, path: str) -> str | None:
        return UDP_HEADER if path.startswith("/proc/net/udp") else None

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


def fake_cfg(cfg: Config) -> Config:
    """Unlocked, with the fake's names."""
    return replace(
        cfg,
        preflight=replace(
            cfg.preflight,
            worker_service=ground.WORKER_SERVICE,
            module=ground.MODULE,
            driver=ground.DRIVER,
            power_param=ground.POWER_PARAM,
            interface_glob=ground.INTERFACE_GLOB,
        ),
        validation=replace(cfg.validation, ground_controls="stage3:2027-01-01"),
    )


class Rig:
    def __init__(
        self, cfg: Config, clock: FakeClock, directory: Path, *, apps: bool = False
    ) -> None:
        self.cfg = cfg
        self.clock = clock
        self.directory = directory
        self.fake = FakeGroundSystem(clock=clock)
        self.launcher_calls = 0
        launch = self.fake.launcher(helper_main)

        def counted(argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None:
            self.launcher_calls += 1
            return launch(argv, timeout_s)

        self.listener = FakeListener(clock)
        self.recorder = SessionRecorder(directory, clock=clock)
        self.controls = GroundControls(
            cfg,
            clock=clock,
            readers=self.fake.readers,
            client=HelperClient("pkexec", launcher=counted),
            log=ActionLog(directory, clock=clock),
            threaded=False,
        )
        self.spawned: list[tuple[str, ...]] = []
        self.apps: AppLauncher | None = None
        if apps:
            self.apps = AppLauncher(cfg.launch, clock=clock, readers=UdpReaders(), spawn=self.spawn)
        self.engine = Engine(
            cfg,
            clock=clock,
            client=SilentClient(clock),
            recorder=self.recorder,
            readers=UdpReaders(),
            listener=self.listener,
            armed_store=LastKnownStore(directory / "state" / "armed.json"),
            controls=self.controls,
            apps=self.apps,
        )
        self.last: EngineSnapshot | None = None

    def spawn(self, argv: tuple[str, ...]) -> bool:
        self.spawned.append(argv)
        return True

    def step(self) -> ControlsSnapshot:
        self.last = self.engine.step()
        assert self.last.controls is not None
        return self.last.controls

    def play(self, steps: Iterator[MavStep]) -> None:
        for item in steps:
            if isinstance(item, SendDatagram):
                self.listener.waiting.append(item.data)
            else:
                self.step()
                self.clock.advance(item.seconds)

    def run(self, command: RunControl) -> ActionResult:
        """Post the command and step until its result is final."""
        self.engine.post(command)
        for _ in range(10):
            last = self.step().last
            if last is not None and last.outcome in FINAL:
                return last
            self.clock.advance(0.1)
        raise AssertionError("no final result")

    def events(self, name: str) -> list[dict[str, Any]]:
        self.recorder.flush_if_due()
        entries = [json.loads(line) for line in self.recorder.path.read_bytes().splitlines()]
        data = [e["data"] for e in entries if e["kind"] == "event"]
        return [d for d in data if d["event"] == name]


def changes(fake: FakeGroundSystem) -> list[tuple[str, ...]]:
    """The helper's commands without its state queries."""
    return [argv for argv in fake.commands if argv[:2] != ("systemctl", "is-active")]


@pytest.fixture
def rig(tmp_path: Path, fake_clock: FakeClock) -> Iterator[Rig]:
    rig = Rig(fake_cfg(base_cfg(tmp_path)), fake_clock, tmp_path / "data")
    yield rig
    rig.engine.close()


# The interlock, with the armed view of the step


def test_disarmed_runs_and_confirms(rig: Rig) -> None:
    rig.play(mav_scenario("disarmed", cycles=2))
    result = rig.run(RunControl(Action.LINK_RESTART))
    assert result.outcome is Outcome.CONFIRMED
    assert changes(rig.fake) == [RESTART]


def test_armed_is_refused(rig: Rig) -> None:
    rig.play(mav_scenario("armed", cycles=2))
    result = rig.run(RunControl(Action.LINK_RESTART))
    assert result.outcome is Outcome.REFUSED
    assert result.detail.startswith("vehicle is ARMED")
    assert rig.fake.commands == [] and rig.launcher_calls == 0


def test_silent_after_disarmed_needs_the_override(rig: Rig) -> None:
    rig.play(mav_scenario("silent", cycles=10))
    assert rig.last is not None and rig.last.telemetry is not None
    assert rig.last.telemetry.armed.state is ArmedState.UNKNOWN
    refused = rig.run(RunControl(Action.LINK_RESTART))
    assert refused.outcome is Outcome.REFUSED and rig.fake.commands == []
    result = rig.run(RunControl(Action.LINK_RESTART, override=True))
    assert (result.outcome, result.override) == (Outcome.CONFIRMED, True)
    assert changes(rig.fake) == [RESTART]


def test_stored_armed_is_refused_with_the_override(tmp_path: Path, fake_clock: FakeClock) -> None:
    directory = tmp_path / "data"
    LastKnownStore(directory / "state" / "armed.json").save(ArmedState.ARMED, fake_clock.utc())
    rig = Rig(fake_cfg(base_cfg(tmp_path)), fake_clock, directory)
    result = rig.run(RunControl(Action.LINK_RESTART, override=True))
    rig.engine.close()
    assert result.outcome is Outcome.REFUSED
    assert result.detail.startswith("last known state is ARMED")
    assert rig.fake.commands == [] and rig.launcher_calls == 0


def test_telemetry_off_blocks_everything(tmp_path: Path, fake_clock: FakeClock) -> None:
    cfg = fake_cfg(base_cfg(tmp_path))
    cfg = replace(cfg, mavlink=replace(cfg.mavlink, enabled=False))
    rig = Rig(cfg, fake_clock, tmp_path / "data")
    controls = rig.step()
    rig.engine.close()
    assert rig.last is not None and rig.last.telemetry is None
    assert set(controls.permits) == {action.value for action in Action}
    for decision in controls.permits.values():
        assert decision.permit is Permit.BLOCKED
        assert decision.reason.startswith("telemetry is off")


def test_an_old_command_expires(rig: Rig) -> None:
    rig.play(mav_scenario("disarmed", cycles=2))
    rig.engine.post(RunControl(Action.LINK_RESTART))
    rig.clock.advance(rig.cfg.controls.command_max_age_s + 0.5)
    last = rig.step().last
    assert last is not None and last.outcome is Outcome.REFUSED
    assert last.detail == "command expired"
    assert rig.fake.commands == []


# Order and shutdown


def test_the_command_uses_the_armed_view_of_its_step(rig: Rig) -> None:
    rig.play(mav_scenario("disarmed", cycles=2))
    before = rig.last
    assert before is not None and before.telemetry is not None
    assert before.telemetry.armed.state is ArmedState.DISARMED
    armed = [
        step.data for step in mav_scenario("armed", cycles=1) if isinstance(step, SendDatagram)
    ]
    rig.listener.waiting.extend(armed)
    rig.engine.post(RunControl(Action.LINK_RESTART))
    last = rig.step().last
    after = rig.last
    assert after is not None and after.telemetry is not None
    assert after.telemetry.armed.state is ArmedState.ARMED
    assert last is not None and last.outcome is Outcome.REFUSED
    assert last.detail.startswith("vehicle is ARMED")
    assert rig.fake.commands == []


def test_queued_commands_start_nothing_at_close(tmp_path: Path, fake_clock: FakeClock) -> None:
    cfg = fake_cfg(base_cfg(tmp_path))
    cfg = replace(cfg, launch=replace(cfg.launch, qgc_command=("/usr/bin/true",)))
    rig = Rig(cfg, fake_clock, tmp_path / "data", apps=True)
    rig.play(mav_scenario("disarmed", cycles=2))
    rig.engine.post(RunControl(Action.LINK_RESTART))
    rig.engine.post(LaunchApp("qgc"))
    rig.engine.close()
    assert rig.fake.commands == [] and rig.launcher_calls == 0
    assert rig.spawned == []


# Read-back, launchers, and session events


def test_set_controls_active_starts_and_stops_the_read_back(rig: Rig) -> None:
    assert rig.step().ground is None
    rig.engine.post(SetControlsActive(True))
    rig.step()  # starts the read; without threads it is collected at the next tick
    first = rig.step().ground
    assert first is not None and first.state.service == "active"
    rig.engine.post(SetControlsActive(False))
    rig.step()
    rig.clock.advance(rig.cfg.controls.readback_interval_s * 3)
    later = rig.step().ground
    assert later is not None and later.state.read_mono == first.state.read_mono


def test_launch_app(tmp_path: Path, fake_clock: FakeClock) -> None:
    cfg = fake_cfg(base_cfg(tmp_path))
    cfg = replace(cfg, launch=replace(cfg.launch, qgc_command=("/usr/bin/true",)))
    rig = Rig(cfg, fake_clock, tmp_path / "data", apps=True)
    rig.engine.post(SetControlsActive(True))
    rig.engine.post(LaunchApp("qgc"))
    controls = rig.step()
    events = rig.events("launch")
    rig.engine.close()
    assert rig.spawned == [("/usr/bin/true",)]
    assert [view.name for view in controls.launchers] == ["qgc"]
    assert [(e["name"], e["started"]) for e in events] == [("qgc", True)]


def test_no_launcher_gives_no_views(rig: Rig) -> None:
    rig.engine.post(LaunchApp("qgc"))
    assert rig.step().launchers == ()
    assert rig.events("launch") == []


def test_a_final_result_writes_one_control_event(rig: Rig) -> None:
    rig.play(mav_scenario("disarmed", cycles=2))
    result = rig.run(RunControl(Action.LINK_RESTART))
    for _ in range(3):
        rig.step()
    events = rig.events("control")
    assert [(e["number"], e["action"], e["outcome"]) for e in events] == [
        (result.number, "link-restart", "CONFIRMED")
    ]


# build_engine


def test_build_engine_demo(
    tmp_path: Path, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("demo mode must not start a process")

    monkeypatch.setattr(subprocess, "run", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)
    cfg = base_cfg(tmp_path)
    engine = build_engine(cfg, clock=fake_clock, demo=True)
    # The engine's listener is real; swap it for the fake one to deliver heartbeats.
    telemetry = engine._telemetry
    assert telemetry is not None
    telemetry._listener.close()
    listener = FakeListener(fake_clock)
    telemetry._listener = listener
    try:
        first = engine.step(0).controls
        assert first is not None
        assert (first.locked, first.demo, first.launchers) == (False, True, ())
        for item in mav_scenario("disarmed", cycles=2):
            if isinstance(item, SendDatagram):
                listener.waiting.append(item.data)
            else:
                engine.step(0)
                fake_clock.advance(item.seconds)
        engine.post(RunControl(Action.LINK_STOP))
        controls: ControlsSnapshot | None = None
        for _ in range(10):
            controls = engine.step(0).controls
            assert controls is not None
            if controls.last is not None and controls.last.outcome in FINAL:
                break
    finally:
        engine.close()
    assert controls is not None and controls.last is not None
    assert controls.last.outcome is Outcome.CONFIRMED
    assert controls.ground is not None and controls.ground.state.service == "inactive"
    log = tmp_path / "data" / "actions" / "actions.jsonl"
    lines = [json.loads(line) for line in log.read_text().splitlines()]
    assert lines and all(line["demo"] is True for line in lines)


def test_build_engine_tracked_defaults_is_locked(tmp_path: Path, fake_clock: FakeClock) -> None:
    engine = build_engine(base_cfg(tmp_path), clock=fake_clock)
    try:
        controls = engine.step(0).controls
    finally:
        engine.close()
    assert controls is not None and controls.locked and not controls.demo
