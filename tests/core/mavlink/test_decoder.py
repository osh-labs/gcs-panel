from __future__ import annotations

import json
import math
from typing import Any

import pytest
from pymavlink.dialects.v20 import ardupilotmega as mav

from gcspanel.mavlink.decoder import MavDecoder, decode_radio_status
from gcspanel.mavlink.types import MavMessage


def frame(msg: Any, *, seq: int = 0, source: tuple[int, int] = (1, 1), v1: bool = False) -> bytes:
    encoder = mav.MAVLink(None, srcSystem=source[0], srcComponent=source[1])
    encoder.seq = seq
    return bytes(msg.pack(encoder, force_mavlink1=v1))


def heartbeat(base_mode: int = 0) -> Any:
    return mav.MAVLink_heartbeat_message(2, 3, base_mode, 0, 4, 3)


def attitude(roll: float = 0.5) -> Any:
    return mav.MAVLink_attitude_message(1000, roll, 0.0, 0.0, 0.0, 0.0, 0.0)


def position() -> Any:
    return mav.MAVLink_global_position_int_message(1000, 50_000, -50_000, 0, 0, 0, 0, 0, 0)


def feed(decoder: MavDecoder, data: bytes) -> list[MavMessage]:
    return decoder.feed(data, t_mono=10.0, t_utc=20.0)


def test_one_frame() -> None:
    decoder = MavDecoder()
    [msg] = feed(decoder, frame(heartbeat(128), seq=7, source=(4, 9)))
    assert (msg.t_mono, msg.t_utc) == (10.0, 20.0)
    assert (msg.sysid, msg.compid, msg.seq, msg.msg_id, msg.name) == (4, 9, 7, 0, "HEARTBEAT")
    assert msg.fields["base_mode"] == 128
    assert decoder.bad_bytes == 0


def test_three_frames_in_one_buffer() -> None:
    data = frame(heartbeat()) + frame(attitude(), seq=1) + frame(position(), seq=2)
    messages = feed(MavDecoder(), data)
    assert [m.name for m in messages] == ["HEARTBEAT", "ATTITUDE", "GLOBAL_POSITION_INT"]
    assert [m.seq for m in messages] == [0, 1, 2]
    assert messages[2].fields["lat"] == 50_000


@pytest.mark.parametrize("cut", [1, 2, 5, 12])
def test_split_frame(cut: int) -> None:
    decoder = MavDecoder()
    data = frame(heartbeat())
    assert feed(decoder, data[:cut]) == []
    assert [m.name for m in feed(decoder, data[cut:])] == ["HEARTBEAT"]
    assert decoder.bad_bytes == 0


def test_garbage_before_a_frame() -> None:
    decoder = MavDecoder()
    assert [m.name for m in feed(decoder, b"\x00\x01\x02" + frame(heartbeat()))] == ["HEARTBEAT"]
    assert decoder.bad_bytes == 3


def test_corrupt_frame_is_counted_and_skipped() -> None:
    decoder = MavDecoder()
    bad = bytearray(frame(attitude()))
    bad[12] ^= 0xFF
    assert [m.name for m in feed(decoder, bytes(bad) + frame(heartbeat()))] == ["HEARTBEAT"]
    assert decoder.bad_bytes == len(bad)


def test_mavlink_1_frame() -> None:
    data = frame(heartbeat(), seq=3, source=(1, 2), v1=True)
    assert data[0] == 0xFE
    [msg] = feed(MavDecoder(), data)
    assert (msg.name, msg.seq, msg.sysid, msg.compid) == ("HEARTBEAT", 3, 1, 2)


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_non_finite_field_is_none(value: float) -> None:
    [msg] = feed(MavDecoder(), frame(attitude(value)))
    assert msg.fields["roll"] is None
    assert msg.fields["pitch"] == 0.0


def test_character_field_is_text() -> None:
    [msg] = feed(MavDecoder(), frame(mav.MAVLink_statustext_message(6, b"synthetic")))
    assert msg.fields["text"] == "synthetic"


def test_fields_are_json_serializable() -> None:
    covariance = [math.nan] * 21
    odometry = mav.MAVLink_odometry_message(
        0, 0, 0, 0.0, 0.0, 0.0, [1.0, 0.0, 0.0, 0.0], *[0.0] * 6, covariance, covariance
    )
    data = (
        frame(odometry)
        + frame(mav.MAVLink_statustext_message(6, b"\xff\xfe"))
        + frame(mav.MAVLink_param_value_message(b"SYNTHETIC", 1.0, 9, 1, 0))
    )
    messages = feed(MavDecoder(), data)
    assert len(messages) == 3
    for msg in messages:
        json.dumps(msg.fields, allow_nan=False)
    assert messages[0].fields["q"] == (1.0, 0.0, 0.0, 0.0)
    assert messages[0].fields["pose_covariance"] == (None,) * 21


@pytest.mark.parametrize(
    ("data", "msg_id"),
    [
        (bytes([0xFD, 1, 0, 0, 9, 1, 2, 0xF0, 0xFF, 0x7F, 0xAB, 0, 0]), 0x7FFFF0),
        (bytes([0xFE, 1, 9, 1, 2, 199, 0xAB, 0, 0]), 199),
    ],
)
def test_message_outside_the_dialect_keeps_its_source(data: bytes, msg_id: int) -> None:
    assert msg_id not in mav.mavlink_map
    [msg] = feed(MavDecoder(), data)
    assert (msg.sysid, msg.compid, msg.seq, msg.msg_id) == (1, 2, 9, msg_id)
    assert msg.name == f"UNKNOWN_{msg_id}"
    assert msg.fields == {"data": data.hex()}


def test_parser_fault_does_not_raise(monkeypatch: pytest.MonkeyPatch) -> None:
    decoder = MavDecoder()

    def fail(self: Any, data: Any) -> Any:
        raise RuntimeError("synthetic")

    with monkeypatch.context() as patch:
        patch.setattr(mav.MAVLink, "decode", fail)
        assert feed(decoder, frame(heartbeat())) == []
    assert [m.name for m in feed(decoder, frame(heartbeat()))] == ["HEARTBEAT"]


def test_radio_status_levels() -> None:
    fields = {"rssi": 206, "remrssi": 128, "noise": 161, "remnoise": 0, "txbuf": 100}
    view = decode_radio_status({**fields, "rxerrors": 4, "fixed": 5}, age_s=1.5)
    assert (view.rssi_dbm, view.remrssi_dbm, view.noise_dbm) == (-50, None, -95)
    assert (view.rxerrors, view.fixed, view.age_s) == (4, 5, 1.5)


@pytest.mark.parametrize(
    ("remnoise", "lost", "jammed"),
    [(0, False, False), (1, True, False), (2, False, True), (3, True, True)],
)
def test_radio_status_flags(remnoise: int, lost: bool, jammed: bool) -> None:
    view = decode_radio_status({"remnoise": remnoise}, age_s=0.0)
    assert (view.link_lost, view.link_jammed) == (lost, jammed)
    assert view.rssi_dbm is None


def test_buffer_stays_small_when_every_feed_ends_mid_frame() -> None:
    decoder = MavDecoder()
    data = frame(heartbeat())
    messages = feed(decoder, data[:5])
    for _ in range(500):
        messages += feed(decoder, data[5:] + data[:5])
        assert len(decoder._parser.buf) == 5
    assert len(messages) == 500
    assert decoder.bad_bytes == 0
