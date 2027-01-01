"""Contract of gcspanel.control.interlock. Later slices (S10, S19) must keep these tests passing."""

from __future__ import annotations

import itertools

import pytest

from gcspanel.control.interlock import decide, last_known_text
from gcspanel.control.types import RECOVERY_ACTIONS, Action, Permit
from gcspanel.mavlink.types import ArmedState, ArmedView, LastKnown

ARMED, DISARMED, UNKNOWN = ArmedState.ARMED, ArmedState.DISARMED, ArmedState.UNKNOWN
ALLOWED, BLOCKED, OVERRIDE = Permit.ALLOWED, Permit.BLOCKED, Permit.OVERRIDE
UTC = 1_800_000_000.0

NEVER_SEEN = LastKnown(UNKNOWN, None)
LAST_ARMED = LastKnown(ARMED, UTC)
LAST_DISARMED = LastKnown(DISARMED, UTC)
UNTRUSTED = LastKnown(ARMED, None, store_error=True)


def view(state: ArmedState, last: LastKnown, age_s: float | None = 5.0) -> ArmedView:
    heartbeat = 0.5 if state is not UNKNOWN else None
    return ArmedView(state, heartbeat, last, age_s)


# (case, view, permit for a recovery action, permit for link-stop and set-power, reason prefix)
ROWS: list[tuple[str, ArmedView | None, Permit, Permit, str]] = [
    ("row 1: telemetry off", None, BLOCKED, BLOCKED, "telemetry is off"),
    ("row 2: armed", view(ARMED, LAST_ARMED), BLOCKED, BLOCKED, "vehicle is ARMED"),
    (
        "row 2: armed, store error",
        view(ARMED, LastKnown(ARMED, UTC, store_error=True)),
        BLOCKED,
        BLOCKED,
        "vehicle is ARMED",
    ),
    (
        "row 2: armed, last known disarmed",
        view(ARMED, LAST_DISARMED),
        BLOCKED,
        BLOCKED,
        "vehicle is ARMED",
    ),
    ("row 2: armed, never seen", view(ARMED, NEVER_SEEN), BLOCKED, BLOCKED, "vehicle is ARMED"),
    ("row 3: disarmed", view(DISARMED, LAST_DISARMED), ALLOWED, ALLOWED, "vehicle is DISARMED"),
    (
        "row 3: disarmed, store error",
        view(DISARMED, LastKnown(DISARMED, UTC, store_error=True)),
        ALLOWED,
        ALLOWED,
        "vehicle is DISARMED",
    ),
    (
        "row 4: store error, last known disarmed",
        view(UNKNOWN, LastKnown(DISARMED, UTC, store_error=True)),
        BLOCKED,
        BLOCKED,
        "armed state cannot be saved",
    ),
    (
        "row 4: store error, last known armed",
        view(UNKNOWN, LastKnown(ARMED, UTC, store_error=True)),
        BLOCKED,
        BLOCKED,
        "armed state cannot be saved",
    ),
    (
        "row 4: untrusted file",
        view(UNKNOWN, UNTRUSTED, None),
        BLOCKED,
        BLOCKED,
        "armed state cannot be saved",
    ),
    (
        "row 5: last known armed",
        view(UNKNOWN, LAST_ARMED),
        BLOCKED,
        BLOCKED,
        "last known state is ARMED",
    ),
    (
        "row 6: last known disarmed",
        view(UNKNOWN, LAST_DISARMED),
        OVERRIDE,
        BLOCKED,
        "no heartbeat",
    ),
    ("row 6: never seen", view(UNKNOWN, NEVER_SEEN, None), OVERRIDE, BLOCKED, "no heartbeat"),
]


def test_recovery_actions_are_the_three_starts() -> None:
    assert {Action.LINK_START, Action.LINK_RESTART, Action.RELOAD_DRIVER} == RECOVERY_ACTIONS


@pytest.mark.parametrize(
    ("armed", "action", "permit", "prefix"),
    [
        pytest.param(
            armed, action, recovery if action in RECOVERY_ACTIONS else other, prefix,
            id=f"{case} / {action.value}",
        )
        for (case, armed, recovery, other, prefix), action in itertools.product(ROWS, Action)
    ],
)  # fmt: skip
def test_decision_table(
    armed: ArmedView | None, action: Action, permit: Permit, prefix: str
) -> None:
    decision = decide(action, armed)
    assert decision.permit is permit
    assert decision.reason.startswith(prefix)


LAST_KNOWN = [NEVER_SEEN, LAST_ARMED, LAST_DISARMED, UNTRUSTED]
for _state in (ARMED, DISARMED):
    LAST_KNOWN.append(LastKnown(_state, UTC, store_error=True))


@pytest.mark.parametrize("action", list(Action))
@pytest.mark.parametrize("state", list(ArmedState))
@pytest.mark.parametrize("last", LAST_KNOWN)
def test_armed_never_releases_a_control(action: Action, state: ArmedState, last: LastKnown) -> None:
    decision = decide(action, view(state, last))
    if state is ARMED or last.state is ARMED:
        assert decision.permit is BLOCKED
    if decision.permit is OVERRIDE:
        assert action in RECOVERY_ACTIONS
        assert state is UNKNOWN


@pytest.mark.parametrize(
    ("armed", "text"),
    [
        (None, "telemetry is off"),
        (view(UNKNOWN, NEVER_SEEN, None), "never seen"),
        (view(UNKNOWN, LAST_DISARMED, 0.0), "last heartbeat: DISARMED, 0 s ago"),
        (view(UNKNOWN, LAST_DISARMED, 59.9), "last heartbeat: DISARMED, 59 s ago"),
        (view(UNKNOWN, LAST_DISARMED, 60.0), "last heartbeat: DISARMED, 1 min ago"),
        (view(UNKNOWN, LAST_DISARMED, 14 * 60 + 30), "last heartbeat: DISARMED, 14 min ago"),
        (view(UNKNOWN, LAST_ARMED, 3600.0), "last heartbeat: ARMED, 1 h ago"),
        (view(ARMED, LAST_ARMED, 5 * 3600 + 59 * 60), "last heartbeat: ARMED, 5 h ago"),
        (view(UNKNOWN, LAST_DISARMED, None), "last heartbeat: DISARMED, age unknown"),
        (view(UNKNOWN, UNTRUSTED, None), "last heartbeat: ARMED, age unknown"),
        (view(UNKNOWN, LAST_DISARMED, float("nan")), "last heartbeat: DISARMED, age unknown"),
    ],
)
def test_last_known_text(armed: ArmedView | None, text: str) -> None:
    assert last_known_text(armed) == text
