"""Which ground controls the armed state permits (PRD 6.6, rules 2 and 3).

Pure functions. The first matching row wins:

1. No armed view (telemetry is off): every action is blocked.
2. State ARMED: every action is blocked.
3. State DISARMED: every action is allowed.
4. State UNKNOWN and the last known state cannot be saved: every action is blocked.
5. State UNKNOWN and the last known state is ARMED: every action is blocked.
6. State UNKNOWN and the last known state is DISARMED or never seen: a recovery action is
   permitted only through the override, and every other action is blocked.

ARMED and DISARMED mean a heartbeat not older than the heartbeat timeout; the tracker reports
UNKNOWN after that. A DISARMED view whose last known state says ARMED cannot come from the
tracker, and it is blocked as row 5, so that no input releases a control for an ARMED state.
"""

from __future__ import annotations

import math

from gcspanel.control.types import RECOVERY_ACTIONS, Action, Decision, Permit
from gcspanel.mavlink.types import ArmedState, ArmedView

_TELEMETRY_OFF = "telemetry is off; the armed state cannot be read"
_ARMED = "vehicle is ARMED"
_DISARMED = "vehicle is DISARMED"
_STORE_ERROR = "armed state cannot be saved; a restart could not tell an armed vehicle"
_LAST_ARMED = "last known state is ARMED; waiting for a heartbeat"
_NO_HEARTBEAT_OVERRIDE = "no heartbeat; recovery only through the override"
_NO_HEARTBEAT_BLOCKED = "no heartbeat; blocked until a heartbeat shows DISARMED"


def decide(action: Action, armed: ArmedView | None) -> Decision:
    """The permit for `action` under the armed view. Never raises for a valid action."""
    if armed is None:
        return Decision(Permit.BLOCKED, _TELEMETRY_OFF)
    if armed.state is ArmedState.ARMED:
        return Decision(Permit.BLOCKED, _ARMED)
    last = armed.last_known
    if armed.state is ArmedState.DISARMED:
        if last.state is ArmedState.ARMED:
            return Decision(Permit.BLOCKED, _LAST_ARMED)
        return Decision(Permit.ALLOWED, _DISARMED)
    if last.store_error:
        return Decision(Permit.BLOCKED, _STORE_ERROR)
    if last.state is ArmedState.ARMED:
        return Decision(Permit.BLOCKED, _LAST_ARMED)
    if action in RECOVERY_ACTIONS:
        return Decision(Permit.OVERRIDE, _NO_HEARTBEAT_OVERRIDE)
    return Decision(Permit.BLOCKED, _NO_HEARTBEAT_BLOCKED)


def last_known_text(armed: ArmedView | None) -> str:
    """For example "last heartbeat: DISARMED, 14 min ago", or "never seen"."""
    if armed is None:
        return "telemetry is off"
    last = armed.last_known
    if last.state is ArmedState.UNKNOWN:
        return "never seen"
    return f"last heartbeat: {last.state.value}, {_age_text(armed.last_known_age_s)}"


def _age_text(age_s: float | None) -> str:
    if age_s is None or not math.isfinite(age_s) or age_s < 0:
        return "age unknown"
    if age_s < 60:
        return f"{int(age_s)} s ago"
    if age_s < 3600:
        return f"{int(age_s // 60)} min ago"
    return f"{int(age_s // 3600)} h ago"
