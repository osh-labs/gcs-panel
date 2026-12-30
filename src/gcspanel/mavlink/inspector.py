"""Per-type rows, per-source sequence gaps, and a message log for decoded MAVLink."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from gcspanel.config import MavlinkConfig
from gcspanel.mavlink.decoder import decode_radio_status
from gcspanel.mavlink.types import (
    InspectorRow,
    InspectorSnapshot,
    MavMessage,
    SourceRole,
    SourceStats,
)

_RATE_WINDOW_S = 5.0
_RATE_MIN_S = 1.0
# Bounds the memory used to count dropped rows when the input is noise.
_DROPPED_LIMIT = 10_000


@dataclass
class _Row:
    first_mono: float
    last: MavMessage
    count: int = 0
    recent: deque[float] = field(default_factory=deque)

    def add(self, msg: MavMessage) -> None:
        self.last = msg
        self.count += 1
        self.recent.append(msg.t_mono)
        self._trim(msg.t_mono)

    def rate_hz(self, now_mono: float) -> float:
        self._trim(now_mono)
        period = min(_RATE_WINDOW_S, max(_RATE_MIN_S, now_mono - self.first_mono))
        return len(self.recent) / period

    def _trim(self, now_mono: float) -> None:
        while self.recent and self.recent[0] <= now_mono - _RATE_WINDOW_S:
            self.recent.popleft()


@dataclass
class _Source:
    last_seq: int
    received: int = 0
    gap_events: int = 0
    gap_messages: int = 0


class Inspector:
    def __init__(self, cfg: MavlinkConfig) -> None:
        self._max_rows = cfg.max_rows
        self._vehicle = (cfg.vehicle_sysid, cfg.vehicle_compid)
        self._radio = (cfg.radio_sysid, cfg.radio_compid)
        self._rows: dict[tuple[int, int, str], _Row] = {}
        self._dropped: set[tuple[int, int, str]] = set()
        self._sources: dict[tuple[int, int], _Source] = {}
        self._log: deque[MavMessage] = deque(maxlen=max(0, cfg.log_ring))
        self._radio_status: MavMessage | None = None

    def add(self, msg: MavMessage) -> None:
        self._log.append(msg)
        self._count_source(msg)
        # Only the radio source uses the WFB-ng meaning of these fields.
        if msg.name == "RADIO_STATUS" and (msg.sysid, msg.compid) == self._radio:
            self._radio_status = msg
        key = (msg.sysid, msg.compid, msg.name)
        row = self._rows.get(key)
        if row is None:
            if len(self._rows) >= self._max_rows:
                if len(self._dropped) < _DROPPED_LIMIT:
                    self._dropped.add(key)
                return
            row = self._rows[key] = _Row(first_mono=msg.t_mono, last=msg)
        row.add(msg)

    def _count_source(self, msg: MavMessage) -> None:
        key = (msg.sysid, msg.compid)
        source = self._sources.get(key)
        if source is None:
            source = self._sources[key] = _Source(last_seq=msg.seq)
        else:
            # A repeated number reads as 255 missing: the counter alone cannot tell the two apart.
            missing = (msg.seq - source.last_seq - 1) % 256
            if missing:
                source.gap_events += 1
                source.gap_messages += missing
            source.last_seq = msg.seq
        source.received += 1

    def snapshot(self, now_mono: float, *, bad_bytes: int = 0) -> InspectorSnapshot:
        radio = self._radio_status
        return InspectorSnapshot(
            rows=tuple(
                InspectorRow(
                    sysid=sysid,
                    compid=compid,
                    name=name,
                    msg_id=row.last.msg_id,
                    count=row.count,
                    rate_hz=row.rate_hz(now_mono),
                    age_s=_age(row.last, now_mono),
                    fields=row.last.fields,
                )
                for (sysid, compid, name), row in sorted(
                    self._rows.items(), key=lambda item: item[0]
                )
            ),
            sources=tuple(
                SourceStats(
                    sysid=key[0],
                    compid=key[1],
                    role=self._role(key),
                    received=source.received,
                    gap_events=source.gap_events,
                    gap_messages=source.gap_messages,
                )
                for key, source in sorted(self._sources.items(), key=lambda item: item[0])
            ),
            log=tuple(self._log),
            radio=None
            if radio is None
            else decode_radio_status(radio.fields, age_s=_age(radio, now_mono)),
            bad_bytes=bad_bytes,
            dropped_rows=len(self._dropped),
        )

    def _role(self, source: tuple[int, int]) -> SourceRole:
        if source == self._radio:
            return "radio"
        return "vehicle" if source == self._vehicle else "other"


def _age(msg: MavMessage, now_mono: float) -> float:
    return max(0.0, now_mono - msg.t_mono)
