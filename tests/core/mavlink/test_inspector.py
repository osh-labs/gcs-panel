from __future__ import annotations

from collections.abc import Mapping

import pytest

from gcspanel.clock import FakeClock
from gcspanel.config import MavlinkConfig
from gcspanel.mavlink.inspector import Inspector
from gcspanel.mavlink.types import MavMessage, SourceStats

VEHICLE = (1, 1)
RADIO = (3, 68)


def config(*, log_ring: int = 500, max_rows: int = 512) -> MavlinkConfig:
    return MavlinkConfig(
        enabled=True,
        listen_host="127.0.0.1",
        listen_port=14551,
        vehicle_sysid=VEHICLE[0],
        vehicle_compid=VEHICLE[1],
        radio_sysid=RADIO[0],
        radio_compid=RADIO[1],
        heartbeat_timeout_s=5.0,
        log_traffic=True,
        log_position=False,
        log_ring=log_ring,
        max_rows=max_rows,
    )


def message(
    name: str = "HEARTBEAT",
    *,
    t: float = 0.0,
    seq: int = 0,
    source: tuple[int, int] = VEHICLE,
    fields: Mapping[str, object] | None = None,
) -> MavMessage:
    return MavMessage(
        t_mono=t,
        t_utc=t,
        sysid=source[0],
        compid=source[1],
        seq=seq,
        msg_id=0,
        name=name,
        fields=fields or {},
    )


def gaps(*sequence: int) -> SourceStats:
    inspector = Inspector(config())
    for seq in sequence:
        inspector.add(message(seq=seq))
    [source] = inspector.snapshot(0.0).sources
    return source


def test_empty() -> None:
    snap = Inspector(config()).snapshot(0.0, bad_bytes=4)
    assert (snap.rows, snap.sources, snap.log, snap.radio) == ((), (), (), None)
    assert (snap.bad_bytes, snap.dropped_rows) == (4, 0)


def test_one_row_per_type_per_source_with_latest_fields() -> None:
    inspector = Inspector(config())
    inspector.add(message("HEARTBEAT", t=1.0, seq=0, fields={"base_mode": 0}))
    inspector.add(message("ATTITUDE", t=1.5, seq=1))
    inspector.add(message("HEARTBEAT", t=2.0, seq=2, fields={"base_mode": 128}))
    inspector.add(message("HEARTBEAT", t=2.0, source=(255, 190)))
    rows = inspector.snapshot(3.0).rows
    assert [(r.sysid, r.name, r.count) for r in rows] == [
        (1, "ATTITUDE", 1),
        (1, "HEARTBEAT", 2),
        (255, "HEARTBEAT", 1),
    ]
    assert rows[1].fields == {"base_mode": 128}
    assert rows[1].age_s == 1.0


def test_rate() -> None:
    clock = FakeClock()
    inspector = Inspector(config())

    def rate() -> float:
        return inspector.snapshot(clock.monotonic()).rows[0].rate_hz

    inspector.add(message(t=clock.monotonic()))
    assert rate() == 1.0  # the period is at least 1 s
    for _ in range(4):
        clock.advance(0.5)
        inspector.add(message(t=clock.monotonic()))
    assert rate() == 2.5  # 5 messages in the 2 s since the first
    for _ in range(20):
        clock.advance(0.5)
        inspector.add(message(t=clock.monotonic()))
    assert rate() == 2.0  # 10 messages in the last 5 s
    clock.advance(6.0)
    assert rate() == 0.0


@pytest.mark.parametrize(
    ("sequence", "events", "missing"),
    [
        ((42,), 0, 0),
        ((1, 2, 3), 0, 0),
        ((254, 255, 0, 1), 0, 0),
        ((1, 4, 5, 7), 2, 3),
        ((254, 1), 1, 2),
        # A repeated number is ignored, and the count continues from it.
        ((5, 5), 0, 0),
        ((5, 5, 5, 6), 0, 0),
        ((5, 5, 8), 1, 2),
        ((255, 255, 0), 0, 0),
    ],
)
def test_sequence_gaps(sequence: tuple[int, ...], events: int, missing: int) -> None:
    source = gaps(*sequence)
    assert (source.gap_events, source.gap_messages) == (events, missing)
    assert source.received == len(sequence)


def test_sources_have_roles_and_separate_gaps() -> None:
    inspector = Inspector(config())
    inspector.add(message(seq=1))
    inspector.add(message("RADIO_STATUS", seq=10, source=RADIO))
    inspector.add(message(seq=2))
    inspector.add(message("RADIO_STATUS", seq=20, source=RADIO))
    inspector.add(message(source=(1, 154)))
    sources = {(s.sysid, s.compid): s for s in inspector.snapshot(0.0).sources}
    assert {key: s.role for key, s in sources.items()} == {
        VEHICLE: "vehicle",
        RADIO: "radio",
        (1, 154): "other",
    }
    assert (sources[VEHICLE].gap_events, sources[VEHICLE].gap_messages) == (0, 0)
    assert (sources[RADIO].gap_events, sources[RADIO].gap_messages) == (1, 9)


def test_max_rows() -> None:
    inspector = Inspector(config(max_rows=2))
    for seq, name in enumerate(["A", "B", "C", "C", "D", "A"]):
        inspector.add(message(name, seq=seq))
    snap = inspector.snapshot(0.0)
    assert [(r.name, r.count) for r in snap.rows] == [("A", 2), ("B", 1)]
    assert snap.dropped_rows == 2
    assert snap.sources[0].received == 6
    assert len(snap.log) == 6


def test_log_ring_keeps_the_newest() -> None:
    inspector = Inspector(config(log_ring=3))
    for seq in range(5):
        inspector.add(message(seq=seq))
    assert [m.seq for m in inspector.snapshot(0.0).log] == [2, 3, 4]


def test_radio_view_comes_only_from_the_radio_source() -> None:
    inspector = Inspector(config())
    inspector.add(message("RADIO_STATUS", fields={"rssi": 200}))
    assert inspector.snapshot(0.0).radio is None
    inspector.add(message("RADIO_STATUS", t=1.0, source=RADIO, fields={"rssi": 206}))
    radio = inspector.snapshot(3.0).radio
    assert radio is not None
    assert (radio.rssi_dbm, radio.age_s) == (-50, 2.0)
