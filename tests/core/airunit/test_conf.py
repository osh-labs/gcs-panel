"""Tests for the reader that keeps key material out of the air unit view (Ref F.2, F-403)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from gcspanel.airunit.conf import SECRET_NAME, read_view
from gcspanel.airunit.types import AirFiles
from gcspanel.clock import FakeClock
from gcspanel.config import AirUnitConfig, load_config

M = "@@gcspanel@@"

WFB = """\
# synthetic WFB file
channel=165
driver_txpower_override=20
  bandwidth = 20
region="00"
link_id=1234567
password='not-a-real-secret'
no equals sign here

"""

TEL = """\
router=mavfwd
channels=8
serial=/dev/ttyS2
drone_key=/etc/drone.key
"""

BACKUP = """\
channel=161
driver_txpower_override=10
"""


def output(
    uptime: str = "1234.56 789.00",
    wfb: str = WFB,
    tel: str = TEL,
    backup: str = BACKUP,
) -> bytes:
    """Build what the ReadFiles command prints, as the shell would (cat, then echo)."""
    text = f"{uptime}\n{M}\n{wfb}\n{M}\n{tel}\n{M}\n{backup}\n{M}\n"
    return text.encode("utf-8")


@pytest.fixture
def cfg(tmp_path: Path) -> AirUnitConfig:
    return load_config(env={"XDG_CONFIG_HOME": str(tmp_path)}, cwd=tmp_path).config.air_unit


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(mono=50.0, utc=1_800_000_123.0)


def view(data: bytes, cfg: AirUnitConfig, clock: FakeClock) -> AirFiles:
    result = read_view(data, cfg, clock=clock)
    assert result is not None
    return result


def test_complete_output(cfg: AirUnitConfig, clock: FakeClock) -> None:
    v = view(output(), cfg, clock)
    assert dict(v.wfb) == {"channel": "165", "driver_txpower_override": "20"}
    assert dict(v.telemetry) == {"router": "mavfwd", "channels": "8"}
    assert v.hidden == 4 + 2
    assert v.channel == 165
    assert v.power_index == 20
    assert v.has_backup is True
    assert v.backup_channel == 161
    assert v.backup_power_index == 10
    assert v.uptime_s == pytest.approx(1234.56)
    assert (v.read_mono, v.read_utc) == (50.0, 1_800_000_123.0)


def test_secret_keys_never_kept_even_when_configured(cfg: AirUnitConfig, clock: FakeClock) -> None:
    listed = dataclasses.replace(
        cfg,
        display_keys_wfb=(*cfg.display_keys_wfb, "link_id", "password", "region"),
        display_keys_telemetry=(*cfg.display_keys_telemetry, "drone_key"),
    )
    v = view(output(), listed, clock)
    for name in ("link_id", "password", "drone_key"):
        assert name not in v.wfb and name not in v.telemetry
        assert name not in repr(v)
    text = repr(v)
    for secret in ("1234567", "not-a-real-secret", "/etc/drone.key", "ttyS2"):
        assert secret not in text
    assert v.wfb["region"] == "00"
    assert v.hidden == 3 + 2


def test_secret_name_pattern() -> None:
    for name in ("link_id", "PASSWORD", "drone_key", "Secret", "wpa_psk", "token", "ssid"):
        assert SECRET_NAME.search(name), name
    for name in ("channel", "driver_txpower_override", "router", "channels"):
        assert SECRET_NAME.search(name) is None, name


def test_syntax_rules(cfg: AirUnitConfig, clock: FakeClock) -> None:
    wfb = "\n".join(
        [
            "#channel=1",
            "   # driver_txpower_override=9",
            '  channel  =  "149"  ',
            "driver_txpower_override='7'",
            "channel",
            "=5",
            "channel=157",
            'odd="unbalanced',
        ]
    )
    v = view(output(wfb=wfb), cfg, clock)
    assert v.channel == 157
    assert v.power_index == 7
    assert dict(v.wfb) == {"channel": "157", "driver_txpower_override": "7"}
    assert v.hidden == 1 + 2  # odd, and serial and drone_key from the telemetry file


def test_quote_removed_once(cfg: AirUnitConfig, clock: FakeClock) -> None:
    tel = 'router="\'x\'"\nchannels=""\n'
    v = view(output(tel=tel), cfg, clock)
    assert dict(v.telemetry) == {"router": "'x'", "channels": ""}


def test_duplicate_key_last_wins(cfg: AirUnitConfig, clock: FakeClock) -> None:
    v = view(output(wfb="channel=161\nchannel=165\n", backup="channel=1\nchannel=3\n"), cfg, clock)
    assert v.channel == 165
    assert v.backup_channel == 3
    assert v.power_index is None
    assert v.hidden == 2


def test_missing_backup(cfg: AirUnitConfig, clock: FakeClock) -> None:
    v = view(output(backup=""), cfg, clock)
    assert v.has_backup is False
    assert v.backup_channel is None and v.backup_power_index is None
    assert v.channel == 165


def test_backup_with_only_comments_is_no_backup(cfg: AirUnitConfig, clock: FakeClock) -> None:
    v = view(output(backup="# nothing\n\n"), cfg, clock)
    assert v.has_backup is False


@pytest.mark.parametrize("value", ["abc", "16.5", "-3", "+3", "", "1 2", "0x10", "1234567"])
def test_writable_value_not_whole_number(value: str, cfg: AirUnitConfig, clock: FakeClock) -> None:
    wfb = f"channel={value}\ndriver_txpower_override={value}\n"
    v = view(output(wfb=wfb, backup=wfb), cfg, clock)
    assert v.channel is None and v.power_index is None
    assert v.backup_channel is None and v.backup_power_index is None


def test_invalid_utf8(cfg: AirUnitConfig, clock: FakeClock) -> None:
    data = output().replace(b"region=", b"reg\xffion=").replace(b"mavfwd", b"mav\xfe\xfd")
    v = view(data, cfg, clock)
    assert v.channel == 165
    assert "router" in v.telemetry
    assert all("\xff" not in k for k in v.wfb)


def test_no_trailing_newline_in_files(cfg: AirUnitConfig, clock: FakeClock) -> None:
    v = view(output(wfb="channel=165", tel="router=mavfwd", backup="channel=161"), cfg, clock)
    assert v.channel == 165 and v.backup_channel == 161
    assert dict(v.telemetry) == {"router": "mavfwd"}


@pytest.mark.parametrize(
    "data",
    [
        b"",
        output().rsplit(M.encode(), 1)[0],
        output().replace(M.encode(), b"@@other@@", 1),
        output() + M.encode() + b"\n",
        output(wfb=f"channel=165\n{M}\n"),
        output() + b"extra\n",
        b"1.0\n" + (M + "\n").encode() * 3,
    ],
)
def test_incomplete_output_gives_none(data: bytes, cfg: AirUnitConfig, clock: FakeClock) -> None:
    assert read_view(data, cfg, clock=clock) is None


@pytest.mark.parametrize("uptime", ["", "abc", "-5 1", "nan 1", "inf 1"])
def test_bad_uptime(uptime: str, cfg: AirUnitConfig, clock: FakeClock) -> None:
    v = view(output(uptime=uptime), cfg, clock)
    assert v.uptime_s is None
    assert v.channel == 165


def test_result_is_frozen(cfg: AirUnitConfig, clock: FakeClock) -> None:
    v = view(output(), cfg, clock)
    with pytest.raises(dataclasses.FrozenInstanceError):
        v.hidden = 0  # type: ignore[misc]
    with pytest.raises(TypeError):
        v.wfb["channel"] = "1"  # type: ignore[index]


@pytest.mark.parametrize(
    "sep", ["\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"]
)
def test_only_newline_splits_lines(sep: str, cfg: AirUnitConfig, clock: FakeClock) -> None:
    wfb = f"# comment{sep}channel=1{sep}link_id=9\nchannel=165\n"
    tel = f"#{sep}router=evil\nrouter=mavfwd\n"
    v = view(output(wfb=wfb, tel=tel), cfg, clock)
    assert v.channel == 165
    assert dict(v.wfb) == {"channel": "165"}
    assert dict(v.telemetry) == {"router": "mavfwd"}
    assert v.hidden == 0


def test_crlf_lines(cfg: AirUnitConfig, clock: FakeClock) -> None:
    data = output(wfb="channel=161\r\ndriver_txpower_override=5\r\n").replace(b"\n", b"\r\n")
    v = view(data, cfg, clock)
    assert v.channel == 161 and v.power_index == 5
    assert dict(v.telemetry) == {"router": "mavfwd", "channels": "8"}
