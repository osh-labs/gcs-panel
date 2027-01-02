"""Deterministic MAVLink traffic, and a sender that plays it to a loopback port.

Frames are built with pymavlink's encoder from the MAVLink definitions, not from the decoder. The
WFB-ng meaning of the `RADIO_STATUS` fields is [SOURCE]. All values are synthetic, and coordinates
stay within 0.01 degrees of latitude 0, longitude 0.
"""

from __future__ import annotations

import math
import socket
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from pymavlink.dialects.v20 import ardupilotmega as mav

HOST = "127.0.0.1"
MAV_SCENARIOS: tuple[str, ...] = (
    "disarmed",
    "armed",
    "arm_disarm",
    "silent",
    "gaps",
    "multiframe",
    "radio",
    "thermal",
    "thermal_dropout",
    "brownout",
)
# The port QGroundControl listens on. Simulated traffic must never reach it.
REFUSED_UDP_PORTS: frozenset[int] = frozenset({14550})

GAP_MESSAGES = 3  # sequence numbers skipped at each gap of the `gaps` scenario

# The air-source temperature of the thermal scenarios, in whole degrees C.
THERMAL_START_C = 40
THERMAL_RISE_C_PER_MIN = 20.0
THERMAL_MAX_C = 95
DROPOUT_FROM_CYCLE = 60  # first cycle of the dropout pattern of `thermal_dropout`
BROWNOUT_AT_CYCLE = 45  # first silent cycle of `brownout`

_PHASE_CYCLES = 5  # length of each phase of `arm_disarm`
_TALKING_CYCLES = 3  # cycles before the vehicle of `silent` stops
_SLOTS = 4  # ATTITUDE and GLOBAL_POSITION_INT per cycle
_FRAMES_PER_DATAGRAM = 3  # in `multiframe`; divides the 9 vehicle messages of a cycle
_GCS = (255, 190)
_RADIUS_E7 = 50_000  # 0.005 degrees
_THERMAL_SCENARIOS = frozenset({"thermal", "thermal_dropout", "brownout"})
_DROPOUT_PERIOD = 10  # cycles in one repeat of the dropout pattern
_DROPOUT_TALKING = 6  # cycles with traffic at the start of each repeat
_BROWNOUT_RAMP_CYCLES = 5
_BROWNOUT_SILENT_CYCLES = 3
_VCC_MV = 5000
_VCC_STEP_MV = 100
_BATTERY_MV = 16000
_IMU_CDEG = 3500
_MCU_CDEG = 4500
_MCU_MV = 3300


@dataclass(frozen=True)
class SendDatagram:
    data: bytes


@dataclass(frozen=True)
class Pause:
    seconds: float


MavStep = SendDatagram | Pause


class _Source:
    """Encodes the messages of one system and component, with its own sequence counter."""

    def __init__(self, ids: tuple[int, int]) -> None:
        self._encoder = mav.MAVLink(None, srcSystem=ids[0], srcComponent=ids[1])
        self._seq = 0

    def frame(self, message: Any) -> bytes:
        self._encoder.seq = self._seq
        self.skip(1)
        return bytes(message.pack(self._encoder))

    def skip(self, count: int) -> None:
        self._seq = (self._seq + count) % 256


def mav_scenario(
    name: str,
    *,
    vehicle: tuple[int, int] = (1, 1),
    radio: tuple[int, int] = (3, 68),
    cycles: int | None = None,
    air: tuple[int, int] = (1, 250),
) -> Iterator[MavStep]:
    """Yield the steps of a scenario. One cycle is one second; `cycles=None` never ends.

    Every cycle has one vehicle HEARTBEAT, four ATTITUDE, and four GLOBAL_POSITION_INT, one frame
    per datagram, except as follows.

    - `disarmed`: the first cycle also has one HEARTBEAT from a ground station (system 255). It
      has the armed bit set, so that a consumer that does not check the source shows it.
    - `armed`: the armed bit is set.
    - `arm_disarm`: 5 cycles disarmed, 5 armed, 5 disarmed, then again from the start.
    - `silent`: no vehicle messages after 3 cycles. One RADIO_STATUS per cycle throughout, with
      the link-lost flag set once the vehicle is silent.
    - `gaps`: each cycle after the first starts by skipping `GAP_MESSAGES` (3) vehicle sequence
      numbers. `n` cycles hold `n - 1` gap events and `3 * (n - 1)` missing messages.
    - `multiframe`: the same messages, three frames in each datagram.
    - `radio`: one RADIO_STATUS per cycle, with the link-lost flag set in every second one.

    The thermal scenarios also send, in each cycle with traffic, SYSTEM_TIME (boot time equal to
    the cycle time), RAW_IMU at 35.00 C, POWER_STATUS (Vcc 5000 mV, Vservo 0), SYS_STATUS (battery
    16000 mV), and MCU_STATUS (45.00 C, 3300 mV) from the vehicle, directly followed by one RAW_IMU
    from `air` with every field 0 except the temperature. That temperature rises in whole degrees
    from `THERMAL_START_C` by `THERMAL_RISE_C_PER_MIN` to at most `THERMAL_MAX_C`.

    - `thermal`: nothing else.
    - `thermal_dropout`: from cycle `DROPOUT_FROM_CYCLE` (60) on, every 10 cycles are 6 with all
      traffic and 4 with no vehicle and no air-source messages.
    - `brownout`: Vcc falls by 100 mV per cycle over the 5 cycles before `BROWNOUT_AT_CYCLE`
      (45); then 3 cycles with no vehicle and no air-source messages; then traffic resumes with
      Vcc 5000 mV and the boot time restarted from 0. Sequence numbers go on without a gap.
    """
    if name not in MAV_SCENARIOS:
        raise ValueError(f"unknown MAVLink scenario {name!r}")
    if cycles is not None and cycles < 0:
        raise ValueError("cycles must not be negative")
    return _play(name, _Source(vehicle), _Source(radio), _Source(air), cycles)


def _talking(name: str, cycle: int) -> bool:
    """Whether the vehicle (and the air source with it) sends in this cycle."""
    if name == "silent":
        return cycle < _TALKING_CYCLES
    if name == "thermal_dropout" and cycle >= DROPOUT_FROM_CYCLE:
        return (cycle - DROPOUT_FROM_CYCLE) % _DROPOUT_PERIOD < _DROPOUT_TALKING
    if name == "brownout":
        return not BROWNOUT_AT_CYCLE <= cycle < BROWNOUT_AT_CYCLE + _BROWNOUT_SILENT_CYCLES
    return True


def _boot_start(name: str, cycle: int) -> int:
    """The cycle at which the vehicle last booted."""
    restart = BROWNOUT_AT_CYCLE + _BROWNOUT_SILENT_CYCLES
    return restart if name == "brownout" and cycle >= restart else 0


def _vcc_mv(name: str, cycle: int) -> int:
    ramp_start = BROWNOUT_AT_CYCLE - _BROWNOUT_RAMP_CYCLES
    if name == "brownout" and ramp_start <= cycle < BROWNOUT_AT_CYCLE:
        return _VCC_MV - _VCC_STEP_MV * (cycle - ramp_start + 1)
    return _VCC_MV


def _air_temperature_cdeg(cycle: int) -> int:
    """The air-source RAW_IMU temperature of a thermal scenario cycle, in cdegC."""
    rise = math.floor(cycle * THERMAL_RISE_C_PER_MIN / 60)
    return min(THERMAL_MAX_C, THERMAL_START_C + rise) * 100


def _play(
    name: str, vehicle: _Source, radio: _Source, air: _Source, cycles: int | None
) -> Iterator[MavStep]:
    cycle = 0
    while cycles is None or cycle < cycles:
        talking = _talking(name, cycle)
        boot_start = _boot_start(name, cycle)
        if name == "gaps" and cycle > 0:
            vehicle.skip(GAP_MESSAGES)
        armed = name == "armed" or (
            name == "arm_disarm" and cycle // _PHASE_CYCLES % 3 == 1  # the middle phase
        )
        thermal = name in _THERMAL_SCENARIOS
        if talking:
            extra = _health(cycle - boot_start, _vcc_mv(name, cycle)) if thermal else []
            groups = _vehicle_frames(vehicle, cycle, armed, boot_start, extra)
        else:
            groups = [[] for _ in range(_SLOTS)]
        if thermal and talking:
            groups[0].append(air.frame(_air_imu(cycle)))  # directly after a vehicle frame
        if name == "multiframe":
            frames = [frame for group in groups for frame in group]
            groups = [
                [b"".join(frames[i : i + _FRAMES_PER_DATAGRAM])]
                for i in range(0, len(frames), _FRAMES_PER_DATAGRAM)
            ]
        if name == "disarmed" and cycle == 0:
            groups[1].append(_Source(_GCS).frame(_gcs_heartbeat()))
        if name == "radio":
            groups[2].append(radio.frame(_radio_status(cycle, link_lost=cycle % 2 == 1)))
        elif name == "silent":
            groups[2].append(radio.frame(_radio_status(cycle, link_lost=not talking)))
        for group in groups:
            yield from map(SendDatagram, group)
            yield Pause(1.0 / len(groups))
        cycle += 1


def _vehicle_frames(
    vehicle: _Source,
    cycle: int,
    armed: bool,
    boot_start: int = 0,
    extra: list[Any] | None = None,
) -> list[list[bytes]]:
    """The frames of one cycle, grouped by the time at which they are sent.

    `boot_start` is the cycle at which the vehicle booted; it sets the boot time only. `extra`
    messages go at the end of the first slot, in order of sequence number.
    """
    groups = []
    for slot in range(_SLOTS):
        seconds = cycle + slot / _SLOTS
        boot_s = seconds - boot_start
        messages = [_attitude(seconds, boot_s), _position(seconds, boot_s)]
        if slot == 0:
            messages.insert(0, _heartbeat(armed))
            messages.extend(extra or [])
        groups.append([vehicle.frame(message) for message in messages])
    return groups


def _heartbeat(armed: bool) -> Any:
    base_mode = mav.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED | mav.MAV_MODE_FLAG_STABILIZE_ENABLED
    if armed:
        base_mode |= mav.MAV_MODE_FLAG_SAFETY_ARMED
    return mav.MAVLink_heartbeat_message(
        type=mav.MAV_TYPE_QUADROTOR,
        autopilot=mav.MAV_AUTOPILOT_ARDUPILOTMEGA,
        base_mode=base_mode,
        custom_mode=0,
        system_status=mav.MAV_STATE_ACTIVE if armed else mav.MAV_STATE_STANDBY,
        mavlink_version=3,
    )


def _gcs_heartbeat() -> Any:
    return mav.MAVLink_heartbeat_message(
        type=mav.MAV_TYPE_GCS,
        autopilot=mav.MAV_AUTOPILOT_INVALID,
        base_mode=mav.MAV_MODE_FLAG_SAFETY_ARMED,
        custom_mode=0,
        system_status=mav.MAV_STATE_ACTIVE,
        mavlink_version=3,
    )


def _boot_ms(seconds: float) -> int:
    return int(seconds * 1000) % 2**32


def _attitude(seconds: float, boot_s: float) -> Any:
    return mav.MAVLink_attitude_message(
        time_boot_ms=_boot_ms(boot_s),
        roll=0.1 * math.sin(seconds),
        pitch=0.05 * math.cos(seconds),
        yaw=0.0,
        rollspeed=0.1 * math.cos(seconds),
        pitchspeed=-0.05 * math.sin(seconds),
        yawspeed=0.0,
    )


def _position(seconds: float, boot_s: float) -> Any:
    angle = seconds * math.tau / 60
    return mav.MAVLink_global_position_int_message(
        time_boot_ms=_boot_ms(boot_s),
        lat=round(_RADIUS_E7 * math.sin(angle)),
        lon=round(_RADIUS_E7 * math.cos(angle)),
        alt=10_000,
        relative_alt=10_000,
        vx=0,
        vy=0,
        vz=0,
        hdg=0,
    )


def _health(boot_s: float, vcc_mv: int) -> list[Any]:
    """The vehicle's time, IMU temperature, supply, battery, and processor messages."""
    return [
        mav.MAVLink_system_time_message(time_unix_usec=0, time_boot_ms=_boot_ms(boot_s)),
        mav.MAVLink_raw_imu_message(
            time_usec=int(boot_s * 1_000_000),
            xacc=0,
            yacc=0,
            zacc=-1000,
            xgyro=0,
            ygyro=0,
            zgyro=0,
            xmag=200,
            ymag=0,
            zmag=400,
            id=0,
            temperature=_IMU_CDEG,
        ),
        mav.MAVLink_power_status_message(Vcc=vcc_mv, Vservo=0, flags=0),
        mav.MAVLink_sys_status_message(
            onboard_control_sensors_present=0,
            onboard_control_sensors_enabled=0,
            onboard_control_sensors_health=0,
            load=0,
            voltage_battery=_BATTERY_MV,
            current_battery=-1,
            battery_remaining=-1,
            drop_rate_comm=0,
            errors_comm=0,
            errors_count1=0,
            errors_count2=0,
            errors_count3=0,
            errors_count4=0,
        ),
        mav.MAVLink_mcu_status_message(
            id=0,
            MCU_temperature=_MCU_CDEG,
            MCU_voltage=_MCU_MV,
            MCU_voltage_min=_MCU_MV,
            MCU_voltage_max=_MCU_MV,
        ),
    ]


def _air_imu(cycle: int) -> Any:
    """The forwarder's temperature message: every field 0 except the temperature."""
    return mav.MAVLink_raw_imu_message(
        time_usec=0,
        xacc=0,
        yacc=0,
        zacc=0,
        xgyro=0,
        ygyro=0,
        zgyro=0,
        xmag=0,
        ymag=0,
        zmag=0,
        id=0,
        temperature=_air_temperature_cdeg(cycle),
    )


def _radio_status(cycle: int, *, link_lost: bool) -> Any:
    """The fields as WFB-ng fills them: dBm in two's complement, and flags in `remnoise`."""
    return mav.MAVLink_radio_status_message(
        rssi=(-128 if link_lost else -50) % 256,
        remrssi=-128 % 256,
        txbuf=100,
        noise=-95 % 256,
        remnoise=1 if link_lost else 0,
        rxerrors=cycle % 2**16,
        fixed=0,
    )


class MavSender:
    """Sends the datagrams of `steps` to a port on this machine, and nowhere else."""

    def __init__(
        self,
        port: int,
        steps: Iterator[MavStep],
        *,
        sleep: Callable[[float], None] = time.sleep,
        speed: float = 1.0,
    ) -> None:
        if port in REFUSED_UDP_PORTS:
            raise ValueError(f"port {port} is reserved for QGroundControl")
        if not 0 < port < 65_536:
            raise ValueError("port must be between 1 and 65535")
        if speed <= 0:
            raise ValueError("speed must be positive")
        self._address = (HOST, port)
        self._steps = steps
        self._sleep = sleep
        self._speed = speed

    def run(self, stop: threading.Event | None = None) -> None:
        """Play the steps in this thread until they run out or `stop` is set.

        It does not matter whether anything listens on the port.
        """
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            for step in self._steps:
                if stop is not None and stop.is_set():
                    return
                if isinstance(step, SendDatagram):
                    sock.sendto(step.data, self._address)
                else:
                    self._pause(step.seconds / self._speed, stop)

    def _pause(self, seconds: float, stop: threading.Event | None) -> None:
        if stop is not None and self._sleep is time.sleep:
            stop.wait(seconds)  # lets `stop` end the run at once
        else:
            self._sleep(seconds)
