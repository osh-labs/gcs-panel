"""Rules of `ThermalSampler` (plan Ref T-C.3), with hand-built messages and explicit times."""

from __future__ import annotations

from dataclasses import fields as dc_fields

import pytest

from gcspanel.config import MavlinkConfig, ThermalConfig
from gcspanel.mavlink.types import MavMessage
from gcspanel.thermal.sampler import ThermalSampler
from gcspanel.thermal.types import LinkInput, PageReading, ThermalSample

VEH = (1, 1)
AIR = (1, 250)
UTC0 = 1_800_000_000.0
MEASUREMENTS = (
    "air_temp_c",
    "air_temp_page_c",
    "air_temp_mav_c",
    "radio_temp_c",
    "page_age_s",
    "fc_hb_age_s",
    "air_msg_age_s",
    "fc_gap_messages",
    "link_age_s",
    "rx_packets",
    "loss_before_pct",
    "loss_after_pct",
    "fec_rec",
    "rssi_dbm",
    "snr_db",
    "fc_vcc_v",
    "fc_vservo_v",
    "batt_v",
    "fc_imu_temp_c",
    "fc_mcu_temp_c",
    "fc_mcu_v",
    "fc_boot_s",
    "since_up_s",
    "run_s",
    "dropout",
)


def thermal_cfg(**over: object) -> ThermalConfig:
    values: dict[str, object] = {
        "enabled": True,
        "air_sysid": AIR[0],
        "air_compid": AIR[1],
        "page_url": "",
        "page_interval_s": 2.0,
        "page_timeout_s": 1.5,
        "sample_interval_s": 1.0,
        "value_max_age_s": 3.0,
        "dropout_after_s": 2.5,
        "window_min": 10,
        "temp_axis_floor_c": 60.0,
        "max_run_minutes": 60,
    }
    values.update(over)
    return ThermalConfig(**values)  # type: ignore[arg-type]


def mav_cfg(sysid: int = VEH[0], compid: int = VEH[1]) -> MavlinkConfig:
    return MavlinkConfig(
        enabled=True,
        listen_host="127.0.0.1",
        listen_port=14550,
        vehicle_sysid=sysid,
        vehicle_compid=compid,
        radio_sysid=3,
        radio_compid=68,
        heartbeat_timeout_s=3.0,
        log_traffic=False,
        log_position=False,
        log_ring=100,
        max_rows=1000,
    )


def make(**over: object) -> ThermalSampler:
    return ThermalSampler(thermal_cfg(**over), mav_cfg())


def msg(
    name: str,
    t: float,
    src: tuple[int, int] = VEH,
    seq: int = 0,
    utc: float | None = None,
    **fields: object,
) -> MavMessage:
    return MavMessage(
        t_mono=t,
        t_utc=UTC0 + t if utc is None else utc,
        sysid=src[0],
        compid=src[1],
        seq=seq,
        msg_id=0,
        name=name,
        fields=dict(fields),
    )


def link(state: str = "OK", rx: int | None = 100) -> LinkInput:
    return LinkInput(
        state=state,
        age_s=0.2,
        rx_packets=rx,
        loss_before_pct=1.5,
        loss_after_pct=0.0,
        fec_rec=3,
        rssi_dbm=-50.0,
        snr_db=20.0,
    )


def take(
    s: ThermalSampler,
    t: float,
    *,
    lk: LinkInput | None = None,
    run: float | None = None,
    armed: str = "DISARMED",
) -> ThermalSample:
    return s.sample(now_mono=t, now_utc=UTC0 + t, link=lk, armed=armed, run_started_utc=run)


# ----- rule 1 -----


def test_vehicle_and_air_raw_imu_go_to_separate_fields() -> None:
    s = make()
    s.on_message(msg("RAW_IMU", 10.0, VEH, temperature=4550))
    s.on_message(msg("RAW_IMU", 10.0, AIR, temperature=6200))
    s.on_message(msg("RAW_IMU", 10.0, (2, 1), temperature=9900))
    row = take(s, 10.5)
    assert row.fc_imu_temp_c == pytest.approx(45.5)
    assert row.air_temp_mav_c == pytest.approx(62.0)
    assert row.air_temp_c == pytest.approx(62.0)
    assert row.air_temp_src == "mavlink"


def test_third_source_is_ignored() -> None:
    s = make()
    s.on_message(msg("HEARTBEAT", 1.0, (9, 9)))
    s.on_message(msg("RAW_IMU", 1.0, (9, 9), temperature=5000))
    row = take(s, 1.5)
    assert row.fc_hb_count == 0 and row.air_msg_count == 0
    assert row.fc_hb_age_s is None and row.fc_imu_temp_c is None and row.air_temp_mav_c is None
    assert row.fc_gap_messages is None


def test_equal_ids_go_to_vehicle_only() -> None:
    s = ThermalSampler(thermal_cfg(air_sysid=1, air_compid=1), mav_cfg(1, 1))
    s.on_message(msg("RAW_IMU", 1.0, (1, 1), temperature=4000))
    row = take(s, 1.2)
    assert row.fc_imu_temp_c == pytest.approx(40.0)
    assert row.air_temp_mav_c is None
    assert row.air_temp_c is None


# ----- rule 2 -----


def test_zero_temperature_is_none_for_both_sources() -> None:
    s = make()
    s.on_message(msg("RAW_IMU", 1.0, VEH, temperature=0))
    s.on_message(msg("RAW_IMU", 1.0, AIR, temperature=0))
    s.on_message(msg("MCU_STATUS", 1.0, VEH, MCU_temperature=0, MCU_voltage=3300))
    row = take(s, 1.1)
    assert row.fc_imu_temp_c is None and row.air_temp_mav_c is None and row.fc_mcu_temp_c is None
    assert row.fc_mcu_v == pytest.approx(3.3)


def test_scaling_of_voltages_and_battery_unknown() -> None:
    s = make()
    s.on_message(msg("POWER_STATUS", 1.0, VEH, Vcc=5120, Vservo=4980))
    s.on_message(msg("SYS_STATUS", 1.0, VEH, voltage_battery=65535))
    s.on_message(msg("MCU_STATUS", 1.0, VEH, MCU_temperature=5234, MCU_voltage=3310))
    row = take(s, 1.1)
    assert row.fc_vcc_v == pytest.approx(5.12)
    assert row.fc_vservo_v == pytest.approx(4.98)
    assert row.batt_v is None
    assert row.fc_mcu_temp_c == pytest.approx(52.34)
    s.on_message(msg("SYS_STATUS", 2.0, VEH, voltage_battery=12600))
    assert take(s, 2.1).batt_v == pytest.approx(12.6)


def test_missing_and_text_fields_are_none() -> None:
    s = make()
    s.on_message(msg("POWER_STATUS", 1.0, VEH, Vservo="high"))
    s.on_message(msg("RAW_IMU", 1.0, AIR, temperature="hot"))
    s.on_message(msg("SYS_STATUS", 1.0, VEH, voltage_battery=True))
    row = take(s, 1.1)
    assert row.fc_vcc_v is None and row.fc_vservo_v is None
    assert row.air_temp_mav_c is None and row.batt_v is None
    assert row.air_msg_count == 1


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_floats_are_none(bad: float) -> None:
    s = make()
    s.on_message(msg("RAW_IMU", 1.0, VEH, temperature=bad))
    s.on_message(msg("RAW_IMU", 1.0, AIR, temperature=bad))
    s.on_message(msg("POWER_STATUS", 1.0, VEH, Vcc=bad, Vservo=4980))
    s.on_message(msg("SYS_STATUS", 1.0, VEH, voltage_battery=bad))
    s.on_message(msg("MCU_STATUS", 1.0, VEH, MCU_temperature=bad, MCU_voltage=bad))
    row = take(s, 1.1)
    assert row.fc_imu_temp_c is None and row.air_temp_mav_c is None and row.air_temp_c is None
    assert row.fc_vcc_v is None and row.batt_v is None
    assert row.fc_mcu_temp_c is None and row.fc_mcu_v is None
    assert row.fc_vservo_v == pytest.approx(4.98)


def test_newer_message_with_missing_field_replaces_value() -> None:
    s = make()
    s.on_message(msg("POWER_STATUS", 1.0, VEH, Vcc=5000))
    s.on_message(msg("POWER_STATUS", 1.5, VEH))
    assert take(s, 1.6).fc_vcc_v is None


# ----- rule 3 -----


def test_value_at_max_age_is_kept_and_past_it_is_none() -> None:
    s = make()
    s.on_message(msg("RAW_IMU", 10.0, VEH, temperature=5000))
    s.on_message(msg("ATTITUDE", 10.0, VEH, time_boot_ms=42_000))
    s.on_page(PageReading(t_mono=10.0, soc_temp_c=61.0, radio_temp_c=55.0))
    at = take(s, 13.0)
    assert at.fc_imu_temp_c == pytest.approx(50.0)
    assert at.fc_boot_s == pytest.approx(42.0)
    assert at.air_temp_page_c == pytest.approx(61.0) and at.radio_temp_c == pytest.approx(55.0)
    past = take(s, 13.001)
    assert past.fc_imu_temp_c is None and past.fc_boot_s is None
    assert past.air_temp_page_c is None and past.radio_temp_c is None
    assert past.air_temp_c is None and past.air_temp_src == ""
    # The ages are not subject to the freshness rule.
    assert past.page_age_s == pytest.approx(3.001)


def test_expired_value_never_repeats() -> None:
    s = make()
    s.on_message(msg("POWER_STATUS", 0.0, VEH, Vcc=5000))
    values = [take(s, float(t)).fc_vcc_v for t in range(0, 10)]
    assert values[:4] == [pytest.approx(5.0)] * 4
    assert values[4:] == [None] * 6


def test_silent_sampler_row_is_empty() -> None:
    row = take(make(), 5.0)
    for name in MEASUREMENTS:
        assert getattr(row, name) is None, name
    assert row.fc_hb_count == 0 and row.air_msg_count == 0
    assert row.t0_source == "" and row.air_temp_src == "" and row.link_state == ""
    assert row.events == ()
    assert row.armed == "DISARMED"
    assert {f.name for f in dc_fields(ThermalSample)} >= set(MEASUREMENTS)


# ----- rules 4 to 6 -----


def test_counts_per_interval() -> None:
    s = make()
    for i in range(3):
        s.on_message(msg("HEARTBEAT", 0.1 * i, VEH, seq=i))
    s.on_message(msg("RAW_IMU", 0.5, AIR, temperature=5000))
    s.on_message(msg("SYSTEM_TIME", 0.6, AIR))
    first = take(s, 1.0)
    assert first.fc_hb_count == 3 and first.air_msg_count == 2
    second = take(s, 2.0)
    assert second.fc_hb_count == 0 and second.air_msg_count == 0


def test_ages_grow_across_samples_including_page() -> None:
    s = make()
    s.on_message(msg("HEARTBEAT", 1.0, VEH))
    s.on_message(msg("RAW_IMU", 1.0, AIR, temperature=5000))
    s.on_page(PageReading(t_mono=1.0, soc_temp_c=50.0, radio_temp_c=None))
    rows = [take(s, t) for t in (2.0, 3.0, 8.0)]
    assert [r.fc_hb_age_s for r in rows] == pytest.approx([1.0, 2.0, 7.0])
    assert [r.air_msg_age_s for r in rows] == pytest.approx([1.0, 2.0, 7.0])
    assert [r.page_age_s for r in rows] == pytest.approx([1.0, 2.0, 7.0])


def test_dropout_states_and_events_once() -> None:
    s = make()
    r0 = take(s, 0.0)
    assert r0.dropout is None and r0.events == ()
    s.on_message(msg("HEARTBEAT", 1.0, VEH))
    r1 = take(s, 1.0)
    assert r1.dropout is False and r1.events == ()
    at = take(s, 3.5)  # exactly at the threshold
    assert at.dropout is False and at.events == ()
    past = take(s, 3.6)
    assert past.dropout is True and past.events == ("dropout_start",)
    still = take(s, 4.6)
    assert still.dropout is True and still.events == ()
    s.on_message(msg("HEARTBEAT", 5.0, VEH))
    back = take(s, 5.1)
    assert back.dropout is False and back.events == ("dropout_end",)
    assert take(s, 5.5).events == ()


def test_gap_sum_with_wraparound_and_without_messages() -> None:
    s = make()
    for seq in (250, 251, 254, 255, 2):  # 0 + 2 + 0 + 2 lost
        s.on_message(msg("ATTITUDE", 1.0, VEH, seq=seq))
    assert take(s, 1.5).fc_gap_messages == 4
    assert take(s, 2.5).fc_gap_messages is None
    s.on_message(msg("ATTITUDE", 3.0, VEH, seq=3))
    assert take(s, 3.5).fc_gap_messages == 0
    # Air messages do not count toward the vehicle gap.
    s.on_message(msg("RAW_IMU", 4.0, AIR, seq=100))
    assert take(s, 4.5).fc_gap_messages is None


# ----- rule 8 -----


def test_fc_boot_adoption() -> None:
    s = make()
    s.on_message(msg("ATTITUDE", 10.0, VEH, utc=UTC0 + 10.0, time_boot_ms=30_000))
    row = take(s, 11.0)
    assert row.t0_source == "fc_boot"
    assert row.events == ("t0_fc_boot",)
    assert row.since_up_s == pytest.approx(31.0)
    assert take(s, 12.0).events == ()


def test_first_packet_then_replaced_by_fc_boot() -> None:
    s = make()
    assert take(s, 1.0, lk=link(rx=0)).t0_source == ""
    row = take(s, 2.0, lk=link(rx=10))
    assert row.t0_source == "first_packet" and row.events == ("t0_first_packet",)
    assert row.since_up_s == pytest.approx(0.0)
    assert take(s, 3.0, lk=link(rx=10)).events == ()
    s.on_message(msg("ATTITUDE", 3.5, VEH, utc=UTC0 + 3.5, time_boot_ms=1_500))
    later = take(s, 4.0, lk=link(rx=10))
    assert later.t0_source == "fc_boot" and later.events == ("t0_fc_boot",)
    assert later.since_up_s == pytest.approx(2.0)


def test_stale_link_packets_do_not_set_first_packet() -> None:
    s = make()
    row = take(s, 1.0, lk=link(state="STALE", rx=50))
    assert row.t0_source == "" and row.events == ()


def test_restart_during_run_keeps_reference() -> None:
    s = make()
    s.on_message(msg("ATTITUDE", 10.0, VEH, utc=UTC0 + 10.0, time_boot_ms=10_000))
    take(s, 10.0, run=UTC0 + 10.0)
    # Restart: boot time starts again from 1 s at t=40.
    s.on_message(msg("ATTITUDE", 40.0, VEH, utc=UTC0 + 40.0, time_boot_ms=1_000))
    row = take(s, 41.0, run=UTC0 + 10.0)
    assert row.events == ("fc_reboot",)
    assert row.since_up_s == pytest.approx(41.0)  # continuous from the first boot at UTC0 + 0
    assert row.run_s == pytest.approx(31.0)
    s.on_message(msg("ATTITUDE", 42.0, VEH, utc=UTC0 + 42.0, time_boot_ms=3_000))
    again = take(s, 42.0, run=UTC0 + 10.0)
    assert again.events == ()
    assert again.since_up_s == pytest.approx(42.0)


def test_restart_outside_run_moves_reference() -> None:
    s = make()
    s.on_message(msg("ATTITUDE", 10.0, VEH, utc=UTC0 + 10.0, time_boot_ms=10_000))
    take(s, 10.0)
    s.on_message(msg("ATTITUDE", 40.0, VEH, utc=UTC0 + 40.0, time_boot_ms=1_000))
    row = take(s, 41.0)
    assert row.events == ("fc_reboot",)
    assert row.since_up_s == pytest.approx(2.0)
    assert row.t0_source == "fc_boot"


def test_jitter_is_not_a_restart() -> None:
    s = make()
    s.on_message(msg("ATTITUDE", 10.0, VEH, utc=UTC0 + 10.0, time_boot_ms=10_000))
    take(s, 10.0)
    s.on_message(msg("ATTITUDE", 20.0, VEH, utc=UTC0 + 22.0, time_boot_ms=20_000))
    s.on_message(msg("ATTITUDE", 21.0, VEH, utc=UTC0 + 19.0, time_boot_ms=21_000))
    row = take(s, 21.0)
    assert row.events == ()
    assert row.since_up_s == pytest.approx(21.0)


# ----- rule 9 -----


def _primed() -> ThermalSampler:
    s = make()
    s.on_message(msg("HEARTBEAT", 1.0, VEH, seq=1))
    s.on_message(msg("ATTITUDE", 1.0, VEH, seq=2, utc=UTC0 + 1.0, time_boot_ms=1_000))
    s.on_message(msg("RAW_IMU", 1.0, AIR, temperature=5000))
    s.on_page(PageReading(t_mono=1.0, soc_temp_c=50.0, radio_temp_c=40.0))
    take(s, 1.0)
    return s


def test_begin_run_with_silent_vehicle_and_no_link_clears() -> None:
    s = _primed()
    s.begin_run(10.0, None)
    row = take(s, 10.0, run=UTC0 + 10.0)
    assert row.fc_hb_age_s is None and row.dropout is None
    assert row.air_msg_age_s is None and row.page_age_s is None
    assert row.since_up_s is None and row.t0_source == ""
    assert row.events == ()
    # The gap baseline is cleared: the next message starts a new baseline.
    s.on_message(msg("HEARTBEAT", 11.0, VEH, seq=200))
    assert take(s, 11.0, run=UTC0 + 10.0).fc_gap_messages == 0


def test_begin_run_clear_forgets_the_dropout_state() -> None:
    s = _primed()
    assert take(s, 10.0).events == ("dropout_start",)
    s.begin_run(10.0, None)
    s.on_message(msg("HEARTBEAT", 11.0, VEH, seq=5))
    row = take(s, 11.0, run=UTC0 + 10.0)
    assert row.dropout is False and row.events == ()  # no unpaired dropout_end


def test_begin_run_with_zero_packets_clears() -> None:
    s = _primed()
    s.begin_run(10.0, link(rx=0))
    assert take(s, 10.0).fc_hb_age_s is None


def test_begin_run_with_talking_vehicle_keeps_memory() -> None:
    s = _primed()
    s.begin_run(3.0, None)
    row = take(s, 3.0)
    assert row.fc_hb_age_s == pytest.approx(2.0)
    assert row.t0_source == "fc_boot" and row.page_age_s == pytest.approx(2.0)


def test_begin_run_with_link_packets_keeps_memory() -> None:
    s = _primed()
    s.begin_run(10.0, link(rx=5))
    row = take(s, 10.0)
    assert row.fc_hb_age_s == pytest.approx(9.0)
    assert row.dropout is True
    assert row.t0_source == "fc_boot"


# ----- rules 10 to 12 -----


def test_page_is_preferred_over_mavlink() -> None:
    s = make()
    s.on_message(msg("RAW_IMU", 1.0, AIR, temperature=5000))
    s.on_page(PageReading(t_mono=1.0, soc_temp_c=58.0, radio_temp_c=47.0))
    row = take(s, 1.5)
    assert row.air_temp_c == pytest.approx(58.0) and row.air_temp_src == "page"
    assert row.air_temp_page_c == pytest.approx(58.0)
    assert row.air_temp_mav_c == pytest.approx(50.0)
    assert row.radio_temp_c == pytest.approx(47.0)


def test_mavlink_used_when_page_too_old() -> None:
    s = make()
    s.on_page(PageReading(t_mono=1.0, soc_temp_c=58.0, radio_temp_c=47.0))
    s.on_message(msg("RAW_IMU", 5.0, AIR, temperature=5100))
    row = take(s, 5.5)
    assert row.air_temp_c == pytest.approx(51.0) and row.air_temp_src == "mavlink"
    assert row.air_temp_page_c is None and row.radio_temp_c is None


def test_page_with_no_processor_value_falls_back() -> None:
    s = make()
    s.on_message(msg("RAW_IMU", 1.0, AIR, temperature=5100))
    s.on_page(PageReading(t_mono=1.0, soc_temp_c=None, radio_temp_c=44.0))
    row = take(s, 1.5)
    assert row.air_temp_page_c is None
    assert row.air_temp_c == pytest.approx(51.0) and row.air_temp_src == "mavlink"
    assert row.radio_temp_c == pytest.approx(44.0)


def test_link_values_pass_through_when_current() -> None:
    row = take(make(), 1.0, lk=link())
    assert row.link_state == "OK"
    assert row.link_age_s == pytest.approx(0.2) and row.rx_packets == 100
    assert row.loss_before_pct == pytest.approx(1.5) and row.loss_after_pct == 0.0
    assert row.fec_rec == 3 and row.rssi_dbm == -50.0 and row.snr_db == 20.0


@pytest.mark.parametrize("state", ["STALE", "DISCONNECTED", None])
def test_link_values_blank_when_not_current(state: str | None) -> None:
    lk = None if state is None else link(state=state)
    row = take(make(), 1.0, lk=lk)
    assert row.link_state == ("" if state is None else state)
    for name in (
        "link_age_s",
        "rx_packets",
        "loss_before_pct",
        "loss_after_pct",
        "fec_rec",
        "rssi_dbm",
        "snr_db",
    ):
        assert getattr(row, name) is None, name


def test_events_are_returned_once() -> None:
    s = make()
    s.on_message(msg("HEARTBEAT", 0.0, VEH))
    s.on_message(msg("ATTITUDE", 0.0, VEH, utc=UTC0, time_boot_ms=500))
    first = take(s, 0.5)
    assert first.events == ("t0_fc_boot",)
    assert take(s, 1.0).events == ()
    dropped = take(s, 3.0)
    assert dropped.events == ("dropout_start",)
    assert take(s, 4.0).events == ()
