"""Air unit data contract shared by the transport, the bench service, the engine, and the GUI.

Types only. The panel runs the five `RemoteOp` operations on the air unit and nothing else.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal, Protocol

from gcspanel.control.types import Decision


class Connection(StrEnum):
    NOT_CONFIGURED = "NOT CONFIGURED"
    CONNECTED = "CONNECTED"
    UNREACHABLE = "UNREACHABLE"
    AUTH_FAILED = "AUTH FAILED"
    HOST_KEY = "HOST KEY MISMATCH"
    ERROR = "ERROR"


@dataclass(frozen=True)
class ReadFiles:
    pass


@dataclass(frozen=True)
class Backup:
    pass


@dataclass(frozen=True)
class SetKey:
    key: str
    value: int


@dataclass(frozen=True)
class Apply:
    pass


@dataclass(frozen=True)
class Restore:
    pass


RemoteOp = ReadFiles | Backup | SetKey | Apply | Restore


@dataclass(frozen=True)
class RemoteResult:
    """`exit_status` is that of the remote command, or `None` when it did not run.

    Only `ReadFiles` uses `stdout`. It is never logged and never shown, so the repr leaves it out.
    """

    connection: Connection
    exit_status: int | None
    stdout: bytes = field(repr=False)


class Transport(Protocol):
    def run(self, op: RemoteOp) -> RemoteResult:
        """Run one operation. Never raises: a failure is a `RemoteResult`."""
        ...


@dataclass(frozen=True)
class AirFiles:
    """The air unit files, reduced to what may be shown.

    `wfb` and `telemetry` hold display keys only, and `hidden` counts the keys left out.
    `channel` and `power_index` are the two writable keys.
    """

    wfb: Mapping[str, str]
    telemetry: Mapping[str, str]
    hidden: int
    channel: int | None
    power_index: int | None
    has_backup: bool
    backup_channel: int | None
    backup_power_index: int | None
    uptime_s: float | None
    read_mono: float
    read_utc: float


class BenchOp(StrEnum):
    READ = "read"
    SET_POWER = "set-power"
    SET_CHANNEL = "set-channel"
    RESTORE = "restore"


class BenchOutcome(StrEnum):
    RUNNING = "RUNNING"
    CONFIRMED = "CONFIRMED"
    FILE_ONLY = "FILE ONLY"
    NOT_CONFIRMED = "NOT CONFIRMED"
    NO_READBACK = "NO READ-BACK"
    FAILED = "FAILED"
    REFUSED = "REFUSED"


@dataclass(frozen=True)
class JobStep:
    name: str
    state: Literal["pending", "running", "done", "failed", "skipped"]
    detail: str


@dataclass(frozen=True)
class BenchResult:
    """One bench operation, running or finished.

    `file_value` is the value read from the file after the operation. `ground_note` says in words
    what the ground side observed.
    """

    number: int
    op: BenchOp
    value: int | None
    outcome: BenchOutcome
    detail: str
    steps: tuple[JobStep, ...]
    started_utc: float
    finished_utc: float | None
    file_value: int | None
    ground_note: str


@dataclass(frozen=True)
class BenchSnapshot:
    """`gate` is ALLOWED or BLOCKED, with the reason. It is never OVERRIDE ONLY."""

    locked: bool
    lock_text: str
    demo: bool
    configured: bool
    gate: Decision
    props_off: bool
    connection: Connection
    connection_age_s: float | None
    files: AirFiles | None
    files_age_s: float | None
    files_stale: bool
    busy: BenchOp | None
    last: BenchResult | None
    channel_allowlist: tuple[int, ...]
    power_allowlist: tuple[int, ...]
    log_ok: bool
