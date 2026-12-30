"""MAVLink data contract shared by the decoder, the inspector, the engine, and the GUI.

This module does not import pymavlink, so the GUI can use it without loading the parser.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

type SourceRole = Literal["vehicle", "radio", "other"]


class ArmedState(StrEnum):
    ARMED = "ARMED"
    DISARMED = "DISARMED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class LastKnown:
    """The last state a vehicle heartbeat reported. `UNKNOWN` means never seen."""

    state: ArmedState
    t_utc: float | None
    store_error: bool = False


@dataclass(frozen=True)
class ArmedView:
    state: ArmedState
    heartbeat_age_s: float | None
    last_known: LastKnown
    last_known_age_s: float | None


@dataclass(frozen=True)
class MavMessage:
    """One decoded message.

    `fields` is a plain dict of JSON-safe values: NaN and infinity are `None`, arrays are tuples,
    character fields are text, and raw bytes are a hex string. Treat it as read-only.
    """

    t_mono: float
    t_utc: float
    sysid: int
    compid: int
    seq: int
    msg_id: int
    name: str
    fields: Mapping[str, object]


@dataclass(frozen=True)
class InspectorRow:
    sysid: int
    compid: int
    name: str
    msg_id: int
    count: int
    rate_hz: float
    age_s: float
    fields: Mapping[str, object]


@dataclass(frozen=True)
class SourceStats:
    """Counts for one source. Sequence gaps are not a packet loss measurement."""

    sysid: int
    compid: int
    role: SourceRole
    received: int
    gap_events: int
    gap_messages: int


@dataclass(frozen=True)
class RadioStatusView:
    rssi_dbm: int | None
    remrssi_dbm: int | None
    noise_dbm: int | None
    link_lost: bool
    link_jammed: bool
    rxerrors: int
    fixed: int
    age_s: float


@dataclass(frozen=True)
class InspectorSnapshot:
    """`rows` and `sources` have a stable order. `log` is in arrival order, oldest first."""

    rows: tuple[InspectorRow, ...]
    sources: tuple[SourceStats, ...]
    log: tuple[MavMessage, ...]
    radio: RadioStatusView | None
    bad_bytes: int
    dropped_rows: int


@dataclass(frozen=True)
class TelemetrySnapshot:
    armed: ArmedView
    inspector: InspectorSnapshot
    listener_ok: bool
    listener_detail: str
    datagrams: int
