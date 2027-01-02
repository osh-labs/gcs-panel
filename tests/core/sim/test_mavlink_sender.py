from __future__ import annotations

import math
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
    BROWNOUT_AT_CYCLE,
    DROPOUT_FROM_CYCLE,
    GAP_MESSAGES,
    MAV_SCENARIOS,
    REFUSED_UDP_PORTS,
    THERMAL_MAX_C,
    THERMAL_RISE_C_PER_MIN,
    THERMAL_START_C,
    MavSender,
    Pause,
    SendDatagram,
    mav_scenario,
)

VEHICLE = (1, 1)
RADIO = (3, 68)
AIR = (1, 250)
THERMAL = ("thermal", "thermal_dropout", "brownout")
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


def play(
    name: str, cycles: int, air: tuple[int, int] = AIR
) -> tuple[list[list[MavMessage]], float]:
    """The messages of each datagram, stamped with scenario time, and the total time."""
    decoder = MavDecoder()
    datagrams = []
    now = 0.0
    for step in mav_scenario(name, cycles=cycles, air=air):
        if isinstance(step, SendDatagram):
            datagrams.append(decoder.feed(step.data, t_mono=now, t_utc=now))
        else:
            now += step.seconds
    assert decoder.bad_bytes == 0
    return datagrams, now


def messages(name: str, cycles: int, air: tuple[int, int] = AIR) -> list[MavMessage]:
    return [msg for datagram in play(name, cycles, air)[0] for msg in datagram]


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


def thermal_counts(seconds: int) -> dict[tuple[tuple[int, int], str], int]:
    names = ("SYSTEM_TIME", "RAW_IMU", "POWER_STATUS", "SYS_STATUS", "MCU_STATUS")
    return {(VEHICLE, n): seconds for n in names} | {(AIR, "RAW_IMU"): seconds}


def expected_air_cdeg(cycle: int) -> int:
    rise = math.floor(cycle * THERMAL_RISE_C_PER_MIN / 60)
    return min(THERMAL_MAX_C, THERMAL_START_C + rise) * 100


def talking_cycles(found: list[MavMessage], source: tuple[int, int] = VEHICLE) -> set[int]:
    return {math.floor(m.t_mono) for m in found if (m.sysid, m.compid) == source}


@pytest.mark.parametrize(
    ("name", "extra"),
    [
        ("disarmed", {((255, 190), "HEARTBEAT"): 1}),
        ("armed", {}),
        ("arm_disarm", {}),
        ("gaps", {}),
        ("multiframe", {}),
        ("radio", {(RADIO, "RADIO_STATUS"): 6}),
        ("thermal", thermal_counts(6)),
        ("thermal_dropout", thermal_counts(6)),
        ("brownout", thermal_counts(6)),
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


@pytest.mark.parametrize("name", THERMAL)
def test_air_temperature(name: str) -> None:
    found = messages(name, 200)
    air = [m for m in found if (m.sysid, m.compid) == AIR]
    cycles = sorted(talking_cycles(found, AIR))
    assert len(air) == len(cycles)
    assert {m.name for m in air} == {"RAW_IMU"}
    temps = [m.fields["temperature"] for m in air]
    assert temps == [expected_air_cdeg(c) for c in cycles]
    assert temps[0] == THERMAL_START_C * 100
    assert temps[-1] == THERMAL_MAX_C * 100
    assert all(isinstance(t, int) and t % 100 == 0 for t in temps)
    for msg in air:
        others = {k: v for k, v in msg.fields.items() if k != "temperature"}
        assert set(others.values()) == {0}, others


def test_air_temperature_first_minute() -> None:
    air = [m for m in messages("thermal", 7) if (m.sysid, m.compid) == AIR]
    assert [m.fields["temperature"] for m in air] == [4000, 4000, 4000, 4100, 4100, 4100, 4200]


@pytest.mark.parametrize("name", THERMAL)
def test_air_source_follows_a_vehicle_frame(name: str) -> None:
    found = messages(name, 80)
    for i, msg in enumerate(found):
        if (msg.sysid, msg.compid) == AIR:
            assert i > 0
            assert (found[i - 1].sysid, found[i - 1].compid) == VEHICLE


@pytest.mark.parametrize("name", THERMAL)
def test_vehicle_health_values(name: str) -> None:
    found = [m for m in messages(name, 3) if (m.sysid, m.compid) == VEHICLE]
    imu = [m for m in found if m.name == "RAW_IMU"]
    assert [m.fields["temperature"] for m in imu] == [3500] * 3
    power = [m for m in found if m.name == "POWER_STATUS"]
    assert [(m.fields["Vcc"], m.fields["Vservo"]) for m in power] == [(5000, 0)] * 3
    status = [m for m in found if m.name == "SYS_STATUS"]
    assert [m.fields["voltage_battery"] for m in status] == [16000] * 3
    mcu = [m for m in found if m.name == "MCU_STATUS"]
    assert [(m.fields["MCU_temperature"], m.fields["MCU_voltage"]) for m in mcu] == [
        (4500, 3300)
    ] * 3
    times = [m.fields["time_boot_ms"] for m in found if m.name == "SYSTEM_TIME"]
    assert times == [0, 1000, 2000]


def test_thermal_never_drops() -> None:
    found = messages("thermal", 120)
    assert talking_cycles(found) == set(range(120))
    assert talking_cycles(found, AIR) == set(range(120))


def test_thermal_dropout_silent_cycles() -> None:
    cycles = DROPOUT_FROM_CYCLE + 30
    found = messages("thermal_dropout", cycles)
    silent = {DROPOUT_FROM_CYCLE + start + k for start in (0, 10, 20) for k in range(6, 10)}
    assert set(range(cycles)) - talking_cycles(found) == silent
    assert set(range(cycles)) - talking_cycles(found, AIR) == silent


def test_brownout_ramp_and_restart() -> None:
    cycles = BROWNOUT_AT_CYCLE + 10
    found = messages("brownout", cycles)
    silent = set(range(BROWNOUT_AT_CYCLE, BROWNOUT_AT_CYCLE + 3))
    assert set(range(cycles)) - talking_cycles(found) == silent
    assert set(range(cycles)) - talking_cycles(found, AIR) == silent
    vcc = {math.floor(m.t_mono): m.fields["Vcc"] for m in found if m.name == "POWER_STATUS"}
    ramp = [vcc[c] for c in range(BROWNOUT_AT_CYCLE - 6, BROWNOUT_AT_CYCLE)]
    assert ramp == [5000, 4900, 4800, 4700, 4600, 4500]
    assert vcc[BROWNOUT_AT_CYCLE + 3] == 5000
    restart = BROWNOUT_AT_CYCLE + 3
    for name in ("SYSTEM_TIME", "ATTITUDE", "GLOBAL_POSITION_INT"):
        boot = [(m.t_mono, m.fields["time_boot_ms"]) for m in found if m.name == name]
        for t, ms in boot:
            start = restart if t >= restart else 0
            assert ms == round((t - start) * 1000), (name, t, ms)
    system = [m.fields["time_boot_ms"] for m in found if m.name == "SYSTEM_TIME"]
    assert system[BROWNOUT_AT_CYCLE - 1 : BROWNOUT_AT_CYCLE + 1] == [44_000, 0]


@pytest.mark.parametrize("name", THERMAL)
def test_sequence_numbers_have_no_gap(name: str) -> None:
    found = messages(name, 100)
    for source in (VEHICLE, AIR):
        seqs = [m.seq for m in found if (m.sysid, m.compid) == source]
        assert all((b - a) % 256 == 1 for a, b in zip(seqs, seqs[1:], strict=False))


def test_custom_air_source() -> None:
    found = messages("thermal", 2, air=(7, 250))
    assert counts(found)[((7, 250), "RAW_IMU")] == 2
    assert (AIR, "RAW_IMU") not in counts(found)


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
