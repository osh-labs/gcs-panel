"""Contract of gcspanel.control.types. Later slices must keep these tests passing."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, fields
from enum import StrEnum
from typing import Any

import pytest

from gcspanel.control.types import (
    RECOVERY_ACTIONS,
    Action,
    ActionResult,
    ControlsSnapshot,
    Decision,
    GroundState,
    GroundView,
    Launcher,
    LauncherView,
    Outcome,
    Permit,
)

DECISION = Decision(permit=Permit.BLOCKED, reason="Vehicle is armed")
STATE = GroundState(
    service="active",
    adapters=2,
    power_index=20,
    mode="monitor",
    channel=165,
    read_mono=10.0,
    read_utc=1000.0,
)
VIEW = GroundView(state=STATE, age_s=0.5, stale=False)
RESULT = ActionResult(
    number=1,
    action=Action.SET_POWER,
    index=20,
    override=False,
    outcome=Outcome.CONFIRMED,
    detail="",
    started_utc=1000.0,
    finished_utc=1001.0,
    helper_code="OK",
    before=None,
    after=STATE,
)
LAUNCHER_VIEW = LauncherView(name="qgc", label="QGroundControl", available=True, reason="")
SNAPSHOT = ControlsSnapshot(
    locked=False,
    lock_text="",
    demo=True,
    permits={action.value: DECISION for action in Action},
    ground=VIEW,
    busy=None,
    last=RESULT,
    power_presets=(10, 20),
    log_ok=True,
)

FIELD_NAMES: list[tuple[Any, str]] = [
    (DECISION, "permit reason"),
    (STATE, "service adapters power_index mode channel read_mono read_utc"),
    (VIEW, "state age_s stale"),
    (
        RESULT,
        "number action index override outcome detail started_utc finished_utc helper_code"
        " before after",
    ),
    (LAUNCHER_VIEW, "name label available reason"),
    (
        SNAPSHOT,
        "locked lock_text demo permits ground busy last power_presets log_ok launchers",
    ),
]


def test_action_values_are_the_helper_command_words() -> None:
    assert {a.name: a.value for a in Action} == {
        "LINK_START": "link-start",
        "LINK_STOP": "link-stop",
        "LINK_RESTART": "link-restart",
        "RELOAD_DRIVER": "reload-driver",
        "SET_POWER": "set-power",
    }


def test_recovery_actions_exclude_stop_and_power() -> None:
    assert isinstance(RECOVERY_ACTIONS, frozenset)
    assert set(RECOVERY_ACTIONS) == {"link-start", "link-restart", "reload-driver"}


@pytest.mark.parametrize(
    ("enum", "expected"),
    [
        (Permit, {"ALLOWED": "ALLOWED", "BLOCKED": "BLOCKED", "OVERRIDE": "OVERRIDE ONLY"}),
        (
            Outcome,
            {
                "RUNNING": "RUNNING",
                "CHECKING": "CHECKING",
                "CONFIRMED": "CONFIRMED",
                "NOT_CONFIRMED": "NOT CONFIRMED",
                "FAILED": "FAILED",
                "REFUSED": "REFUSED",
            },
        ),
    ],
)
def test_enum_values_are_the_display_text(enum: type[StrEnum], expected: dict[str, str]) -> None:
    assert {member.name: str(member) for member in enum} == expected


@pytest.mark.parametrize(("instance", "names"), FIELD_NAMES, ids=lambda v: type(v).__name__)
def test_fields_and_frozen(instance: Any, names: str) -> None:
    assert [f.name for f in fields(instance)] == names.split()
    first = names.split()[0]
    with pytest.raises(FrozenInstanceError):
        setattr(instance, first, getattr(instance, first))


def test_launchers_default_to_empty() -> None:
    assert SNAPSHOT.launchers == ()


def test_unread_ground_state_is_none() -> None:
    state = GroundState(
        service=None,
        adapters=None,
        power_index=None,
        mode=None,
        channel=None,
        read_mono=0.0,
        read_utc=0.0,
    )
    assert state.power_index is None


def test_launcher_signature() -> None:
    def launch(argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None:
        return (0, argv[0]) if timeout_s > 0 else None

    launcher: Launcher = launch
    assert launcher(("helper",), 1.0) == (0, "helper")
    assert launcher(("helper",), 0.0) is None
