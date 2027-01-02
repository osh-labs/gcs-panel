"""Turn received messages, page answers, and the link view into one row per interval.

The sampler keeps the newest value of each measurement with the time it arrived, and reports a
value only while it is younger than `value_max_age_s`. It never repeats an expired value. Time is
always a parameter, so the same inputs give the same rows.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

from gcspanel.config import MavlinkConfig, ThermalConfig
from gcspanel.mavlink.types import MavMessage
from gcspanel.thermal.types import LinkInput, PageReading, ThermalSample

# A boot time candidate this much later than the known one means the flight controller restarted.
_REBOOT_JUMP_S = 5.0
# Link states in which the last record is kept but its values are not current.
_NOT_CURRENT = frozenset({"DISCONNECTED", "STALE"})
_BATTERY_UNKNOWN = 65535


@dataclass
class _Held:
    """The newest value of one measurement and the monotonic time it arrived."""

    value: float | None
    t_mono: float


def _number(fields: Mapping[str, object], key: str) -> float | None:
    """Return a numeric field as a float, or None when it is missing, not a number, or not finite
    (NaN or infinity, which a float field can carry)."""
    raw = fields.get(key)
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        return None
    value = float(raw)
    return value if math.isfinite(value) else None


def _temp(raw: float | None) -> float | None:
    """Centidegrees to degrees C; 0 means "not provided"."""
    if raw is None or raw == 0:
        return None
    return raw / 100.0


def _volts(raw: float | None) -> float | None:
    return None if raw is None else raw / 1000.0


class ThermalSampler:
    """Collects inputs between samples and builds one `ThermalSample` per call to `sample`."""

    def __init__(self, thermal: ThermalConfig, mavlink: MavlinkConfig) -> None:
        self._max_age = thermal.value_max_age_s
        self._dropout_after = thermal.dropout_after_s
        self._vehicle = (mavlink.vehicle_sysid, mavlink.vehicle_compid)
        self._air = (thermal.air_sysid, thermal.air_compid)
        self._held: dict[str, _Held] = {}
        self._events: list[str] = []
        self._in_run = False
        self._clear_memory()

    # ----- memory -----

    def _clear_memory(self) -> None:
        self._hb_t: float | None = None
        self._hb_count = 0
        self._air_t: float | None = None
        self._air_count = 0
        self._held.pop("air_temp_mav_c", None)
        self._page: PageReading | None = None
        self._last_seq: int | None = None
        self._gap_sum = 0
        self._gap_seen = False
        self._ref_utc: float | None = None
        self._ref_source = ""
        self._boot_epoch: float | None = None
        # Forgotten with the heartbeat, so a fresh run never starts with an unpaired `dropout_end`.
        self._dropout: bool | None = None

    def _hold(self, key: str, value: float | None, t_mono: float) -> None:
        self._held[key] = _Held(value, t_mono)

    def _fresh(self, key: str, now_mono: float) -> float | None:
        held = self._held.get(key)
        if held is None or now_mono - held.t_mono > self._max_age:
            return None
        return held.value

    def _event(self, name: str) -> None:
        self._events.append(name)

    # ----- inputs -----

    def on_message(self, msg: MavMessage) -> None:
        source = (msg.sysid, msg.compid)
        if source == self._vehicle:
            self._on_vehicle(msg)
        elif source == self._air:
            self._on_air(msg)

    def _on_vehicle(self, msg: MavMessage) -> None:
        t = msg.t_mono
        fields = msg.fields
        if self._last_seq is not None:
            self._gap_sum += (msg.seq - self._last_seq - 1) % 256
        self._gap_seen = True
        self._last_seq = msg.seq

        if msg.name == "HEARTBEAT":
            self._hb_t = t
            self._hb_count += 1
        elif msg.name == "RAW_IMU":
            self._hold("fc_imu_temp_c", _temp(_number(fields, "temperature")), t)
        elif msg.name == "POWER_STATUS":
            self._hold("fc_vcc_v", _volts(_number(fields, "Vcc")), t)
            self._hold("fc_vservo_v", _volts(_number(fields, "Vservo")), t)
        elif msg.name == "SYS_STATUS":
            raw = _number(fields, "voltage_battery")
            self._hold("batt_v", None if raw == _BATTERY_UNKNOWN else _volts(raw), t)
        elif msg.name == "MCU_STATUS":
            self._hold("fc_mcu_temp_c", _temp(_number(fields, "MCU_temperature")), t)
            self._hold("fc_mcu_v", _volts(_number(fields, "MCU_voltage")), t)

        if "time_boot_ms" in fields:
            boot_ms = _number(fields, "time_boot_ms")
            boot_s = None if boot_ms is None else boot_ms / 1000.0
            self._hold("fc_boot_s", boot_s, t)
            if boot_s is not None:
                self._on_boot_candidate(msg.t_utc - boot_s)

    def _on_boot_candidate(self, candidate: float) -> None:
        if self._ref_source != "fc_boot":
            # No reference yet, or only the first-packet one: the boot time is better.
            self._ref_utc = candidate
            self._ref_source = "fc_boot"
            self._boot_epoch = candidate
            self._event("t0_fc_boot")
            return
        assert self._boot_epoch is not None
        if candidate - self._boot_epoch > _REBOOT_JUMP_S:
            self._event("fc_reboot")
            # Later candidates are compared with the new boot, so one restart gives one event.
            self._boot_epoch = candidate
            if not self._in_run:
                self._ref_utc = candidate

    def _on_air(self, msg: MavMessage) -> None:
        self._air_t = msg.t_mono
        self._air_count += 1
        if msg.name == "RAW_IMU":
            self._hold("air_temp_mav_c", _temp(_number(msg.fields, "temperature")), msg.t_mono)

    def on_page(self, reading: PageReading) -> None:
        self._page = reading

    def begin_run(self, now_mono: float, link: LinkInput | None) -> None:
        hb_recent = self._hb_t is not None and now_mono - self._hb_t <= self._dropout_after
        packets = _link_packets(link)
        if hb_recent or (packets is not None and packets > 0):
            return
        self._clear_memory()

    # ----- output -----

    def sample(
        self,
        *,
        now_mono: float,
        now_utc: float,
        link: LinkInput | None,
        armed: str,
        run_started_utc: float | None,
    ) -> ThermalSample:
        packets = _link_packets(link)
        if self._ref_utc is None and packets is not None and packets > 0:
            self._ref_utc = now_utc
            self._ref_source = "first_packet"
            self._event("t0_first_packet")

        hb_age = None if self._hb_t is None else now_mono - self._hb_t
        air_age = None if self._air_t is None else now_mono - self._air_t
        dropout = None if hb_age is None else hb_age > self._dropout_after
        if dropout is True and self._dropout is not True:
            self._event("dropout_start")
        elif dropout is False and self._dropout is True:
            self._event("dropout_end")
        self._dropout = dropout

        page = self._page
        page_age = None if page is None else now_mono - page.t_mono
        page_fresh = page is not None and now_mono - page.t_mono <= self._max_age
        page_c = page.soc_temp_c if page is not None and page_fresh else None
        radio_c = page.radio_temp_c if page is not None and page_fresh else None
        mav_c = self._fresh("air_temp_mav_c", now_mono)
        if page_c is not None:
            air_c, air_src = page_c, "page"
        elif mav_c is not None:
            air_c, air_src = mav_c, "mavlink"
        else:
            air_c, air_src = None, ""

        current = link is not None and link.state not in _NOT_CURRENT
        live = link if current else None

        row = ThermalSample(
            t_utc=now_utc,
            run_s=None if run_started_utc is None else now_utc - run_started_utc,
            since_up_s=None if self._ref_utc is None else now_utc - self._ref_utc,
            t0_source=self._ref_source if self._ref_utc is not None else "",
            air_temp_c=air_c,
            air_temp_src=air_src,
            air_temp_page_c=page_c,
            air_temp_mav_c=mav_c,
            radio_temp_c=radio_c,
            page_age_s=page_age,
            fc_hb_age_s=hb_age,
            fc_hb_count=self._hb_count,
            air_msg_age_s=air_age,
            air_msg_count=self._air_count,
            fc_gap_messages=self._gap_sum if self._gap_seen else None,
            link_state="" if link is None else link.state,
            link_age_s=None if live is None else live.age_s,
            rx_packets=None if live is None else live.rx_packets,
            loss_before_pct=None if live is None else live.loss_before_pct,
            loss_after_pct=None if live is None else live.loss_after_pct,
            fec_rec=None if live is None else live.fec_rec,
            rssi_dbm=None if live is None else live.rssi_dbm,
            snr_db=None if live is None else live.snr_db,
            fc_vcc_v=self._fresh("fc_vcc_v", now_mono),
            fc_vservo_v=self._fresh("fc_vservo_v", now_mono),
            batt_v=self._fresh("batt_v", now_mono),
            fc_imu_temp_c=self._fresh("fc_imu_temp_c", now_mono),
            fc_mcu_temp_c=self._fresh("fc_mcu_temp_c", now_mono),
            fc_mcu_v=self._fresh("fc_mcu_v", now_mono),
            fc_boot_s=self._fresh("fc_boot_s", now_mono),
            armed=armed,
            dropout=dropout,
            events=tuple(self._events),
        )
        self._events.clear()
        self._hb_count = 0
        self._air_count = 0
        self._gap_sum = 0
        self._gap_seen = False
        self._in_run = run_started_utc is not None
        return row


def _link_packets(link: LinkInput | None) -> int | None:
    """Packets in the interval, or None when there is no current link record."""
    if link is None or link.state in _NOT_CURRENT:
        return None
    return link.rx_packets
