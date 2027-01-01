from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path
from typing import Any

import pytest
from pymavlink.dialects.v20 import ardupilotmega as mav

from gcspanel.clock import FakeClock
from gcspanel.mavlink.types import MavMessage
from gcspanel.recorder import (
    CSV_COLUMNS,
    SessionRecorder,
    export_csv,
    list_sessions,
    redact_position,
    redact_secrets,
    redact_settings,
)
from gcspanel.wfb.model import (
    RxRecord,
    SettingsRecord,
    antenna_views,
    best_antenna,
    parse_line,
    rx_metrics,
    rx_state,
)

FIXTURE = Path(__file__).parent / "fixtures" / "session_small.jsonl"
T = 1_800_000_000.0
RX = b'{"type": "rx", "id": "video rx", "packets": {"all": [1, 2]}, "x": 1.50}\n'
TX = b'{"type":"tx","id":"mavlink tx","packets":{"injected":[3,4],"dropped":[0,0]}}\n'
SETTINGS: dict[str, Any] = {
    "type": "settings",
    "profile": "secret-profile",
    "is_cluster": False,
    "wlans": ["sim0", "sim1"],
    "settings": {
        "common": {
            "version": "26.11",
            "log_interval": 1000,
            "wifi_channel": 165,
            "wifi_region": "US",
            "set_nm_unmanaged": True,
        },
        "gs_video": {
            "fec_k": 8,
            "fec_n": 12,
            "fec_type": "VDM_RS",
            "fec_timeout": 0,
            "fec_delay": 5,
            "keypair": "/x/y.key",
            "streams": [{"name": "secret-stream"}],
            "nested": {"fec_k": 77123, "deeper": {"token": "secret-token", "ratio": 0.5}},
        },
        "fec_k": 88123,
    },
    "unknown": {"common": {"version": "secret-version"}, "nothing": None},
}
REDACTED: dict[str, Any] = {
    "type": "settings",
    "profile": "str",
    "is_cluster": "bool",
    "wlans": "list",
    "settings": {
        "common": {
            "version": "26.11",
            "log_interval": 1000,
            "wifi_channel": 165,
            "wifi_region": "US",
            "set_nm_unmanaged": "bool",
        },
        "gs_video": {
            "fec_k": 8,
            "fec_n": 12,
            "fec_type": "VDM_RS",
            "fec_timeout": 0,
            "fec_delay": 5,
            "keypair": "str",
            "streams": "list",
            "nested": {"fec_k": "int", "deeper": {"token": "str", "ratio": "float"}},
        },
        "fec_k": "int",
    },
    "unknown": {"common": {"version": "str"}, "nothing": "NoneType"},
}


@pytest.fixture
def recorder(tmp_path: Path, fake_clock: FakeClock) -> SessionRecorder:
    return SessionRecorder(tmp_path, clock=fake_clock)


def read_lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        assert file.readline().startswith("# statistics are per interval (about 1 s); ")
        reader = csv.DictReader(file)
        rows = list(reader)
        assert reader.fieldnames == list(CSV_COLUMNS)
    return rows


def test_round_trip_and_every_line_is_on_disk_at_once(recorder: SessionRecorder) -> None:
    expected: list[dict[str, Any]] = []

    def check(kind: str, data: object) -> None:
        expected.append({"t": T + len(expected), "kind": kind, "data": data})
        assert read_lines(recorder.path) == expected

    recorder.write_event(T, "session_start")
    check("event", {"event": "session_start"})
    recorder.write_settings(T + 1, SETTINGS)
    check("settings", REDACTED)
    recorder.write_raw(T + 2, "rx", RX)
    check("rx", json.loads(RX))
    recorder.write_raw(T + 3, "tx", TX)
    check("tx", json.loads(TX))
    recorder.write_marker(T + 4, 1, None)
    check("marker", {"number": 1, "note": None})
    recorder.write_marker(T + 5, 1, "flicker")
    check("marker", {"number": 1, "note": "flicker"})
    recorder.write_check(T + 6, "antennas", True)
    check("check", {"id": "antennas", "value": True})
    recorder.write_event(T + 7, "parse_error", count=2)
    check("event", {"event": "parse_error", "count": 2})
    recorder.close()
    recorder.close()
    assert read_lines(recorder.path) == expected


def test_raw_record_text_is_kept_as_received(recorder: SessionRecorder) -> None:
    recorder.write_raw(T, "rx", RX)
    assert RX.strip() in recorder.path.read_bytes()


def test_raw_record_with_inner_newline_stays_on_one_line(recorder: SessionRecorder) -> None:
    recorder.write_raw(T, "rx", RX.replace(b", ", b",\r\n"))
    text = recorder.path.read_bytes()
    assert text.count(b"\n") == 1
    assert json.loads(text)["data"] == json.loads(RX)


@pytest.mark.parametrize("line", [json.dumps(SETTINGS).encode(), TX, b"{", b""])
def test_raw_refuses_anything_but_the_named_kind(recorder: SessionRecorder, line: bytes) -> None:
    with pytest.raises(ValueError, match="not a valid rx record"):
        recorder.write_raw(T, "rx", line)
    assert recorder.path.read_bytes() == b""


def test_file_name_is_utc_and_unique_within_a_second(tmp_path: Path) -> None:
    clock = FakeClock(utc=T)
    paths = [SessionRecorder(tmp_path, clock=clock).path for _ in range(3)]
    assert [p.name for p in paths] == [
        "session-20270115T080000Z.jsonl",
        "session-20270115T080000Z-2.jsonl",
        "session-20270115T080000Z-3.jsonl",
    ]
    assert {p.parent for p in paths} == {tmp_path / "sessions"}


def test_started_utc(recorder: SessionRecorder, fake_clock: FakeClock) -> None:
    fake_clock.advance(5)
    assert recorder.started_utc == T


def test_redaction_keeps_only_the_allowlist() -> None:
    assert redact_settings(SETTINGS) == REDACTED


def test_redaction_of_lists_dotted_keys_and_deep_nesting() -> None:
    # A list is never kept, and a key that contains dots is one name, not a path.
    raw = {"settings.common.version": "a", "settings": {"common": {"version": ["b"]}}}
    assert redact_settings(raw) == {
        "settings.common.version": "str",
        "settings": {"common": {"version": "list"}},
    }
    deep: dict[str, object] = {"key": "secret"}
    for _ in range(5000):
        deep = {"d": deep}
    assert "secret" not in json.dumps(redact_settings(deep))


def test_file_holds_none_of_the_replaced_values(recorder: SessionRecorder) -> None:
    record = parse_line(json.dumps(SETTINGS).encode())
    assert isinstance(record, SettingsRecord)
    recorder.write_settings(T, record.raw)
    text = recorder.path.read_text(encoding="utf-8")
    for value in ("secret", "y.key", "sim0", "sim1", "77123", "88123", "0.5"):
        assert value not in text


def test_export_matches_the_model(tmp_path: Path) -> None:
    out = tmp_path / "exports" / "small.csv"
    result = export_csv(FIXTURE, out, default_interval_ms=1000)
    rows = read_csv(out)
    assert (result.out_path, result.rows, result.markers, result.skipped_lines) == (out, 9, 2, 0)
    assert [(r["kind"], r["record_state"] or r["event"] or r["marker_number"]) for r in rows] == [
        ("event", "session_start"),
        ("event", "connected"),
        ("rx", "FEC ACTIVE"),
        ("tx", "OK"),
        ("marker", "1"),
        ("rx", "LOSS"),
        ("marker", "2"),
        ("rx", "NO SIGNAL"),
        ("event", "session_end"),
    ]
    assert rows[1]["iso_utc"] == "2027-01-15T08:00:00.100Z"

    def text(value: object) -> str:
        return "" if value is None else str(value)

    records = [entry["data"] for entry in read_lines(FIXTURE) if entry["kind"] == "rx"]
    rx_rows = [row for row in rows if row["kind"] == "rx"]
    for data, row in zip(records, rx_rows, strict=True):
        record = parse_line(json.dumps(data).encode())
        assert isinstance(record, RxRecord)
        metrics = rx_metrics(record, interval_s=0.5, interval_assumed=False)
        state = rx_state(
            connected=True, record=record, age_s=0, stale_after_s=math.inf, metrics=metrics
        )
        before, after = metrics.loss_before_fec, metrics.loss_after_fec
        best = best_antenna(antenna_views(record))
        expected = {
            "stream": "video rx",
            "record_state": state.value,
            **{
                key: record.interval.get(key)
                for key in ("all", "out", "lost", "fec_rec", "frags", "frags_lost")
            },
            "loss_before_fec_pct": None if before is None else before * 100,
            "loss_after_fec_pct": None if after is None else after * 100,
            "errors": metrics.errors,
            "out_bitrate_bps": metrics.out_bitrate_bps,
            "best_rssi_dbm": best and best.entry.rssi_avg,
            "best_snr_db": best and best.entry.snr_avg,
        }
        assert {key: row[key] for key in expected} == {k: text(v) for k, v in expected.items()}

    # Written out once by hand: 400000 bytes in the 0.5 s interval from the settings record.
    first = rx_rows[0]
    assert (first["out_bitrate_bps"], first["loss_before_fec_pct"]) == ("6400000.0", "1.25")
    assert (first["best_rssi_dbm"], first["best_snr_db"]) == ("-50", "")


def test_missing_values_export_as_empty_cells(tmp_path: Path) -> None:
    export_csv(FIXTURE, tmp_path / "o.csv", default_interval_ms=1000)
    row = [r for r in read_csv(tmp_path / "o.csv") if r["kind"] == "rx"][-1]
    assert (row["all"], row["frags"]) == ("0", "0")
    filled = {"t_utc", "iso_utc", "kind", "stream", "record_state", "all", "frags"}
    assert {key for key, value in row.items() if value != ""} == filled


def test_marker_exports_once_with_its_later_note(tmp_path: Path) -> None:
    export_csv(FIXTURE, tmp_path / "o.csv", default_interval_ms=1000)
    markers = [r for r in read_csv(tmp_path / "o.csv") if r["kind"] == "marker"]
    assert [(r["t_utc"], r["marker_number"], r["marker_note"]) for r in markers] == [
        ("1800000001.2", "1", "flicker"),
        ("1800000001.7", "2", ""),
    ]


def test_export_skips_and_counts_bad_lines(tmp_path: Path) -> None:
    session = tmp_path / "s.jsonl"
    good = b'{"t":1800000000,"kind":"event","data":{"event":"connected"}}\n'
    bad = [
        b"\xff\n",
        b"[]\n",
        b'{"kind":"event","data":{"event":"no time"}}\n',
        b'{"t":1e300,"kind":"event","data":{"event":"bad time"}}\n',
        b'{"t":NaN,"kind":"event","data":{"event":"bad time"}}\n',
        b'{"t":1800000000,"kind":"rx","data":{"type":"rx"}}\n',
        b'{"t":1800000000,"kind":"marker","data":{"note":"no number"}}\n',
        good[:-9],
    ]
    later = b'{"t":1800000000,"kind":"later_kind","data":{}}\n'
    session.write_bytes(good + later + b"".join(bad))
    result = export_csv(session, tmp_path / "o.csv", default_interval_ms=1000)
    assert (result.rows, result.markers, result.skipped_lines) == (1, 0, len(bad))


def test_export_uses_the_default_interval_without_settings(
    recorder: SessionRecorder, tmp_path: Path
) -> None:
    line = b'{"type":"rx","id":"\\ud800","packets":{"out_bytes":[1000,1000]}}'
    recorder.write_raw(T, "rx", line)
    export_csv(recorder.path, tmp_path / "o.csv", default_interval_ms=2000)
    assert read_csv(tmp_path / "o.csv")[0]["out_bitrate_bps"] == "4000.0"


def test_export_never_overwrites_the_session(recorder: SessionRecorder) -> None:
    recorder.write_event(T, "session_start")
    before = recorder.path.read_bytes()
    with pytest.raises(ValueError, match="overwrite"):
        export_csv(recorder.path, recorder.path, default_interval_ms=1000)
    assert recorder.path.read_bytes() == before


def test_list_sessions_newest_first(tmp_path: Path) -> None:
    assert list_sessions(tmp_path) == ()
    clock = FakeClock(utc=T)
    first, second = (SessionRecorder(tmp_path, clock=clock) for _ in range(2))
    clock.advance(60)
    third = SessionRecorder(tmp_path, clock=clock)
    third.write_event(T + 60, "session_start")
    foreign = tmp_path / "sessions" / "session-other.jsonl"
    foreign.touch()

    found = list_sessions(tmp_path)
    assert [s.path for s in found] == [third.path, second.path, first.path, foreign]
    assert [s.started_utc for s in found] == [T + 60, T, T, None]
    assert found[0].size_bytes == third.path.stat().st_size > 0


# Telemetry

COORDINATE = re.compile(r"lat|lon|lng|alt", re.IGNORECASE)
CREDENTIAL = re.compile(r"key|passw|passp|secret|auth|token|cred|login|ssid|uri|url", re.IGNORECASE)
# Reviewed: names that only look like a coordinate.
NOT_COORDINATES = {
    "alt_error",
    "altitude_minimum_delta",
    "altitude_type",
    "health",
    "healthy",
    "onboard_control_sensors_health",
    "onboard_control_sensors_health_extended",
    "rfHealth",
    "rtk_health",
    "terrain_alt_variance",
}


def message(name: str = "ATTITUDE", **fields: object) -> MavMessage:
    return MavMessage(1000.0, T, sysid=1, compid=1, seq=7, msg_id=30, name=name, fields=fields)


def test_position_fields_become_type_names() -> None:
    fields = {"lat": 123, "lon": -4, "alt": 1.5, "relative_alt": None, "vx": 9}
    assert redact_position("GLOBAL_POSITION_INT", fields) == {
        "lat": "int",
        "lon": "int",
        "alt": "float",
        "relative_alt": "NoneType",
        "vx": 9,
    }
    assert redact_position("HOME_POSITION", {"x": 1.0, "q": (1.0, 0.0)}) == {
        "x": "float",
        "q": "tuple",
    }


@pytest.mark.parametrize(
    ("name", "redacted", "kept"),
    [
        ("COMMAND_INT", "x y z", "param1 param4 frame"),
        ("MISSION_ITEM", "x y z", "param1 param4 seq"),
        ("MISSION_ITEM_INT", "x y z", "param1 param4 seq"),
        ("COMMAND_LONG", "param5 param6 param7", "param1 param2 param3 param4"),
        ("LOCAL_POSITION_NED", "x y z", "vx vy vz"),
        ("SET_POSITION_TARGET_LOCAL_NED", "x y z", "vx afx yaw"),
        ("ODOMETRY", "x y z", "vx q rollspeed"),
        ("CONTROL_SYSTEM_STATE", "x_pos y_pos z_pos", "x_vel x_acc"),
        ("TRAJECTORY_REPRESENTATION_WAYPOINTS", "pos_x pos_y pos_z", "vel_x acc_x"),
        ("SAFETY_ALLOWED_AREA", "p1x p1y p1z p2x p2y p2z", "frame"),
        ("DEEPSTALL", "landing_lat landing_lon path_lat arc_entry_lon altitude", "stage"),
        ("CAMERA_FOV_STATUS", "lat_camera lon_camera alt_camera lat_image alt_image", "q hfov"),
        ("UTM_GLOBAL_POSITION", "lat next_lat next_lon next_alt", "vx"),
        ("OPEN_DRONE_ID_SYSTEM", "operator_latitude operator_longitude operator_altitude_geo", ""),
        ("OPEN_DRONE_ID_LOCATION", "latitude altitude_barometric height", "direction"),
        ("OPEN_DRONE_ID_MESSAGE_PACK", "messages", "msg_pack_size"),
        ("UAVIONIX_ADSB_OUT_DYNAMIC", "gpsLat gpsLon gpsAlt baroAltMSL", "velVert"),
        ("ALTITUDE", "altitude_monotonic altitude_amsl altitude_local altitude_relative", ""),
        ("GPS_RTK", "baseline_a_mm baseline_b_mm baseline_c_mm", "accuracy"),
        ("MOUNT_CONTROL", "input_a input_b input_c", "save_position"),
        ("TUNNEL", "payload", "payload_type payload_length"),
        ("GPS_RTCM_DATA", "data", "flags len"),
        ("DATA_TRANSMISSION_HANDSHAKE", "payload", "width height"),
        ("ATTITUDE", "", "roll pitch yaw"),
        ("VIBRATION", "", "vibration_x vibration_y vibration_z"),
        ("SCALED_IMU", "", "xacc ygyro zmag"),
        ("MANUAL_CONTROL", "", "x y z"),
        ("NAV_CONTROLLER_OUTPUT", "", "alt_error wp_dist"),
    ],
)
def test_positions_under_other_names(name: str, redacted: str, kept: str) -> None:
    (cls,) = [c for c in mav.mavlink_map.values() if c.msgname == name]
    result = redact_position(name, dict.fromkeys(cls.fieldnames, 0.001))
    assert {key: result[key] for key in redacted.split()} == dict.fromkeys(
        redacted.split(), "float"
    )
    assert {key: result[key] for key in kept.split()} == dict.fromkeys(kept.split(), 0.001)


def test_no_coordinate_field_of_the_dialect_is_logged() -> None:
    """A dialect update that adds a coordinate under a new name fails here for review."""
    logged: set[str] = set()
    xyz_logged: set[str] = set()
    for cls in mav.mavlink_map.values():
        result = redact_position(cls.msgname, dict.fromkeys(cls.fieldnames, 0.001))
        logged |= {f for f, v in result.items() if v == 0.001 and COORDINATE.search(f)}
        if any(result.get(axis) == 0.001 for axis in "xyz"):
            xyz_logged.add(cls.msgname)
    assert logged == NOT_COORDINATES
    assert xyz_logged == {"MANUAL_CONTROL", "VISION_SPEED_ESTIMATE"}


@pytest.mark.parametrize(("command", "hidden"), [(205, True), (42006, True), (400, False)])
@pytest.mark.parametrize("name", ["COMMAND_LONG", "COMMAND_INT", "MISSION_ITEM_INT"])
def test_first_parameters_of_a_command_that_puts_a_position_there(
    name: str, command: int, hidden: bool
) -> None:
    result = redact_position(name, {"command": command, "param1": 0.001, "param4": 0.002})
    expected = ("float", "float") if hidden else (0.001, 0.002)
    assert (result["command"], result["param1"], result["param4"]) == (command, *expected)


@pytest.mark.parametrize(
    ("name", "label", "value", "hidden"),
    [
        ("PARAM_VALUE", {"param_id": "AHRS_ORIG_LAT"}, "param_value", True),
        ("PARAM_VALUE", {"param_id": "ATC_RAT_RLL_P"}, "param_value", False),
        ("PARAM_SET", {}, "param_value", True),
        ("NAMED_VALUE_FLOAT", {"name": "tgt_lon"}, "value", True),
        ("NAMED_VALUE_FLOAT", {"name": "rpm"}, "value", False),
        ("GOPRO_GET_RESPONSE", {}, "value", False),
    ],
)
def test_named_values_are_judged_by_their_name(
    name: str, label: dict[str, str], value: str, hidden: bool
) -> None:
    result = redact_position(name, {**label, value: 0.001})
    assert result == {**label, value: "float" if hidden else 0.001}


SECRETS = [
    ("SETUP_SIGNING", "secret_key"),
    ("WIFI_CONFIG_AP", "password"),
    ("WIFI_CONFIG_AP", "ssid"),
    ("CHANGE_OPERATOR_CONTROL", "passkey"),
    ("AUTH_KEY", "key"),
    ("AIRLINK_AUTH", "login"),
    ("AIRLINK_AUTH", "password"),
    ("SECURE_COMMAND", "data"),
    ("SECURE_COMMAND_REPLY", "data"),
    ("VIDEO_STREAM_INFORMATION", "uri"),
    ("HERELINK_VIDEO_STREAM_INFORMATION", "uri"),
    ("RESOURCE_REQUEST", "uri"),
    ("CAMERA_INFORMATION", "cam_definition_uri"),
    ("CAMERA_IMAGE_CAPTURED", "file_url"),
]


@pytest.mark.parametrize("keep", [False, True])
def test_credentials_are_never_logged(recorder: SessionRecorder, keep: bool) -> None:
    for name, field in SECRETS:
        (cls,) = [c for c in mav.mavlink_map.values() if c.msgname == name]
        assert field in cls.fieldnames
        recorder.write_mavlink(T, message(name, **{field: "hunter2"}), keep_position=keep)
    recorder.close()
    assert b"hunter2" not in recorder.path.read_bytes()
    fields = [line["data"]["fields"] for line in read_lines(recorder.path)]
    assert fields == [{field: "str"} for _, field in SECRETS]


def test_no_credential_field_of_the_dialect_is_logged() -> None:
    """A dialect update that adds a credential under a new name fails here for review."""
    logged: set[str] = set()
    for cls in mav.mavlink_map.values():
        result = redact_secrets(cls.msgname, dict.fromkeys(cls.fieldnames, 0.001))
        logged |= {f for f, v in result.items() if v == 0.001 and CREDENTIAL.search(f)}
    # `authentication_*` is broadcast in the clear by Remote ID.
    assert logged == {"authentication_data", "authentication_type", "uri_type"}


@pytest.mark.parametrize(
    ("param_id", "expected"),
    [("WIFI_PASSWORD", "str"), ("WIFI_SSID", "str"), ("SYSID_THISMAV", "1")],
)
def test_a_parameter_with_a_credential_is_judged_by_its_name(param_id: str, expected: str) -> None:
    fields = {"param_id": param_id, "param_value": "1"}
    assert redact_secrets("PARAM_EXT_SET", fields) == {
        "param_id": param_id,
        "param_value": expected,
    }


def test_an_unknown_message_holds_no_frame_unless_positions_are_kept(
    recorder: SessionRecorder,
) -> None:
    unknown = message("UNKNOWN_54321", data="fd0102")
    recorder.write_mavlink(T, unknown, keep_position=False)
    recorder.write_mavlink(T, unknown, keep_position=True)
    recorder.close()
    fields = [line["data"]["fields"] for line in read_lines(recorder.path)]
    assert fields == [{"data": "str"}, {"data": "fd0102"}]


def test_mavlink_lines_are_flushed_at_most_once_per_second(
    recorder: SessionRecorder, fake_clock: FakeClock
) -> None:
    def kinds() -> list[str]:
        return [line["kind"] for line in read_lines(recorder.path)]

    recorder.write_event(T, "session_start")
    recorder.write_mavlink(T, message(roll=0.5), keep_position=False)
    fake_clock.advance(0.9)
    recorder.flush_if_due()
    assert kinds() == ["event"]
    fake_clock.advance(0.2)
    recorder.flush_if_due()
    assert kinds() == ["event", "mavlink"]
    assert read_lines(recorder.path)[1]["data"] == {
        "sysid": 1,
        "compid": 1,
        "seq": 7,
        "msg_id": 30,
        "name": "ATTITUDE",
        "fields": {"roll": 0.5},
    }
    recorder.write_mavlink(T, message(), keep_position=False)
    recorder.write_armed(T, "ARMED", "ARMED")  # every other kind is flushed at once
    assert kinds() == ["event", "mavlink", "mavlink", "armed"]


def test_export_has_armed_rows_and_no_mavlink_rows(
    recorder: SessionRecorder, tmp_path: Path
) -> None:
    recorder.write_mavlink(T, message(), keep_position=False)
    recorder.write_armed(T, "ARMED", "ARMED")
    recorder.write_armed(T + 1, "UNKNOWN", "ARMED")
    recorder.close()
    result = export_csv(recorder.path, tmp_path / "o.csv", default_interval_ms=1000)
    rows = [(row["kind"], row["event"]) for row in read_csv(tmp_path / "o.csv")]
    assert rows == [("armed", "ARMED"), ("armed", "UNKNOWN")]
    assert (result.rows, result.skipped_lines) == (2, 0)
