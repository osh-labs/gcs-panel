"""The rendered air unit commands, run on a real shell against files in `tmp_path` (risk K13).

Only `cat`, `cp`, and `sed` strings are run. The `Apply` string is compared, never run.
"""

from __future__ import annotations

import dataclasses
import re
import shlex
import subprocess
from pathlib import Path

import pytest

from gcspanel.airunit.conf import read_view
from gcspanel.airunit.ops import render
from gcspanel.airunit.types import Apply, Backup, ReadFiles, RemoteOp, Restore, SetKey
from gcspanel.clock import FakeClock
from gcspanel.config import AirUnitConfig, load_config

WFB = "# synthetic test file\nchannel=165\ndriver_txpower_override=1\nbandwidth=20\nstbc=1\n"
TEL = "# telemetry\nrouter=mavfwd\nchannels=8\n"
ALLOWED_PROGRAMS = {"cat", "cp", "sed"}


@pytest.fixture
def cfg(tmp_path: Path) -> AirUnitConfig:
    loaded = load_config(env={"XDG_CONFIG_HOME": str(tmp_path / "xdg")}, cwd=tmp_path)
    wfb = tmp_path / "wfb.conf"
    tel = tmp_path / "telemetry.conf"
    wfb.write_text(WFB)
    tel.write_text(TEL)
    assert re.fullmatch(r"/[A-Za-z0-9._/-]+", str(tmp_path)), "tmp_path must fit the path rule"
    return dataclasses.replace(
        loaded.config.air_unit,
        wfb_file=str(wfb),
        telemetry_file=str(tel),
        channel_allowlist=(165, 161),
        power_allowlist=(1, 20),
    )


def sh(op: RemoteOp, cfg: AirUnitConfig) -> subprocess.CompletedProcess[bytes]:
    command = render(op, cfg)
    if shlex.split(command)[0] not in ALLOWED_PROGRAMS:
        raise AssertionError(f"refused to run: {command!r}")
    return subprocess.run(["/bin/sh", "-c", command], capture_output=True, timeout=5, check=False)


def wfb(cfg: AirUnitConfig) -> str:
    return Path(cfg.wfb_file).read_text()


def backup(cfg: AirUnitConfig) -> Path:
    return Path(cfg.wfb_file + ".gcspanel.bak")


def test_apply_is_compared_only(cfg: AirUnitConfig) -> None:
    assert render(Apply(), cfg) == "reboot"
    with pytest.raises(AssertionError, match="refused"):
        sh(Apply(), cfg)


def test_read_without_backup(cfg: AirUnitConfig) -> None:
    result = sh(ReadFiles(), cfg)
    assert result.returncode == 0
    view = read_view(result.stdout, cfg, clock=FakeClock())
    assert view is not None
    assert view.channel == 165
    assert view.power_index == 1
    assert dict(view.wfb) == {"channel": "165", "driver_txpower_override": "1"}
    assert dict(view.telemetry) == {"router": "mavfwd", "channels": "8"}
    assert view.hidden == 2
    assert not view.has_backup
    assert view.backup_channel is None
    assert view.uptime_s is not None and view.uptime_s > 0


def test_backup_set_restore_cycle(cfg: AirUnitConfig) -> None:
    tel_before = Path(cfg.telemetry_file).read_text()

    assert sh(Backup(), cfg).returncode == 0
    assert backup(cfg).read_text() == WFB

    assert sh(SetKey("channel", 161), cfg).returncode == 0
    assert wfb(cfg) == WFB.replace("channel=165", "channel=161")
    assert sh(SetKey("driver_txpower_override", 20), cfg).returncode == 0
    changed = WFB.replace("channel=165", "channel=161").replace(
        "driver_txpower_override=1", "driver_txpower_override=20"
    )
    assert wfb(cfg) == changed
    assert "# synthetic test file\n" in wfb(cfg)
    assert "bandwidth=20\nstbc=1\n" in wfb(cfg)
    assert backup(cfg).read_text() == WFB

    view = read_view(sh(ReadFiles(), cfg).stdout, cfg, clock=FakeClock())
    assert view is not None
    assert (view.channel, view.power_index) == (161, 20)
    assert view.has_backup
    assert (view.backup_channel, view.backup_power_index) == (165, 1)

    assert sh(Restore(), cfg).returncode == 0
    assert wfb(cfg) == WFB
    assert Path(cfg.telemetry_file).read_text() == tel_before


def test_set_absent_key_leaves_file_unchanged(tmp_path: Path, cfg: AirUnitConfig) -> None:
    Path(cfg.wfb_file).write_text("# no power line\nchannel=165\n")
    assert sh(SetKey("driver_txpower_override", 20), cfg).returncode == 0
    assert wfb(cfg) == "# no power line\nchannel=165\n"
    names = {p.name for p in tmp_path.iterdir()} - {"xdg"}
    assert names == {"telemetry.conf", "wfb.conf"}


def test_set_does_not_touch_comment_or_prefixed_key(cfg: AirUnitConfig) -> None:
    text = "#channel=1\n channel=2\nchannel_width=3\nchannel=165\n"
    Path(cfg.wfb_file).write_text(text)
    assert sh(SetKey("channel", 161), cfg).returncode == 0
    assert wfb(cfg) == "#channel=1\n channel=2\nchannel_width=3\nchannel=161\n"
