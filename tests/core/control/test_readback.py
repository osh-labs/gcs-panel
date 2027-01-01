"""Read-back of the ground state through the unprivileged readers."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from gcspanel.clock import FakeClock
from gcspanel.config import Config, load_config
from gcspanel.control.readback import expectation_met, read_ground_state
from gcspanel.control.types import Action, GroundState
from gcspanel.sim.ground import FakeGroundSystem
from gcspanel.system.readers import CommandResult, is_allowed_command


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    base = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path).config
    return dataclasses.replace(
        base, preflight=dataclasses.replace(base.preflight, interface_glob="sim*")
    )


class Broken:
    """Readers whose sources fail one by one, by returning None or by raising."""

    def __init__(self, system: FakeGroundSystem, fail: set[str], *, raising: bool) -> None:
        self._inner = system.readers
        self._fail = fail
        self._raising = raising
        self.commands: list[tuple[str, ...]] = []

    def _broken(self, name: str) -> bool:
        if name in self._fail and self._raising:
            raise OSError("reader failed")
        return name in self._fail

    def run(self, argv: tuple[str, ...]) -> CommandResult | None:
        self.commands.append(argv)
        assert is_allowed_command(argv)
        return None if self._broken(argv[0]) else self._inner.run(argv)

    def read_text(self, path: str) -> str | None:
        return None if self._broken("read_text") else self._inner.read_text(path)

    def list_dir(self, path: str) -> tuple[str, ...] | None:
        return None if self._broken("list_dir") else self._inner.list_dir(path)

    def read_link(self, path: str) -> str | None:
        return self._inner.read_link(path)

    def disk_free_mb(self, path: str) -> float | None:
        return None

    def kernel_release(self) -> str | None:
        return None


def _fields(state: GroundState) -> tuple[object, ...]:
    return (state.service, state.adapters, state.power_index, state.mode, state.channel)


def test_each_field_from_the_fake(cfg: Config) -> None:
    clock = FakeClock()
    fake = FakeGroundSystem(power_index=7, channel=161)
    state = read_ground_state(cfg, fake.readers, clock)
    assert _fields(state) == ("active", 1, 7, "monitor", 161)
    assert (state.read_mono, state.read_utc) == (clock.monotonic(), clock.utc())


def test_stopped_service_and_no_adapter(cfg: Config) -> None:
    fake = FakeGroundSystem(service="inactive", adapters=0)
    state = read_ground_state(cfg, fake.readers, FakeClock())
    assert _fields(state) == ("inactive", 0, 1, None, None)


def test_two_adapters_give_no_mode_or_channel(cfg: Config) -> None:
    fake = FakeGroundSystem(adapters=2)
    state = read_ground_state(cfg, fake.readers, FakeClock())
    assert _fields(state) == ("active", 2, 1, None, None)


def test_other_glob_counts_nothing(cfg: Config) -> None:
    other = dataclasses.replace(
        cfg, preflight=dataclasses.replace(cfg.preflight, interface_glob="wl*")
    )
    state = read_ground_state(other, FakeGroundSystem().readers, FakeClock())
    assert state.adapters == 0


@pytest.mark.parametrize("raising", [False, True])
@pytest.mark.parametrize(
    ("fail", "expected"),
    [
        ({"systemctl"}, (None, 1, 1, "monitor", 165)),
        ({"list_dir"}, ("active", None, 1, None, None)),
        ({"read_text"}, ("active", 1, None, "monitor", 165)),
        ({"iw"}, ("active", 1, 1, None, None)),
        ({"systemctl", "list_dir", "read_text", "iw"}, (None, None, None, None, None)),
    ],
)
def test_field_none_when_its_reader_fails(
    cfg: Config, fail: set[str], expected: tuple[object, ...], raising: bool
) -> None:
    readers = Broken(FakeGroundSystem(), fail, raising=raising)
    assert _fields(read_ground_state(cfg, readers, FakeClock())) == expected


def test_unallowed_unit_is_not_run(cfg: Config) -> None:
    bad = dataclasses.replace(
        cfg, preflight=dataclasses.replace(cfg.preflight, worker_service="-x")
    )
    readers = Broken(FakeGroundSystem(), set(), raising=False)
    state = read_ground_state(bad, readers, FakeClock())
    assert state.service is None
    assert all(argv[0] != "systemctl" for argv in readers.commands)


def test_no_interface_name_in_any_field(cfg: Config) -> None:
    for adapters in (0, 1, 2):
        state = read_ground_state(cfg, FakeGroundSystem(adapters=adapters).readers, FakeClock())
        assert all("sim" not in str(value) for value in dataclasses.astuple(state))


def _state(**over: object) -> GroundState:
    base: dict[str, object] = {
        "service": "active",
        "adapters": 1,
        "power_index": 1,
        "mode": "monitor",
        "channel": 165,
        "read_mono": 0.0,
        "read_utc": 0.0,
    }
    base.update(over)
    return GroundState(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("action", "index", "state", "met"),
    [
        (Action.LINK_START, None, _state(), True),
        (Action.LINK_START, None, _state(service="failed"), False),
        (Action.LINK_RESTART, None, _state(), True),
        (Action.LINK_RESTART, None, _state(service=None), False),
        (Action.LINK_STOP, None, _state(service="inactive"), True),
        (Action.LINK_STOP, None, _state(), False),
        (Action.SET_POWER, 5, _state(power_index=5), True),
        (Action.SET_POWER, 5, _state(power_index=1), False),
        (Action.SET_POWER, None, _state(power_index=None), False),
        (Action.RELOAD_DRIVER, None, _state(), True),
        (Action.RELOAD_DRIVER, None, _state(adapters=0), False),
        (Action.RELOAD_DRIVER, None, _state(service="inactive"), False),
    ],
)
def test_expectation_met(action: Action, index: int | None, state: GroundState, met: bool) -> None:
    assert expectation_met(action, index, state) is met
