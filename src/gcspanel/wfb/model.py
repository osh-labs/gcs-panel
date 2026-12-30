"""WFB-ng statistics records, tolerant parsing, metrics, stream state, and antenna rules.

The wire format is known from the upstream source only [SOURCE]. A key may be missing, so every
missing or malformed value becomes `None` or an absent mapping key, never 0.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType

# `rx` counters that 26.11 sends and 25.01 does not [SOURCE].
_RX_KEYS_26 = frozenset({"frags", "frags_lost", "session", "data", "uniq"})
# The antenna id is the widest integer on the wire. A larger value is not a real one.
_INT_LIMIT = 1 << 64
_GAP_INTERVALS = 1.5


@dataclass(frozen=True)
class AntennaEntry:
    """Receive statistics for one `(ant, freq, mcs, bw)`. SNR 0 on the wire is `None` here."""

    ant: int
    freq: int | None
    mcs: int | None
    bw: int | None
    pkt_recv: int | None
    rssi_min: int | None
    rssi_avg: int | None
    rssi_max: int | None
    snr_min: int | None
    snr_avg: int | None
    snr_max: int | None

    @property
    def adapter_index(self) -> int:
        return (self.ant >> 8) & 0xFF

    @property
    def antenna_index(self) -> int:
        return self.ant & 0xFF

    @property
    def remote_addr(self) -> int:
        """Address of a remote receiver node, 0 for a local adapter."""
        return self.ant >> 32


@dataclass(frozen=True)
class SessionInfo:
    fec_type: str | None
    fec_k: int | None
    fec_n: int | None


@dataclass(frozen=True)
class RxRecord:
    """`interval` and `total` hold the first and second element of each counter pair.

    `session_reported` is false when the server does not say whether a session exists (25.01).
    """

    stream_id: str
    timestamp: float | None
    interval: Mapping[str, int]
    total: Mapping[str, int]
    antennas: tuple[AntennaEntry, ...]
    session: SessionInfo | None
    session_reported: bool


@dataclass(frozen=True)
class TxAntennaEntry:
    """Transmit statistics for one antenna id. Latencies are microseconds."""

    ant: int
    pkt_sent: int | None
    pkt_drop: int | None
    lat_min: int | None
    lat_avg: int | None
    lat_max: int | None


@dataclass(frozen=True)
class TxRecord:
    stream_id: str
    timestamp: float | None
    interval: Mapping[str, int]
    total: Mapping[str, int]
    antennas: tuple[TxAntennaEntry, ...]


@dataclass(frozen=True)
class SettingsRecord:
    """`raw` is the whole record. It may hold private values, so it is left out of `repr`."""

    raw: Mapping[str, object] = field(repr=False)
    version: str | None
    log_interval_ms: int | None
    channel: int | None
    region: str | None


@dataclass(frozen=True)
class UnknownRecord:
    record_type: str | None


@dataclass(frozen=True)
class ParseError:
    """`reason` never quotes the line, which may hold private settings."""

    reason: str


Parsed = RxRecord | TxRecord | SettingsRecord | UnknownRecord | ParseError


def parse_line(line: bytes) -> Parsed:
    """Parse one line from the statistics socket. Never raises."""
    try:
        text = line.decode("utf-8")
    except UnicodeDecodeError:
        return ParseError("not valid UTF-8")
    try:
        obj = json.loads(text)
    except (ValueError, RecursionError):
        return ParseError("not valid JSON")
    if not isinstance(obj, dict):
        return ParseError("not a JSON object")

    record_type = _str(obj.get("type"))
    if record_type == "settings":
        return _parse_settings(obj)
    if record_type not in ("rx", "tx"):
        return UnknownRecord(record_type)
    stream_id = _str(obj.get("id"))
    if stream_id is None:
        return ParseError(f"{record_type} record without a stream id")
    return _parse_rx(obj, stream_id) if record_type == "rx" else _parse_tx(obj, stream_id)


def _parse_settings(obj: dict[str, object]) -> SettingsRecord:
    common = _dict(_dict(obj.get("settings")).get("common"))
    return SettingsRecord(
        raw=MappingProxyType(obj),
        version=_str(common.get("version")),
        log_interval_ms=_int(common.get("log_interval")),
        channel=_int(common.get("wifi_channel")),
        region=_str(common.get("wifi_region")),
    )


def _parse_rx(obj: dict[str, object], stream_id: str) -> RxRecord:
    interval, total = _counters(obj.get("packets"))
    antennas = []
    for item in _entries(obj.get("rx_ant_stats")):
        ant = _count(item.get("ant"))
        if ant is None:
            continue
        antennas.append(
            AntennaEntry(
                ant=ant,
                freq=_int(item.get("freq")),
                mcs=_int(item.get("mcs")),
                bw=_int(item.get("bw")),
                pkt_recv=_count(item.get("pkt_recv")),
                rssi_min=_int(item.get("rssi_min")),
                rssi_avg=_int(item.get("rssi_avg")),
                rssi_max=_int(item.get("rssi_max")),
                snr_min=_int(item.get("snr_min")) or None,
                snr_avg=_int(item.get("snr_avg")) or None,
                snr_max=_int(item.get("snr_max")) or None,
            )
        )

    # `session` is a 26.11 feature. The key is ignored when no 26.11 counter came with it.
    session: SessionInfo | None = None
    session_reported = False
    if "session" in obj and not _RX_KEYS_26.isdisjoint(interval):
        value = obj["session"]
        if isinstance(value, dict):
            session = SessionInfo(
                fec_type=_str(value.get("fec_type")),
                fec_k=_int(value.get("fec_k")),
                fec_n=_int(value.get("fec_n")),
            )
        # Any other type is malformed and says nothing about the session.
        session_reported = value is None or session is not None

    return RxRecord(
        stream_id=stream_id,
        timestamp=_timestamp(obj.get("timestamp")),
        interval=interval,
        total=total,
        antennas=tuple(antennas),
        session=session,
        session_reported=session_reported,
    )


def _parse_tx(obj: dict[str, object], stream_id: str) -> TxRecord:
    interval, total = _counters(obj.get("packets"))
    antennas = []
    for item in _entries(obj.get("tx_ant_stats")):
        ant = _count(item.get("ant"))
        if ant is None:
            continue
        antennas.append(
            TxAntennaEntry(
                ant=ant,
                pkt_sent=_count(item.get("pkt_sent")),
                pkt_drop=_count(item.get("pkt_drop")),
                lat_min=_int(item.get("lat_min")),
                lat_avg=_int(item.get("lat_avg")),
                lat_max=_int(item.get("lat_max")),
            )
        )
    return TxRecord(
        stream_id=stream_id,
        timestamp=_timestamp(obj.get("timestamp")),
        interval=interval,
        total=total,
        antennas=tuple(antennas),
    )


def _str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or abs(value) >= _INT_LIMIT:
        return None
    return value


def _count(value: object) -> int | None:
    number = _int(value)
    return None if number is None or number < 0 else number


def _timestamp(value: object) -> float | None:
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    number = _int(value)
    return None if number is None else float(number)


def _dict(value: object) -> dict[str, object]:
    return value if isinstance(value, dict) else {}


def _entries(value: object) -> list[dict[str, object]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _counters(value: object) -> tuple[Mapping[str, int], Mapping[str, int]]:
    """Split `[per-interval, total]` pairs. A malformed pair is left out of both mappings."""
    interval: dict[str, int] = {}
    total: dict[str, int] = {}
    for key, pair in _dict(value).items():
        if not isinstance(pair, list) or len(pair) != 2:
            continue
        first, second = _count(pair[0]), _count(pair[1])
        if first is not None and second is not None:
            interval[key] = first
            total[key] = second
    return MappingProxyType(interval), MappingProxyType(total)


@dataclass(frozen=True)
class RxMetrics:
    """Values for one interval. Losses are fractions from 0 to 1."""

    loss_before_fec: float | None
    loss_after_fec: float | None
    fec_recovered: int | None
    errors: int | None
    out_bitrate_bps: float | None
    interval_s: float
    interval_assumed: bool


def resolve_interval(settings: SettingsRecord | None, default_ms: int) -> tuple[float, bool]:
    """Statistics interval in seconds, and whether it is the assumed default."""
    reported = None if settings is None else settings.log_interval_ms
    if reported is None or reported <= 0:
        return default_ms / 1000, True
    return reported / 1000, False


def rx_metrics(rec: RxRecord, *, interval_s: float, interval_assumed: bool) -> RxMetrics:
    """Metrics from the per-interval counters only, so a counter reset does not affect them."""
    get = rec.interval.get
    # `frags` is the number expected, so it is the whole denominator [SOURCE].
    frags, frags_lost = get("frags"), get("frags_lost")
    out, lost = get("out"), get("lost")
    error_counts = [n for n in (get("dec_err"), get("bad")) if n is not None]
    out_bytes = get("out_bytes")
    return RxMetrics(
        loss_before_fec=_ratio(frags_lost, frags),
        loss_after_fec=None if out is None or lost is None else _ratio(lost, out + lost),
        fec_recovered=get("fec_rec"),
        errors=sum(error_counts) if error_counts else None,
        out_bitrate_bps=None if out_bytes is None else out_bytes * 8 / interval_s,
        interval_s=interval_s,
        interval_assumed=interval_assumed,
    )


def _ratio(part: int | None, whole: int | None) -> float | None:
    return None if part is None or not whole else part / whole


def is_gap(prev_timestamp: float | None, timestamp: float | None, interval_s: float) -> bool:
    """Whether records are missing between two timestamps. A backward step is not a gap."""
    if prev_timestamp is None or timestamp is None:
        return False
    return timestamp - prev_timestamp > _GAP_INTERVALS * interval_s


class RxState(StrEnum):
    DISCONNECTED = "DISCONNECTED"
    STALE = "STALE"
    NO_SIGNAL = "NO SIGNAL"
    NO_SESSION = "NO SESSION"
    ERRORS = "ERRORS"
    NO_OUTPUT = "NO OUTPUT"
    LOSS = "LOSS"
    FEC_ACTIVE = "FEC ACTIVE"
    OK = "OK"
    UNKNOWN = "UNKNOWN"


class TxState(StrEnum):
    DISCONNECTED = "DISCONNECTED"
    STALE = "STALE"
    DROPPING = "DROPPING"
    IDLE = "IDLE"
    OK = "OK"
    UNKNOWN = "UNKNOWN"


def rx_state(
    *,
    connected: bool,
    record: RxRecord | None,
    age_s: float | None,
    stale_after_s: float,
    metrics: RxMetrics | None,
) -> RxState:
    """State of a receive stream. The first matching rule wins.

    `age_s` is the time since the last record, or since the connection opened if there is none.
    """
    if not connected:
        return RxState.DISCONNECTED
    if age_s is None or age_s > stale_after_s:
        return RxState.STALE
    if record is None or "all" not in record.interval:
        return RxState.UNKNOWN
    if record.interval["all"] == 0:
        return RxState.NO_SIGNAL
    if record.session_reported and record.session is None:
        return RxState.NO_SESSION

    out = record.interval.get("out")
    if out == 0:
        errors = None if metrics is None else metrics.errors
        return RxState.ERRORS if errors else RxState.NO_OUTPUT

    loss_after = None if metrics is None else metrics.loss_after_fec
    if metrics is None or out is None or loss_after is None:
        return RxState.UNKNOWN
    if loss_after > 0:
        return RxState.LOSS
    if metrics.fec_recovered or metrics.loss_before_fec:
        return RxState.FEC_ACTIVE
    return RxState.OK


def tx_state(
    *,
    connected: bool,
    record: TxRecord | None,
    age_s: float | None,
    stale_after_s: float,
) -> TxState:
    """State of a transmit stream. The first matching rule wins."""
    if not connected:
        return TxState.DISCONNECTED
    if age_s is None or age_s > stale_after_s:
        return TxState.STALE
    if record is None:
        return TxState.UNKNOWN
    injected, dropped = record.interval.get("injected"), record.interval.get("dropped")
    if dropped:
        return TxState.DROPPING
    if injected == 0:
        return TxState.IDLE
    if injected is None or dropped is None:
        return TxState.UNKNOWN
    return TxState.OK


@dataclass(frozen=True)
class AntennaView:
    adapter_index: int
    antenna_index: int
    remote_addr: int
    entry: AntennaEntry


def antenna_views(rec: RxRecord) -> tuple[AntennaView, ...]:
    """One view per antenna, in id order, from its entry with the highest `pkt_recv`.

    Adapters with the same index on different receiver nodes are different adapters.
    """
    chosen: dict[tuple[int, int, int], AntennaEntry] = {}
    for entry in rec.antennas:
        key = (entry.remote_addr, entry.adapter_index, entry.antenna_index)
        current = chosen.get(key)
        if current is None or _received(entry) > _received(current):
            chosen[key] = entry
    return tuple(
        AntennaView(adapter, antenna, remote, entry)
        for (remote, adapter, antenna), entry in sorted(chosen.items(), key=lambda kv: kv[0])
    )


def _received(entry: AntennaEntry) -> int:
    return -1 if entry.pkt_recv is None else entry.pkt_recv


def best_antenna(views: Sequence[AntennaView]) -> AntennaView | None:
    """The view with the highest `rssi_avg` among those that received packets."""
    best: AntennaView | None = None
    best_rssi = -math.inf
    for view in views:
        rssi = view.entry.rssi_avg
        if view.entry.pkt_recv and rssi is not None and rssi > best_rssi:
            best, best_rssi = view, rssi
    return best


def linear_mean_db(values: Iterable[float]) -> float | None:
    """Mean of decibel values, taken in the linear domain. `None` for no values."""
    items = list(values)
    if not items:
        return None
    # Relative to the peak, no power of ten can overflow and the sum is never 0.
    peak = max(items)
    return peak + 10 * math.log10(math.fsum(10 ** ((v - peak) / 10) for v in items) / len(items))


def channel_to_freq_mhz(channel: int) -> int | None:
    """Center frequency of a 2.4 GHz or 5 GHz channel, `None` for any other number."""
    if 1 <= channel <= 13:
        return 2407 + 5 * channel
    if channel == 14:
        return 2484
    if 32 <= channel <= 177:
        return 5000 + 5 * channel
    return None
