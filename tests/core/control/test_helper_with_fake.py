"""Contract: the root helper run against the fake ground system, through `HelperClient`.

The helper (Ref D) and the fake (Ref E.6) were each written from the plan's system model (Ref G),
not from each other. This file runs one against the other: every helper command, every refusal,
and every read-back path on the fake backend. It is the M3 exit evidence for that item.
No process is started; the fake's launcher runs `helper.main` in this process.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from gcspanel.clock import FakeClock
from gcspanel.config import Config, load_config
from gcspanel.control import helper
from gcspanel.control.client import HelperClient, HelperReply
from gcspanel.control.readback import expectation_met, read_ground_state
from gcspanel.control.types import Action, GroundState
from gcspanel.sim import ground
from gcspanel.sim.ground import FakeGroundSystem


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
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


def _client(fake: FakeGroundSystem, launch: str = "pkexec") -> HelperClient:
    return HelperClient(launch, launcher=fake.launcher(helper.main), timeout_s=90.0)


def _read(cfg: Config, fake: FakeGroundSystem, clock: FakeClock) -> GroundState:
    return read_ground_state(cfg, fake.readers, clock)


def test_fake_path_literals_equal_helper_constants() -> None:
    assert ground.HELPER_PATH == helper.HELPER_PATH
    assert ground.CONFIG_DIR == helper.CONFIG_DIR
    assert ground.CONFIG_PATH == helper.CONFIG_PATH
    assert ground.HELPER_COMMANDS == helper.COMMANDS
    assert ground.NET_DIR == helper.NET_DIR
    assert {str(action) for action in Action} == set(helper.COMMANDS)


@pytest.mark.parametrize("launch", ["pkexec", "sudo"])
@pytest.mark.parametrize(
    ("action", "index", "start"),
    [
        (Action.LINK_START, None, {"service": "inactive"}),
        (Action.LINK_STOP, None, {}),
        (Action.LINK_RESTART, None, {}),
        (Action.SET_POWER, 1, {"power_index": 9}),
        (Action.RELOAD_DRIVER, None, {"power_index": 9}),
    ],
)
def test_each_command_succeeds_and_reads_back(
    cfg: Config, launch: str, action: Action, index: int | None, start: dict[str, object]
) -> None:
    clock = FakeClock()
    fake = FakeGroundSystem(clock=clock, **start)  # type: ignore[arg-type]
    reply = _client(fake, launch).call(action, index)
    assert (reply.ok, reply.code, reply.exit_status) == (True, "OK", 0), reply
    assert reply.steps and all(status == 0 for _, status in reply.steps)
    after = _read(cfg, fake, clock)
    assert expectation_met(action, index, after)
    assert dict(reply.state) == {
        "service": after.service,
        "adapters": after.adapters,
        "power_index": after.power_index,
    }
    assert fake.launches[0][0] == launch


def test_set_power_reads_back_the_index(cfg: Config) -> None:
    clock = FakeClock()
    fake = FakeGroundSystem(clock=clock, power_index=1)
    fake.helper_config = fake.helper_config.replace("[1]", "[1, 20]")
    reply = _client(fake).call(Action.SET_POWER, 20)
    assert reply.ok
    assert ("iw", "dev", "sim0", "set", "txpower", "fixed", "-2000") in fake.commands
    state = _read(cfg, fake, clock)
    assert state.power_index == 20
    assert expectation_met(Action.SET_POWER, 20, state)
    assert not expectation_met(Action.SET_POWER, 1, state)


def test_reload_driver_restores_boot_power_and_monitor_mode(cfg: Config) -> None:
    clock = FakeClock()
    fake = FakeGroundSystem(clock=clock, power_index=9, boot_power_index=1)
    reply = _client(fake).call(Action.RELOAD_DRIVER)
    assert reply.ok
    assert [name for name, _ in reply.steps] == [
        "systemctl-stop",
        "modprobe-remove",
        "modprobe-load",
        "systemctl-start",
    ]
    state = _read(cfg, fake, clock)
    assert (state.service, state.adapters, state.power_index, state.mode, state.channel) == (
        "active",
        1,
        1,
        "monitor",
        165,
    )
    assert clock.monotonic() > 1000.0  # the helper waited through the fake's sleep


def test_reload_driver_from_no_adapter_recovers(cfg: Config) -> None:
    clock = FakeClock()
    fake = FakeGroundSystem(clock=clock, service="failed", adapters=0)
    before = _read(cfg, fake, clock)
    assert (before.adapters, before.service) == (0, "failed")
    reply = _client(fake).call(Action.RELOAD_DRIVER)
    assert reply.ok, reply
    after = _read(cfg, fake, clock)
    assert expectation_met(Action.RELOAD_DRIVER, None, after)
    assert after.mode == "monitor"


# Refusals: each ends before any system command, so no program runs and state is empty.


def _refused(fake: FakeGroundSystem, action: Action, index: int | None, code: str) -> HelperReply:
    reply = _client(fake).call(action, index)
    assert (reply.ok, reply.code, reply.exit_status) == (False, code, helper.EXIT[code])
    assert reply.steps == ()
    assert reply.state == {}
    assert fake.commands == []
    return reply


@pytest.mark.parametrize("index", [5, 63, 0, 64])
def test_refused_index_not_allowlisted(cfg: Config, index: int) -> None:
    fake = FakeGroundSystem(power_index=1)
    _refused(fake, Action.SET_POWER, index, "NOT_ALLOWED")
    assert fake.power_index == 1


@pytest.mark.parametrize("action", [Action.LINK_START, Action.LINK_RESTART, Action.SET_POWER])
def test_refused_two_adapters(action: Action) -> None:
    fake = FakeGroundSystem(adapters=2)
    index = 1 if action is Action.SET_POWER else None
    _refused(fake, action, index, "ADAPTER")


def test_reload_refused_with_two_adapters() -> None:
    _refused(FakeGroundSystem(adapters=2), Action.RELOAD_DRIVER, None, "ADAPTER")


@pytest.mark.parametrize("action", [Action.LINK_START, Action.SET_POWER])
def test_refused_no_adapter(action: Action) -> None:
    fake = FakeGroundSystem(service="inactive", adapters=0)
    _refused(fake, action, 1 if action is Action.SET_POWER else None, "ADAPTER")


@pytest.mark.parametrize(
    ("path", "uid", "mode"),
    [
        (helper.CONFIG_PATH, 0, 0o666),
        (helper.CONFIG_PATH, 1000, 0o644),
        (helper.CONFIG_DIR, 0, 0o775),
        (helper.HELPER_PATH, 0, 0o757),
    ],
)
def test_refused_untrusted_configuration(path: str, uid: int, mode: int) -> None:
    fake = FakeGroundSystem()
    fake.set_owner(path, uid, mode)
    _refused(fake, Action.LINK_STOP, None, "CONFIG")
    assert fake.service == "active"


def test_refused_bad_configuration() -> None:
    fake = FakeGroundSystem()
    fake.helper_config += "extra_key = 1\n"
    _refused(fake, Action.LINK_STOP, None, "CONFIG")


def test_refused_nonzero_euid() -> None:
    fake = FakeGroundSystem()
    fake.euid = 1000
    reply = _refused(fake, Action.LINK_STOP, None, "CONFIG")
    assert reply.detail == "must run as root"


# Failures injected into one system command.


@pytest.mark.parametrize(
    ("action", "start", "prefix", "met_after"),
    [
        (Action.LINK_START, {"service": "inactive"}, ("systemctl", "start"), False),
        (Action.LINK_STOP, {}, ("systemctl", "stop"), False),
        # A failed restart leaves the service as it was, which is still active.
        (Action.LINK_RESTART, {}, ("systemctl", "restart"), True),
        (Action.SET_POWER, {"power_index": 9}, ("iw",), False),
        (Action.RELOAD_DRIVER, {}, ("systemctl", "stop"), True),
        (Action.RELOAD_DRIVER, {}, ("modprobe", "88XXau_wfb"), False),
        (Action.RELOAD_DRIVER, {}, ("systemctl", "start"), False),
    ],
)
@pytest.mark.parametrize("hang", [False, True])
def test_injected_failure(
    cfg: Config,
    action: Action,
    start: dict[str, object],
    prefix: tuple[str, ...],
    met_after: bool,
    hang: bool,
) -> None:
    clock = FakeClock()
    fake = FakeGroundSystem(clock=clock, **start)  # type: ignore[arg-type]
    if hang:
        fake.hang_next(*prefix)
    else:
        fake.fail_next(*prefix, exit_status=1)
    index = 1 if action is Action.SET_POWER else None
    reply = _client(fake).call(action, index)
    code = "TIMEOUT" if hang else "COMMAND_FAILED"
    assert (reply.ok, reply.code, reply.exit_status) == (False, code, helper.EXIT[code]), reply
    assert reply.steps[-1][1] == (None if hang else 1)
    state = _read(cfg, fake, clock)
    assert expectation_met(action, index, state) is met_after
    assert set(reply.state) == {"service", "adapters", "power_index"}


@pytest.mark.parametrize("hang", [False, True])
def test_modprobe_remove_failure_restarts_the_service(cfg: Config, hang: bool) -> None:
    clock = FakeClock()
    fake = FakeGroundSystem(clock=clock)
    if hang:
        fake.hang_next("modprobe", "-r")
    else:
        fake.fail_next("modprobe", "-r")
    reply = _client(fake).call(Action.RELOAD_DRIVER)
    assert reply.code == ("TIMEOUT" if hang else "COMMAND_FAILED")
    assert [name for name, _ in reply.steps] == [
        "systemctl-stop",
        "modprobe-remove",
        "systemctl-start",
    ]
    state = _read(cfg, fake, clock)
    assert (state.service, state.adapters) == ("active", 1)


def test_adapter_does_not_return_after_reload(cfg: Config) -> None:
    clock = FakeClock()
    fake = FakeGroundSystem(clock=clock)
    fake.adapters_after_reload = 0
    reply = _client(fake).call(Action.RELOAD_DRIVER)
    assert (reply.ok, reply.code) == (False, "ADAPTER")
    assert ("systemctl", "start", ground.WORKER_SERVICE) not in fake.commands
    state = _read(cfg, fake, clock)
    assert (state.service, state.adapters) == ("inactive", 0)
    assert not expectation_met(Action.RELOAD_DRIVER, None, state)


def test_reload_stops_the_service_before_removing_the_module(cfg: Config) -> None:
    """The fake refuses `modprobe -r` while the service runs (Ref G item 6)."""
    fake = FakeGroundSystem(clock=FakeClock())
    _client(fake).call(Action.RELOAD_DRIVER)
    stop = fake.commands.index(("systemctl", "stop", ground.WORKER_SERVICE))
    remove = fake.commands.index(("modprobe", "-r", ground.MODULE))
    assert stop < remove


@pytest.mark.parametrize(
    ("status", "detail"),
    [(126, "not authorized"), (127, "helper or launcher not found"), (1, "no valid reply")],
)
def test_launch_failure_through_fake(status: int, detail: str) -> None:
    fake = FakeGroundSystem()
    fake.launch_exit = status
    reply = _client(fake).call(Action.LINK_STOP)
    assert reply == HelperReply(ok=False, code="LAUNCH", detail=detail, exit_status=status)
    assert fake.commands == []
    assert fake.service == "active"


def test_reply_never_names_an_interface_or_path() -> None:
    fake = FakeGroundSystem(adapters=2)
    replies = [_client(fake).call(Action.SET_POWER, 1)]
    fake = FakeGroundSystem()
    fake.fail_next("iw")
    replies.append(_client(fake).call(Action.SET_POWER, 1))
    for reply in replies:
        text = repr(reply)
        assert "sim" not in text and "/" not in text
