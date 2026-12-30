"""Deterministic WFB-ng statistics scenarios.

Written from the wire format in the plan, not from the parser, so that a misreading in one shows up
against the other. The format is [SOURCE]; the traffic, signal, and timing values are synthetic.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Literal

SCENARIOS: tuple[str, ...] = ("clean", "fec", "loss", "nosignal", "restart", "malformed")

RESTART_PERIOD = 5  # intervals between restarts when the scenario repeats forever
RESTART_DOWN_INTERVALS = 2.0
PADDED_LINE_BYTES = 65_536

type KeySet = Literal["26.11", "25.01"]
type Damage = tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class Truth:
    """What the generator did for one receive record.

    `blocks` are the FEC blocks closed in the interval, so expected fragments are `blocks * fec_n`.
    The block still open at the end of an interval is counted in the next one, which makes the
    first record after a start one block short in `frags` but not in `out`.

    With `link_dead`, blocks were transmitted and all lost, and the record shows none of it: every
    counter is 0.
    """

    stream_id: str
    blocks: int
    fec_k: int
    fec_n: int
    fragments_lost: int
    data_lost: int
    fec_recovered: int
    out_packets: int
    link_dead: bool


@dataclass(frozen=True)
class Send:
    data: bytes
    truth: Truth | None = None  # on the send that completes a receive record


@dataclass(frozen=True)
class Wait:
    seconds: float


@dataclass(frozen=True)
class Restart:
    down_seconds: float


Step = Send | Wait | Restart


@dataclass(frozen=True)
class _Stream:
    id: str
    offset: float  # position in the interval, as a fraction
    fec_k: int
    fec_n: int
    blocks_per_s: int
    payload_bytes: int
    # (data, parity) fragments lost, one pair per damaged block. The cycles alternate between
    # the entries. A block is recovered when its losses do not exceed `fec_n - fec_k`.
    recovered: tuple[Damage, ...] = ()
    unrecovered: tuple[Damage, ...] = ()


_RX = (
    _Stream(
        "video rx",
        0.12,
        8,
        12,
        40,
        1400,
        recovered=(((2, 1), (1, 3)), ((4, 0), (1, 0))),
        unrecovered=(((5, 1), (2, 1)), ((3, 2), (8, 4))),
    ),
    _Stream("mavlink rx", 0.31, 1, 2, 10, 200, recovered=(((1, 0),),), unrecovered=(((1, 1),),)),
    _Stream("tunnel rx", 0.47, 1, 2, 5, 120, recovered=(((1, 0),),), unrecovered=(((1, 1),),)),
)
_TX = (
    _Stream("mavlink tx", 0.63, 1, 2, 10, 200),
    _Stream("tunnel tx", 0.82, 1, 2, 5, 120),
)
_FRAGMENT_OVERHEAD = 60
_SESSION_BYTES = 100
_MIN_BLOCKS = 4  # leaves room for the open block and the damaged ones in short intervals


class _Totals:
    """Running totals of one service run."""

    def __init__(self) -> None:
        self._totals: dict[tuple[str, str], int] = {}

    def pairs(self, stream_id: str, counts: Mapping[str, int]) -> dict[str, list[int]]:
        pairs = {}
        for key, count in counts.items():
            total = self._totals.get((stream_id, key), 0) + count
            self._totals[stream_id, key] = total
            pairs[key] = [count, total]
        return pairs


def _line(record: object) -> bytes:
    return json.dumps(record, separators=(",", ":")).encode() + b"\n"


def settings_line(key_set: KeySet = "26.11", *, pad_bytes: int = 0) -> bytes:
    """The first line of a connection. `pad_bytes` stands in for a full configuration."""
    settings: dict[str, dict[str, Any]] = {
        "common": {
            "version": key_set,
            "log_interval": 1000,
            "wifi_channel": 165,
            "wifi_region": "US",
        }
    }
    for stream in _RX:
        name = stream.id.removesuffix(" rx")
        settings[f"gs_{name}"] = {"fec_k": stream.fec_k, "fec_n": stream.fec_n}
    if pad_bytes:
        settings["sim_padding"] = {"text": "x" * pad_bytes}
    return _line(
        {
            "type": "settings",
            "profile": "gs",
            "is_cluster": False,
            "wlans": ["sim0"],
            "settings": settings,
        }
    )


def _blocks(stream: _Stream, interval_s: float) -> int:
    return max(_MIN_BLOCKS, round(stream.blocks_per_s * interval_s))


def _antennas(received: int, cycle: int, lossy: bool) -> list[dict[str, int]]:
    entries = []
    for antenna in (0, 1):
        rssi = (-74 if lossy else -50) - 3 * antenna + cycle % 3
        snr = (9 if lossy else 30) - 2 * antenna + cycle % 3
        entries.append(
            {
                "ant": antenna,  # node 0, adapter 0
                "freq": 5825,
                "mcs": 1,
                "bw": 20,
                "pkt_recv": received,
                "rssi_min": rssi - 2,
                "rssi_avg": rssi,
                "rssi_max": rssi + 2,
                "snr_min": snr - 2,
                "snr_avg": snr,
                "snr_max": snr + 3,
            }
        )
    return entries


def _rx_record(
    stream: _Stream,
    totals: _Totals,
    *,
    kind: str,
    key_set: KeySet,
    interval_s: float,
    timestamp: float,
    cycle: int,
    first: bool,
) -> tuple[dict[str, Any], Truth]:
    k, n = stream.fec_k, stream.fec_n
    started = _blocks(stream, interval_s)
    dead = kind == "nosignal"
    if dead:
        truth = Truth(stream.id, started, k, n, started * n, started * k, 0, 0, True)
        expected = shown_lost = data_lost = received = sessions = 0
    else:
        choices = {"fec": stream.recovered, "loss": stream.unrecovered}.get(kind, ((),))
        damage = choices[cycle % len(choices)]
        fragments_lost = sum(data + parity for data, parity in damage)
        data_lost = sum(data for data, parity in damage if data + parity > n - k)
        recovered = sum(data for data, parity in damage if data + parity <= n - k)
        # The newest block is still open. Damage is always in closed blocks.
        closed = started - 1 if first else started
        out = started * k - data_lost
        truth = Truth(stream.id, closed, k, n, fragments_lost, data_lost, recovered, out, False)
        expected, shown_lost = closed * n, fragments_lost
        received = started * n - fragments_lost
        sessions = max(1, round(interval_s))

    all_bytes = received * (stream.payload_bytes + _FRAGMENT_OVERHEAD) + sessions * _SESSION_BYTES
    common = {
        "all": received + sessions,
        "all_bytes": all_bytes,
        "dec_err": 0,
        "fec_rec": truth.fec_recovered,
        "lost": data_lost,
        "bad": 0,
        "out": truth.out_packets,
        "out_bytes": truth.out_packets * stream.payload_bytes,
    }
    if key_set == "26.11":
        counts = common | {
            "session": sessions,
            "data": received,
            "uniq": received,
            "frags": expected,
            "frags_lost": shown_lost,
        }
    else:
        counts = common | {"dec_ok": received}

    record: dict[str, Any] = {
        "type": "rx",
        "timestamp": timestamp,
        "id": stream.id,
        "tx_wlan": None if dead else 0,
        "packets": totals.pairs(stream.id, counts),
        "rx_ant_stats": [] if dead else _antennas(received + sessions, cycle, kind == "loss"),
    }
    if key_set == "26.11":
        record["session"] = (
            None if dead else {"fec_type": "VDM_RS", "fec_k": k, "fec_n": n, "epoch": 0}
        )
    return record, truth


def _tx_record(
    stream: _Stream, totals: _Totals, *, interval_s: float, timestamp: float
) -> dict[str, Any]:
    blocks = _blocks(stream, interval_s)
    incoming = blocks * stream.fec_k
    injected = blocks * stream.fec_n
    counts = {
        "incoming": incoming,
        "incoming_bytes": incoming * stream.payload_bytes,
        "injected": injected,
        "injected_bytes": injected * (stream.payload_bytes + _FRAGMENT_OVERHEAD),
        "dropped": 0,
        "truncated": 0,
        "fec_timeouts": 0,
    }
    return {
        "type": "tx",
        "timestamp": timestamp,
        "id": stream.id,
        "packets": totals.pairs(stream.id, counts),
        "tx_ant_stats": [
            {
                "ant": 0xFF,
                "pkt_sent": injected,
                "pkt_drop": 0,
                "lat_min": 120,
                "lat_avg": 300,
                "lat_max": 900,
            }
        ],
        "rf_temperature": {},
    }


def _malformed(record: dict[str, Any], truth: Truth, pause: float) -> Iterator[Step]:
    """One valid receive record in an unusual form, and the bad lines that follow it."""
    if truth.stream_id == "video rx":
        line = _line(record)
        middle = len(line) // 2
        yield Send(line[:middle])
        yield Wait(pause)
        yield Send(line[middle:], truth)
        yield Send(b'{"type":"rx","id":\n')
        yield Send(b'["rx","video rx"]\n')
    elif truth.stream_id == "mavlink rx":
        yield Send(_line(record | {"sim_unknown_key": {"value": 1}}), truth)
        yield Send(b'{"type":"rx","id":"\xff\xfe"}\n')
        yield Send(_line({"type": "sim_unknown_type", "timestamp": record["timestamp"]}))
    else:
        bare = len(_line(record | {"sim_padding": ""}))
        padding = "x" * (PADDED_LINE_BYTES - bare)
        yield Send(_line(record | {"sim_padding": padding}), truth)


def scenario(
    name: str,
    *,
    key_set: KeySet = "26.11",
    interval_s: float = 1.0,
    start_utc: float = 1_800_000_000.0,
    cycles: int | None = None,
) -> Iterator[Step]:
    """Yield the steps of a scenario. One cycle is one interval, with one record per stream.

    `cycles=None` repeats forever. `restart` restarts halfway through a finite run, which needs at
    least two cycles, and every `RESTART_PERIOD` cycles in an endless one.
    """
    if name not in SCENARIOS:
        raise ValueError(f"unknown scenario {name!r}, expected one of {', '.join(SCENARIOS)}")
    if key_set not in ("26.11", "25.01"):
        raise ValueError(f"unknown key set {key_set!r}")
    if interval_s <= 0:
        raise ValueError("interval_s must be positive")
    minimum = 2 if name == "restart" else 1
    if cycles is not None and cycles < minimum:
        raise ValueError(f"scenario {name!r} needs at least {minimum} cycle(s)")
    return _steps(name, key_set, interval_s, start_utc, cycles)


def _steps(
    name: str, key_set: KeySet, interval_s: float, start_utc: float, cycles: int | None
) -> Iterator[Step]:
    totals = _Totals()
    first = True
    down = 0.0
    cycle = 0
    while cycles is None or cycle < cycles:
        if name == "restart" and cycle > 0:
            due = cycle % RESTART_PERIOD == 0 if cycles is None else cycle == cycles // 2
            if due:
                pause = RESTART_DOWN_INTERVALS * interval_s
                yield Restart(pause)
                down += pause
                totals = _Totals()
                first = True

        base = start_utc + cycle * interval_s + down
        position = 0.0
        for stream in _RX + _TX:
            yield Wait((stream.offset - position) * interval_s)
            position = stream.offset
            timestamp = round(base + position * interval_s, 6)
            if stream in _TX:
                yield Send(
                    _line(_tx_record(stream, totals, interval_s=interval_s, timestamp=timestamp))
                )
                continue
            record, truth = _rx_record(
                stream,
                totals,
                kind=name,
                key_set=key_set,
                interval_s=interval_s,
                timestamp=timestamp,
                cycle=cycle,
                first=first,
            )
            if name == "malformed":
                split_pause = 0.02 if stream.id == "video rx" else 0.0
                yield from _malformed(record, truth, split_pause * interval_s)
                position += split_pause
            else:
                yield Send(_line(record), truth)
        yield Wait((1.0 - position) * interval_s)
        first = False
        cycle += 1
