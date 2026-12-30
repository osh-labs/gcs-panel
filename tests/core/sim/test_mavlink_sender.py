from __future__ import annotations

import threading
import time
from collections import Counter
from contextlib import closing
from dataclasses import replace

import pytest

from gcspanel.clock import SystemClock
from gcspanel.config import MavlinkConfig
from gcspanel.mavlink.decoder import MavDecoder, decode_radio_status
from gcspanel.mavlink.inspector import Inspector
from gcspanel.mavlink.listener import MavListener
from gcspanel.mavlink.types import MavMessage
from gcspanel.sim.mavlink_sender import (
    GAP_MESSAGES,
    MAV_SCENARIOS,
    REFUSED_UDP_PORTS,
    MavSender,
    Pause,
    SendDatagram,
    mav_scenario,
)

VEHICLE = (1, 1)
RADIO = (3, 68)
CONFIG = MavlinkConfig(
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
    log_ring=500,
    max_rows=512,
)


def play(name: str, cycles: int) -> tuple[list[list[MavMessage]], float]:
    """The messages of each datagram, stamped with scenario time, and the total time."""
    decoder = MavDecoder()
    datagrams = []
    now = 0.0
    for step in mav_scenario(name, cycles=cycles):
        if isinstance(step, SendDatagram):
            datagrams.append(decoder.feed(step.data, t_mono=now, t_utc=now))
        else:
            now += step.seconds
    assert decoder.bad_bytes == 0
    return datagrams, now


def messages(name: str, cycles: int) -> list[MavMessage]:
    return [msg for datagram in play(name, cycles)[0] for msg in datagram]


def counts(found: list[MavMessage]) -> dict[tuple[tuple[int, int], str], int]:
    return dict(Counter(((m.sysid, m.compid), m.name) for m in found))


def armed_bits(found: list[MavMessage], source: tuple[int, int] = VEHICLE) -> list[bool]:
    modes = [m.fields["base_mode"] for m in found if m.name == "HEARTBEAT" and m.sysid == source[0]]
    return [isinstance(mode, int) and bool(mode & 128) for mode in modes]


def vehicle_counts(seconds: int) -> dict[tuple[tuple[int, int], str], int]:
    return {
        (VEHICLE, "HEARTBEAT"): seconds,
        (VEHICLE, "ATTITUDE"): 4 * seconds,
        (VEHICLE, "GLOBAL_POSITION_INT"): 4 * seconds,
    }


@pytest.mark.parametrize(
    ("name", "extra"),
    [
        ("disarmed", {((255, 190), "HEARTBEAT"): 1}),
        ("armed", {}),
        ("arm_disarm", {}),
        ("gaps", {}),
        ("multiframe", {}),
        ("radio", {(RADIO, "RADIO_STATUS"): 6}),
    ],
)
def test_messages_sources_and_counts(
    name: str, extra: dict[tuple[tuple[int, int], str], int]
) -> None:
    datagrams, seconds = play(name, 6)
    assert counts([m for d in datagrams for m in d]) == vehicle_counts(6) | extra
    assert seconds == pytest.approx(6.0)
    assert {len(d) for d in datagrams} == {3 if name == "multiframe" else 1}


def test_silent_keeps_only_the_radio() -> None:
    found = messages("silent", 8)
    assert counts(found) == vehicle_counts(3) | {(RADIO, "RADIO_STATUS"): 8}
    assert max(m.t_mono for m in found if m.sysid == VEHICLE[0]) < 3.0


def test_armed_bit() -> None:
    assert armed_bits(messages("disarmed", 3)) == [False] * 3
    assert armed_bits(messages("disarmed", 3), (255, 190)) == [True]
    assert armed_bits(messages("armed", 3)) == [True] * 3
    assert armed_bits(messages("arm_disarm", 15)) == [False] * 5 + [True] * 5 + [False] * 5


def test_radio_link_lost_toggles() -> None:
    views = [
        decode_radio_status(m.fields, age_s=0.0)
        for m in messages("radio", 4)
        if m.name == "RADIO_STATUS"
    ]
    assert [v.link_lost for v in views] == [False, True, False, True]
    assert [v.rssi_dbm for v in views] == [-50, None, -50, None]
    assert {v.noise_dbm for v in views} == {-95}


@pytest.mark.parametrize("name", MAV_SCENARIOS)
def test_gaps_only_where_documented(name: str) -> None:
    cycles = 40  # enough for the sequence number to wrap
    inspector = Inspector(CONFIG)
    for msg in messages(name, cycles):
        inspector.add(msg)
    gaps = {
        (s.sysid, s.compid): (s.gap_events, s.gap_messages)
        for s in inspector.snapshot(float(cycles)).sources
    }
    expected = (cycles - 1, GAP_MESSAGES * (cycles - 1)) if name == "gaps" else (0, 0)
    assert gaps.pop(VEHICLE) == expected
    assert set(gaps.values()) <= {(0, 0)}


@pytest.mark.parametrize("name", MAV_SCENARIOS)
def test_coordinates_are_synthetic(name: str) -> None:
    positions = [m for m in messages(name, 70) if m.name == "GLOBAL_POSITION_INT"]
    assert positions
    for msg in positions:
        for field in ("lat", "lon"):
            value = msg.fields[field]
            assert isinstance(value, int)
            assert abs(value) <= 100_000  # 0.01 degrees, in units of 1e-7


def test_custom_sources() -> None:
    steps = mav_scenario("radio", vehicle=(7, 8), radio=(9, 10), cycles=1)
    decoder = MavDecoder()
    found = [
        m
        for s in steps
        if isinstance(s, SendDatagram)
        for m in decoder.feed(s.data, t_mono=0.0, t_utc=0.0)
    ]
    assert {(m.sysid, m.compid) for m in found} == {(7, 8), (9, 10)}


def test_unknown_scenario() -> None:
    with pytest.raises(ValueError, match="unknown"):
        mav_scenario("other")


@pytest.mark.parametrize("port", [*REFUSED_UDP_PORTS, 14550, 0, 65_536])
def test_refused_ports(port: int) -> None:
    with pytest.raises(ValueError, match="port"):
        MavSender(port, iter(()))


def test_speed_divides_the_pauses() -> None:
    slept: list[float] = []
    MavSender(9, iter([Pause(1.0), Pause(0.5)]), sleep=slept.append, speed=10.0).run()
    assert slept == [0.1, 0.05]


def test_stop_ends_an_endless_run() -> None:
    with closing(MavListener("127.0.0.1", 0, clock=SystemClock())) as listener:
        stop = threading.Event()
        # At this speed the first pause would last far longer than the test.
        sender = MavSender(listener.port, mav_scenario("armed"), speed=0.001)
        thread = threading.Thread(target=sender.run, args=(stop,), daemon=True)
        thread.start()
        stop.set()
        thread.join(5)
        assert not thread.is_alive()


def test_sender_to_listener() -> None:
    with closing(MavListener("127.0.0.1", 0, clock=SystemClock())) as listener:
        sender = MavSender(listener.port, mav_scenario("multiframe", cycles=5), speed=100.0)
        thread = threading.Thread(target=sender.run, daemon=True)
        thread.start()
        decoder = MavDecoder()
        inspector = Inspector(replace(CONFIG, listen_port=listener.port))
        received = 0
        deadline = time.monotonic() + 5
        while received < 15 and time.monotonic() < deadline:
            for datagram in listener.poll():
                received += 1
                for msg in decoder.feed(
                    datagram.data, t_mono=datagram.t_mono, t_utc=datagram.t_utc
                ):
                    inspector.add(msg)
            time.sleep(0.001)
        thread.join(5)
        assert received == 15
        [source] = inspector.snapshot(time.monotonic()).sources
        assert (source.role, source.received, source.gap_events) == ("vehicle", 45, 0)
