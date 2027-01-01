"""Ground control data contract shared by the interlock, the service, the engine, and the GUI.

Types only. No text in these types holds an interface name, a host name, an address, or a path.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum


class Action(StrEnum):
    """The five ground controls. Each value is the command word of the root helper."""

    LINK_START = "link-start"
    LINK_STOP = "link-stop"
    LINK_RESTART = "link-restart"
    RELOAD_DRIVER = "reload-driver"
    SET_POWER = "set-power"


# The only actions that the recovery override may permit.
RECOVERY_ACTIONS: frozenset[Action] = frozenset(
    {Action.LINK_START, Action.LINK_RESTART, Action.RELOAD_DRIVER}
)


class Permit(StrEnum):
    ALLOWED = "ALLOWED"
    BLOCKED = "BLOCKED"
    OVERRIDE = "OVERRIDE ONLY"


@dataclass(frozen=True)
class Decision:
    permit: Permit
    reason: str


@dataclass(frozen=True)
class GroundState:
    """Every field is read from the system. `None` means it could not be read."""

    service: str | None
    adapters: int | None
    power_index: int | None
    mode: str | None
    channel: int | None
    read_mono: float
    read_utc: float


@dataclass(frozen=True)
class GroundView:
    state: GroundState
    age_s: float
    stale: bool


class Outcome(StrEnum):
    RUNNING = "RUNNING"
    CHECKING = "CHECKING"
    CONFIRMED = "CONFIRMED"
    NOT_CONFIRMED = "NOT CONFIRMED"
    FAILED = "FAILED"
    REFUSED = "REFUSED"


@dataclass(frozen=True)
class ActionResult:
    """One action, running or finished.

    `helper_code` is a code from the helper, or "LAUNCH". It is `None` when the helper did not run.
    """

    number: int
    action: Action
    index: int | None
    override: bool
    outcome: Outcome
    detail: str
    started_utc: float
    finished_utc: float | None
    helper_code: str | None
    before: GroundState | None
    after: GroundState | None


@dataclass(frozen=True)
class LauncherView:
    """One application launcher. `name` is "qgc" or "viewer"."""

    name: str
    label: str
    available: bool
    reason: str


# Starts the helper. Arguments: argv, timeout in seconds. Returns (exit status, stdout), or `None`
# when the helper did not start or timed out.
Launcher = Callable[[tuple[str, ...], float], tuple[int, str] | None]


@dataclass(frozen=True)
class ControlsSnapshot:
    """`permits` has one entry per `Action` value. `ground` is `None` before the first read."""

    locked: bool
    lock_text: str
    demo: bool
    permits: Mapping[str, Decision]
    ground: GroundView | None
    busy: Action | None
    last: ActionResult | None
    power_presets: tuple[int, ...]
    log_ok: bool
    launchers: tuple[LauncherView, ...] = ()
