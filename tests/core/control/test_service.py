"""Contract: the ground controls service (Ref E.4) against the fake ground system.

The real helper `main` runs in this process through the fake's launcher. No process is started.
Every test uses a `FakeClock` and `threaded=False`, except the one threaded test.
"""

from __future__ import annotations

import dataclasses
import json
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from gcspanel.clock import FakeClock
from gcspanel.config import Config, load_config
from gcspanel.control import helper
from gcspanel.control.actionlog import ActionLog
from gcspanel.control.client import HelperClient
from gcspanel.control.service import (
    BAD_PRESET,
    BUSY,
    EXPIRED,
    LOCKED,
    LOG_FAILED,
    NO_INDEX,
    GroundControls,
)
from gcspanel.control.types import Action, ControlsSnapshot, Launcher, Outcome
from gcspanel.mavlink.types import ArmedState, ArmedView, LastKnown
from gcspanel.sim import ground
from gcspanel.sim.ground import FakeGroundSystem
from gcspanel.system.readers import CommandResult, Readers

STAGE3 = "stage3:2026-12-31"
FINAL = {Outcome.CONFIRMED, Outcome.NOT_CONFIRMED, Outcome.FAILED, Outcome.REFUSED}
COMMON_FIELDS = {
    "t",
    "kind",
    "number",
    "action",
    "index",
    "override",
    "armed",
    "last_known",
    "last_known_age_s",
    "demo",
}
RESULT_FIELDS = COMMON_FIELDS | {"outcome", "detail", "helper_code", "steps", "before", "after"}

# (action, index, start state of the fake) for a run that the read-back confirms.
RUNS = [
    (Action.LINK_START, None, {"service": "inactive"}),
    (Action.LINK_STOP, None, {}),
    (Action.LINK_RESTART, None, {}),
    (Action.SET_POWER, 1, {"power_index": 9}),
    (Action.RELOAD_DRIVER, None, {"power_index": 9}),
]


def _base(tmp_path: Path) -> Config:
    base = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path).config
    pre = dataclasses.replace(
        base.preflight,
        worker_service=ground.WORKER_SERVICE,
        module=ground.MODULE,
        driver=ground.DRIVER,
        power_param=ground.POWER_PARAM,
        interface_glob=ground.INTERFACE_GLOB,
    )
    return dataclasses.replace(base, preflight=pre)


def _stamped(cfg: Config, stamp: str) -> Config:
    return dataclasses.replace(
        cfg, validation=dataclasses.replace(cfg.validation, ground_controls=stamp)
    )


@pytest.fixture
def locked_cfg(tmp_path: Path) -> Config:
    return _base(tmp_path)


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    return _stamped(_base(tmp_path), STAGE3)


def _view(
    state: ArmedState, last: ArmedState = ArmedState.UNKNOWN, *, store_error: bool = False
) -> ArmedView:
    known = LastKnown(last, None if last is ArmedState.UNKNOWN else 1_799_999_000.0, store_error)
    age = None if last is ArmedState.UNKNOWN else 1000.0
    heartbeat = 0.5 if state is not ArmedState.UNKNOWN else None
    return ArmedView(state, heartbeat, known, age)


DISARMED = _view(ArmedState.DISARMED, ArmedState.DISARMED)
ARMED_ROWS: dict[str, ArmedView | None] = {
    "telemetry-off": None,
    "armed": _view(ArmedState.ARMED, ArmedState.ARMED),
    "disarmed": DISARMED,
    "store-error": _view(ArmedState.UNKNOWN, ArmedState.DISARMED, store_error=True),
    "last-armed": _view(ArmedState.UNKNOWN, ArmedState.ARMED),
    "last-disarmed": _view(ArmedState.UNKNOWN, ArmedState.DISARMED),
    "never-seen": _view(ArmedState.UNKNOWN),
}
# Ref E.2: (recovery actions, link-stop and set-power) per row.
EXPECTED = {
    "telemetry-off": ("BLOCKED", "BLOCKED"),
    "armed": ("BLOCKED", "BLOCKED"),
    "disarmed": ("ALLOWED", "ALLOWED"),
    "store-error": ("BLOCKED", "BLOCKED"),
    "last-armed": ("BLOCKED", "BLOCKED"),
    "last-disarmed": ("OVERRIDE", "BLOCKED"),
    "never-seen": ("OVERRIDE", "BLOCKED"),
}
# One recovery action and one other action per class, with the index each needs.
CLASSES: dict[str, list[tuple[Action, int | None]]] = {
    "recovery": [
        (Action.LINK_START, None),
        (Action.LINK_RESTART, None),
        (Action.RELOAD_DRIVER, None),
    ],
    "other": [(Action.LINK_STOP, None), (Action.SET_POWER, 1)],
}


@dataclasses.dataclass
class Rig:
    fake: FakeGroundSystem
    clock: FakeClock
    log: ActionLog
    controls: GroundControls

    def lines(self) -> list[dict[str, object]]:
        if not self.log.path.exists():
            return []
        text = self.log.path.read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines()]

    def run(self, armed: ArmedView | None = DISARMED, ticks: int = 60) -> list[Outcome]:
        """Tick until no action is busy and `last` is final. The outcomes seen, in order."""
        seen: list[Outcome] = []
        for _ in range(ticks):
            snap = self.controls.tick(armed)
            if snap.last is not None and (not seen or seen[-1] is not snap.last.outcome):
                seen.append(snap.last.outcome)
            if snap.busy is None and snap.last is not None and snap.last.outcome in FINAL:
                return seen
            self.clock.advance(1.0)
        raise AssertionError(f"no final outcome: {seen}")


def _rig(
    cfg: Config,
    tmp_path: Path,
    *,
    fake: FakeGroundSystem | None = None,
    clock: FakeClock | None = None,
    launcher: Callable[[FakeGroundSystem], Launcher] | None = None,
    readers: Readers | None = None,
    log_dir: Path | None = None,
    demo: bool = False,
    threaded: bool = False,
) -> Rig:
    clock = clock or FakeClock()
    fake = fake or FakeGroundSystem(clock=clock)
    launch = fake.launcher(helper.main) if launcher is None else launcher(fake)
    client = HelperClient(cfg.controls.launch, launcher=launch, timeout_s=90.0)
    log = ActionLog(tmp_path / "data" if log_dir is None else log_dir, clock=clock)
    controls = GroundControls(
        cfg,
        clock=clock,
        readers=fake.readers if readers is None else readers,
        client=client,
        log=log,
        demo=demo,
        threaded=threaded,
    )
    return Rig(fake, clock, log, controls)


def _reply(code: str, state: dict[str, object] | None = None) -> tuple[int, str]:
    body = {
        "v": helper.PROTOCOL,
        "command": "x",
        "ok": code == "OK",
        "code": code,
        "detail": "scripted",
        "steps": [],
        "state": state,
    }
    return helper.EXIT[code], json.dumps(body) + "\n"


def _scripted(code: str, state: dict[str, object] | None = None) -> Callable[..., Launcher]:
    def make(fake: FakeGroundSystem) -> Launcher:
        def launch(argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None:
            fake.launches.append(argv)
            return _reply(code, state)

        return launch

    return make


def _refused(rig: Rig) -> dict[str, object]:
    lines = [line for line in rig.lines() if line["kind"] == "refused"]
    assert lines, rig.lines()
    return lines[-1]


# Lock


def test_tracked_defaults_refuse_every_request(locked_cfg: Config, tmp_path: Path) -> None:
    rig = _rig(locked_cfg, tmp_path)
    for action, index, _ in RUNS:
        rig.controls.request(action, index, True, DISARMED)
        snap = rig.controls.tick(DISARMED)
        assert snap.last is not None and snap.last.outcome is Outcome.REFUSED
        assert snap.last.detail == LOCKED
        assert snap.locked
    rig.run()
    assert rig.fake.commands == [] and rig.fake.launches == []
    assert [line["kind"] for line in rig.lines()] == ["refused"] * len(RUNS)


def test_stage3_stamp_passes_the_lock(cfg: Config, tmp_path: Path) -> None:
    rig = _rig(cfg, tmp_path)
    rig.controls.request(Action.LINK_RESTART, None, False, DISARMED)
    assert rig.run() == [Outcome.RUNNING, Outcome.CHECKING, Outcome.CONFIRMED]
    assert not rig.controls.tick(DISARMED).locked


def test_demo_passes_the_lock_and_reports_unlocked(locked_cfg: Config, tmp_path: Path) -> None:
    rig = _rig(locked_cfg, tmp_path, demo=True)
    snap = rig.controls.tick(DISARMED)
    assert snap.demo and not snap.locked
    rig.controls.request(Action.LINK_RESTART, None, False, DISARMED)
    assert rig.run()[-1] is Outcome.CONFIRMED
    assert all(line["demo"] is True for line in rig.lines())


def test_stage4_stamp_does_not_unlock(locked_cfg: Config, tmp_path: Path) -> None:
    rig = _rig(_stamped(locked_cfg, "stage4:2026-12-31"), tmp_path)
    rig.controls.request(Action.LINK_RESTART, None, False, DISARMED)
    snap = rig.controls.tick(DISARMED)
    assert snap.locked and snap.last is not None and snap.last.detail == LOCKED
    assert rig.fake.commands == []


# Interlock at the point of action


@pytest.mark.parametrize("row", list(ARMED_ROWS))
@pytest.mark.parametrize("cls", list(CLASSES))
def test_interlock_rows(cfg: Config, tmp_path: Path, row: str, cls: str) -> None:
    armed = ARMED_ROWS[row]
    expected = EXPECTED[row][0 if cls == "recovery" else 1]
    for action, index in CLASSES[cls]:
        rig = _rig(cfg, tmp_path / f"{action}")
        permits = rig.controls.tick(armed).permits
        assert permits[action.value].permit.name == expected
        if expected == "BLOCKED":
            for flag in (False, True):
                rig.controls.request(action, index, flag, armed)
                assert rig.run(armed) == [Outcome.REFUSED]
            assert rig.fake.commands == [] and rig.fake.launches == []
        elif expected == "OVERRIDE":
            rig.controls.request(action, index, False, armed)
            assert rig.run(armed) == [Outcome.REFUSED]
            assert rig.fake.commands == [] and rig.fake.launches == []
            rig.controls.request(action, index, True, armed)
            assert rig.run(armed)[-1] is Outcome.CONFIRMED
            intent = [line for line in rig.lines() if line["kind"] == "intent"]
            result = [line for line in rig.lines() if line["kind"] == "result"]
            assert intent[-1]["override"] is True and result[-1]["override"] is True
        else:
            rig.controls.request(action, index, True, armed)
            snap = rig.run(armed)
            assert snap[-1] is Outcome.CONFIRMED
            assert all(line["override"] is False for line in rig.lines())
            last = rig.controls.tick(armed).last
            assert last is not None and last.override is False


# Each action end to end


@pytest.mark.parametrize(("action", "index", "start"), RUNS)
def test_each_action_end_to_end(
    cfg: Config, tmp_path: Path, action: Action, index: int | None, start: dict[str, object]
) -> None:
    clock = FakeClock()
    fake = FakeGroundSystem(clock=clock, **start)  # type: ignore[arg-type]
    rig = _rig(cfg, tmp_path, fake=fake, clock=clock)
    rig.controls.request(action, index, False, DISARMED)
    snap = rig.controls.tick(DISARMED)
    assert snap.busy is action
    assert snap.last is not None and snap.last.outcome is Outcome.RUNNING
    assert rig.run() == [Outcome.CHECKING, Outcome.CONFIRMED]
    snap = rig.controls.tick(DISARMED)
    last = snap.last
    assert last is not None and last.helper_code == "OK" and last.finished_utc is not None
    assert last.before is not None and last.after is not None
    if "service" in start:
        assert last.before.service == start["service"]
    if "power_index" in start:
        assert last.before.power_index == start["power_index"]
    assert last.after.service == fake.service and last.after.power_index == fake.power_index
    assert snap.ground is not None and snap.ground.state == last.after
    assert [line["kind"] for line in rig.lines()] == ["intent", "result"]


def test_display_follows_readback_not_reply(cfg: Config, tmp_path: Path) -> None:
    def make(fake: FakeGroundSystem) -> Launcher:
        real = fake.launcher(helper.main)

        def launch(argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None:
            result = real(argv, timeout_s)
            assert result is not None
            body = json.loads(result[1])
            body["state"] = {"service": "failed", "adapters": 3, "power_index": 42}
            return result[0], json.dumps(body) + "\n"

        return launch

    clock = FakeClock()
    fake = FakeGroundSystem(clock=clock, power_index=9)
    rig = _rig(cfg, tmp_path, fake=fake, clock=clock, launcher=make)
    rig.controls.request(Action.SET_POWER, 1, False, DISARMED)
    assert rig.run()[-1] is Outcome.CONFIRMED
    snap = rig.controls.tick(DISARMED)
    assert snap.ground is not None
    state = snap.ground.state
    assert (state.service, state.adapters, state.power_index) == ("active", 1, 1)


def test_not_confirmed_when_the_system_ignores_the_change(cfg: Config, tmp_path: Path) -> None:
    lie = {"service": "inactive", "adapters": 1, "power_index": 1}
    rig = _rig(cfg, tmp_path, launcher=_scripted("OK", lie))
    rig.controls.request(Action.LINK_STOP, None, False, DISARMED)
    start = rig.clock.monotonic()
    assert rig.run() == [Outcome.RUNNING, Outcome.CHECKING, Outcome.NOT_CONFIRMED]
    assert rig.clock.monotonic() - start >= cfg.controls.confirm_timeout_s
    snap = rig.controls.tick(DISARMED)
    assert snap.last is not None and snap.last.after is not None
    assert snap.last.after.service == "active"
    assert snap.ground is not None and snap.ground.state.service == "active"


@pytest.mark.parametrize("code", [c for c in helper.EXIT if c != "OK"])
def test_failed_for_each_helper_code(cfg: Config, tmp_path: Path, code: str) -> None:
    rig = _rig(cfg, tmp_path, launcher=_scripted(code))
    rig.controls.request(Action.LINK_RESTART, None, False, DISARMED)
    assert rig.run() == [Outcome.RUNNING, Outcome.FAILED]
    last = rig.controls.tick(DISARMED).last
    assert last is not None and last.helper_code == code and last.after is not None
    assert rig.lines()[-1]["helper_code"] == code


def test_failed_from_the_real_helper(cfg: Config, tmp_path: Path) -> None:
    rig = _rig(cfg, tmp_path)
    rig.fake.fail_next("systemctl", "restart")
    rig.controls.request(Action.LINK_RESTART, None, False, DISARMED)
    assert rig.run()[-1] is Outcome.FAILED
    last = rig.controls.tick(DISARMED).last
    assert last is not None and last.helper_code not in (None, "OK", "LAUNCH")


@pytest.mark.parametrize("status", [126, 127, None])
def test_failed_launch(cfg: Config, tmp_path: Path, status: int | None) -> None:
    def make(fake: FakeGroundSystem) -> Launcher:
        def launch(argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None:
            return None if status is None else (status, "")

        return launch

    rig = _rig(cfg, tmp_path, launcher=make)
    rig.controls.request(Action.LINK_RESTART, None, False, DISARMED)
    assert rig.run()[-1] is Outcome.FAILED
    last = rig.controls.tick(DISARMED).last
    assert last is not None and last.helper_code == "LAUNCH"
    assert rig.fake.commands == []


def test_second_request_while_busy_is_refused(cfg: Config, tmp_path: Path) -> None:
    rig = _rig(cfg, tmp_path)
    rig.controls.request(Action.LINK_RESTART, None, False, DISARMED)
    rig.controls.request(Action.LINK_STOP, None, False, DISARMED)
    snap = rig.controls.tick(DISARMED)
    assert snap.busy is Action.LINK_RESTART
    assert snap.last is not None and snap.last.action is Action.LINK_RESTART
    assert _refused(rig)["detail"] == BUSY and _refused(rig)["action"] == "link-stop"
    assert rig.run()[-1] is Outcome.CONFIRMED
    assert len(rig.fake.launches) == 1 and rig.fake.service == "active"


# Index and age gates


@pytest.mark.parametrize(
    ("action", "index", "reason"),
    [
        (Action.SET_POWER, 2, BAD_PRESET),
        (Action.SET_POWER, None, BAD_PRESET),
        (Action.SET_POWER, True, BAD_PRESET),
        (Action.LINK_START, 1, NO_INDEX),
    ],
)
def test_index_gate(
    cfg: Config, tmp_path: Path, action: Action, index: int | None, reason: str
) -> None:
    rig = _rig(cfg, tmp_path)
    rig.controls.request(action, index, False, DISARMED)
    assert rig.run() == [Outcome.REFUSED]
    assert _refused(rig)["detail"] == reason
    assert rig.fake.launches == [] and rig.fake.commands == []


def test_expired_command_is_refused_and_logged(cfg: Config, tmp_path: Path) -> None:
    rig = _rig(cfg, tmp_path)
    age = cfg.controls.command_max_age_s + 0.5
    rig.controls.request(Action.LINK_RESTART, None, False, DISARMED, age_s=age)
    assert rig.run() == [Outcome.REFUSED]
    line = _refused(rig)
    assert line["detail"] == EXPIRED and line["outcome"] == "REFUSED"
    assert rig.fake.launches == []
    rig.controls.request(Action.LINK_RESTART, None, False, DISARMED, age_s=age - 1.0)
    assert rig.run()[-1] is Outcome.CONFIRMED


# Log


def test_intent_is_on_disk_before_the_launcher_runs(cfg: Config, tmp_path: Path) -> None:
    seen: list[list[str]] = []

    def make(fake: FakeGroundSystem) -> Launcher:
        real = fake.launcher(helper.main)
        path = tmp_path / "data" / "actions" / "actions.jsonl"

        def launch(argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None:
            lines = path.read_text(encoding="utf-8").splitlines()
            seen.append([json.loads(line)["kind"] for line in lines])
            return real(argv, timeout_s)

        return launch

    rig = _rig(cfg, tmp_path, launcher=make)
    rig.controls.request(Action.LINK_RESTART, None, False, DISARMED)
    rig.run()
    assert seen == [["intent"]]


def test_unwritable_log_refuses_the_action(cfg: Config, tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    rig = _rig(cfg, tmp_path, log_dir=blocker)
    rig.controls.request(Action.LINK_RESTART, None, False, DISARMED)
    assert rig.run() == [Outcome.REFUSED]
    snap = rig.controls.tick(DISARMED)
    assert snap.last is not None and snap.last.detail == LOG_FAILED
    assert not snap.log_ok
    assert rig.fake.launches == [] and rig.fake.commands == []


def test_log_lines_carry_the_fields_and_no_names(cfg: Config, tmp_path: Path) -> None:
    rig = _rig(cfg, tmp_path)
    rig.controls.request(Action.LINK_RESTART, None, False, DISARMED, age_s=99.0)
    rig.controls.request(Action.SET_POWER, 2, False, DISARMED)
    rig.controls.request(Action.LINK_STOP, None, False, None)
    rig.controls.request(Action.SET_POWER, 1, False, DISARMED)
    rig.run()
    rig.fake.fail_next("systemctl", "stop")
    rig.controls.request(Action.LINK_STOP, None, False, DISARMED)
    rig.run()
    lines = rig.lines()
    assert [line["kind"] for line in lines].count("result") == 2
    for line in lines:
        assert COMMON_FIELDS <= set(line), line
        if line["kind"] in ("result", "refused"):
            assert {"outcome", "detail"} <= set(line)
        if line["kind"] == "result":
            assert RESULT_FIELDS <= set(line), line
    text = rig.log.path.read_text(encoding="utf-8")
    assert "sim0" not in text and "/" not in text
    host = os.uname().nodename
    if len(host) >= 4:
        assert host not in text


# Read-back


class CountingReaders:
    """Wraps the fake's readers. Counts reads and can fail every read."""

    def __init__(self, inner: Readers) -> None:
        self.inner = inner
        self.calls = 0
        self.fail = False

    def run(self, argv: tuple[str, ...]) -> CommandResult | None:
        self.calls += 1
        return None if self.fail else self.inner.run(argv)

    def read_text(self, path: str) -> str | None:
        self.calls += 1
        return None if self.fail else self.inner.read_text(path)

    def list_dir(self, path: str) -> tuple[str, ...] | None:
        self.calls += 1
        return None if self.fail else self.inner.list_dir(path)

    def read_link(self, path: str) -> str | None:
        self.calls += 1
        return None if self.fail else self.inner.read_link(path)

    def disk_free_mb(self, path: str) -> float | None:
        return self.inner.disk_free_mb(path)

    def kernel_release(self) -> str | None:
        return self.inner.kernel_release()


def test_readback_runs_only_while_active(cfg: Config, tmp_path: Path) -> None:
    clock = FakeClock()
    fake = FakeGroundSystem(clock=clock)
    readers = CountingReaders(fake.readers)
    rig = _rig(cfg, tmp_path, fake=fake, clock=clock, readers=readers)
    for _ in range(3):
        assert rig.controls.tick(DISARMED).ground is None
        clock.advance(5.0)
    assert readers.calls == 0
    rig.controls.set_active(True)
    snap: ControlsSnapshot = rig.controls.tick(DISARMED)
    snap = rig.controls.tick(DISARMED)
    assert snap.ground is not None and not snap.ground.stale
    assert snap.ground.state.service == "active"
    rig.controls.set_active(False)
    calls = readers.calls
    clock.advance(cfg.controls.stale_after_s + 0.5)
    snap = rig.controls.tick(DISARMED)
    assert readers.calls == calls
    assert snap.ground is not None and snap.ground.stale
    assert snap.ground.age_s == pytest.approx(cfg.controls.stale_after_s + 0.5)


def test_failing_reader_gives_none_not_old_values(cfg: Config, tmp_path: Path) -> None:
    clock = FakeClock()
    fake = FakeGroundSystem(clock=clock)
    readers = CountingReaders(fake.readers)
    rig = _rig(cfg, tmp_path, fake=fake, clock=clock, readers=readers)
    rig.controls.set_active(True)
    rig.controls.tick(DISARMED)
    snap = rig.controls.tick(DISARMED)
    assert snap.ground is not None and snap.ground.state.service == "active"
    readers.fail = True
    clock.advance(cfg.controls.readback_interval_s)
    rig.controls.tick(DISARMED)
    snap = rig.controls.tick(DISARMED)
    assert snap.ground is not None and not snap.ground.stale
    state = snap.ground.state
    assert (state.service, state.adapters, state.power_index, state.mode, state.channel) == (
        None,
        None,
        None,
        None,
        None,
    )


# Threaded


def test_threaded_tick_does_not_block(cfg: Config, tmp_path: Path) -> None:
    release = threading.Event()

    def make(fake: FakeGroundSystem) -> Launcher:
        real = fake.launcher(helper.main)

        def launch(argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None:
            release.wait(0.15)
            return real(argv, timeout_s)

        return launch

    rig = _rig(cfg, tmp_path, launcher=make, threaded=True)
    try:
        rig.controls.request(Action.LINK_RESTART, None, False, DISARMED)
        began = time.monotonic()
        snap = rig.controls.tick(DISARMED)
        assert time.monotonic() - began < 0.05
        assert snap.busy is Action.LINK_RESTART
        assert snap.last is not None and snap.last.outcome is Outcome.RUNNING
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            snap = rig.controls.tick(DISARMED)
            if snap.busy is None:
                break
            time.sleep(0.01)
        assert snap.last is not None and snap.last.outcome is Outcome.CONFIRMED
        assert time.monotonic() - began >= 0.15
    finally:
        rig.controls.close()


class HeldReaders(CountingReaders):
    """The first service query takes its answer, then waits for `release`. After `changed` is
    set, the service reads "inactive": the system did not keep the change."""

    def __init__(self, inner: Readers) -> None:
        super().__init__(inner)
        self.changed = threading.Event()
        self.holding = threading.Event()
        self.release = threading.Event()
        self.held_done = threading.Event()
        self._held = False

    def run(self, argv: tuple[str, ...]) -> CommandResult | None:
        if argv[:2] != ("systemctl", "is-active"):
            return super().run(argv)
        answer = CommandResult(3, "inactive\n") if self.changed.is_set() else super().run(argv)
        if not self._held:
            self._held = True
            self.holding.set()
            self.release.wait(0.2)
            self.held_done.set()
        return answer


def test_threaded_read_from_before_the_reply_does_not_confirm(cfg: Config, tmp_path: Path) -> None:
    clock = FakeClock()
    fake = FakeGroundSystem(clock=clock)
    readers = HeldReaders(fake.readers)
    replied = threading.Event()

    def make(fake: FakeGroundSystem) -> Launcher:
        def launch(argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None:
            readers.changed.set()
            replied.set()
            return _reply("OK")

        return launch

    rig = _rig(cfg, tmp_path, fake=fake, clock=clock, readers=readers, launcher=make, threaded=True)
    try:
        rig.controls.set_active(True)
        rig.controls.tick(DISARMED)  # a periodic read starts, answers "active", and is held
        assert readers.holding.wait(0.1)
        rig.controls.request(Action.LINK_RESTART, None, False, DISARMED)
        assert replied.wait(0.1)
        time.sleep(0.01)  # the worker queues its reply
        readers.release.set()
        assert readers.held_done.wait(0.1)
        time.sleep(0.01)  # the held read queues its old state
        snap = rig.controls.tick(DISARMED)  # the reply and the old read arrive together
        assert snap.last is not None and snap.last.outcome is Outcome.CHECKING
        deadline = time.monotonic() + 0.1
        while time.monotonic() < deadline:
            snap = rig.controls.tick(DISARMED)
            if snap.ground is not None and snap.ground.state.service == "inactive":
                break
            time.sleep(0.005)
        assert snap.ground is not None and snap.ground.state.service == "inactive"
        assert snap.last is not None and snap.last.outcome is Outcome.CHECKING
    finally:
        rig.controls.close()
