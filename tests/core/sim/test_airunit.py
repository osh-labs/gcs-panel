from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from gcspanel.airunit.conf import read_view
from gcspanel.airunit.ops import KEY_CHANNEL, KEY_POWER, MARKER
from gcspanel.airunit.types import (
    AirFiles,
    Apply,
    Backup,
    Connection,
    ReadFiles,
    RemoteOp,
    RemoteResult,
    Restore,
    SetKey,
    Transport,
)
from gcspanel.clock import FakeClock
from gcspanel.config import AirUnitConfig, load_config
from gcspanel.sim.airunit import SHUTDOWN_S, SYNTHETIC_LINK_ID_LINE, FakeAirUnit


@pytest.fixture
def cfg(tmp_path: Path) -> AirUnitConfig:
    return load_config(env={"XDG_CONFIG_HOME": str(tmp_path)}, cwd=tmp_path).config.air_unit


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def unit(clock: FakeClock) -> FakeAirUnit:
    return FakeAirUnit(clock=clock)


def read(unit: FakeAirUnit, cfg: AirUnitConfig, clock: FakeClock) -> AirFiles:
    result = unit.run(ReadFiles())
    assert result.connection is Connection.CONNECTED
    assert result.exit_status == 0
    files = read_view(result.stdout, cfg, clock=clock)
    assert files is not None
    return files


def ok(result: RemoteResult) -> None:
    assert result == RemoteResult(Connection.CONNECTED, 0, b"")


def test_satisfies_transport(unit: FakeAirUnit) -> None:
    transport: Transport = unit
    assert transport.run(ReadFiles()).connection is Connection.CONNECTED


def test_read_output_has_four_parts(unit: FakeAirUnit) -> None:
    out = unit.run(ReadFiles()).stdout.decode()
    lines = out.split("\n")
    assert lines.count(MARKER) == 4
    assert out.endswith(f"\n{MARKER}\n")
    assert lines[1] == MARKER  # the uptime line comes first


def test_read_view_parses_fake_output(
    unit: FakeAirUnit, cfg: AirUnitConfig, clock: FakeClock
) -> None:
    files = read(unit, cfg, clock)
    assert files.channel == 132
    assert files.power_index == 58
    assert dict(files.wfb) == {KEY_CHANNEL: "132", KEY_POWER: "58"}
    assert dict(files.telemetry) == {"router": "mavfwd", "channels": "8"}
    assert files.hidden > 0
    assert files.has_backup is False
    assert files.backup_channel is None
    assert files.backup_power_index is None
    assert files.uptime_s == pytest.approx(500.0)


def test_link_id_never_in_view(unit: FakeAirUnit, cfg: AirUnitConfig, clock: FakeClock) -> None:
    assert SYNTHETIC_LINK_ID_LINE in unit.wfb_text
    unit.run(Backup())
    listed = dataclasses.replace(cfg, display_keys_wfb=(*cfg.display_keys_wfb, "link_id"))
    files = read(unit, listed, clock)
    assert "link_id" not in files.wfb
    assert "SYNTHETIC-NOT-A-REAL-ID" not in repr(files)


def test_custom_start_values(clock: FakeClock, cfg: AirUnitConfig) -> None:
    unit = FakeAirUnit(clock=clock, channel=165, power_index=20, uptime_s=10.0)
    files = read(unit, cfg, clock)
    assert (files.channel, files.power_index) == (165, 20)
    assert files.uptime_s == pytest.approx(10.0)
    assert (unit.radio_channel, unit.radio_power_index) == (165, 20)


def test_backup_copies_wfb_file(unit: FakeAirUnit, cfg: AirUnitConfig, clock: FakeClock) -> None:
    assert unit.backup_text is None
    ok(unit.run(Backup()))
    assert unit.backup_text == unit.wfb_text
    files = read(unit, cfg, clock)
    assert files.has_backup is True
    assert (files.backup_channel, files.backup_power_index) == (132, 58)


def test_set_key_changes_only_that_line(
    unit: FakeAirUnit, cfg: AirUnitConfig, clock: FakeClock
) -> None:
    before = unit.wfb_text.split("\n")
    ok(unit.run(SetKey(KEY_CHANNEL, 165)))
    after = unit.wfb_text.split("\n")
    changed = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
    assert changed == [(f"{KEY_CHANNEL}=132", f"{KEY_CHANNEL}=165")]
    assert read(unit, cfg, clock).channel == 165
    assert unit.radio_channel == 132  # not in effect before a restart


def test_set_key_absent_changes_nothing(unit: FakeAirUnit) -> None:
    unit.remove_key(KEY_POWER)
    assert f"{KEY_POWER}=" not in unit.wfb_text
    text = unit.wfb_text
    ok(unit.run(SetKey(KEY_POWER, 30)))
    assert unit.wfb_text == text


def test_set_key_matches_line_start_only(unit: FakeAirUnit) -> None:
    unit.wfb_text = f"# {KEY_CHANNEL}=1\n {KEY_CHANNEL}=2\n{KEY_CHANNEL}=3\n{KEY_CHANNEL}=4\n"
    ok(unit.run(SetKey(KEY_CHANNEL, 9)))
    assert (
        unit.wfb_text == f"# {KEY_CHANNEL}=1\n {KEY_CHANNEL}=2\n{KEY_CHANNEL}=9\n{KEY_CHANNEL}=9\n"
    )


def test_restore_copies_backup(unit: FakeAirUnit, cfg: AirUnitConfig, clock: FakeClock) -> None:
    unit.run(Backup())
    saved = unit.wfb_text
    unit.run(SetKey(KEY_CHANNEL, 165))
    unit.run(SetKey(KEY_POWER, 10))
    ok(unit.run(Restore()))
    assert unit.wfb_text == saved
    assert unit.backup_text == saved
    files = read(unit, cfg, clock)
    assert (files.channel, files.power_index) == (132, 58)


def test_restore_without_backup_fails_like_cp(unit: FakeAirUnit) -> None:
    text = unit.wfb_text
    result = unit.run(Restore())
    assert result.connection is Connection.CONNECTED
    assert result.exit_status not in (0, None)
    assert unit.wfb_text == text


def test_uptime_follows_clock(unit: FakeAirUnit, cfg: AirUnitConfig, clock: FakeClock) -> None:
    clock.advance(12.5)
    assert read(unit, cfg, clock).uptime_s == pytest.approx(512.5)


def test_apply_restarts(unit: FakeAirUnit, cfg: AirUnitConfig, clock: FakeClock) -> None:
    unit.run(SetKey(KEY_CHANNEL, 165))
    unit.run(SetKey(KEY_POWER, 20))
    ok(unit.run(Apply()))
    assert unit.uptime_s == 0.0
    assert (unit.radio_channel, unit.radio_power_index) == (165, 20)
    for _ in range(2):
        clock.advance(3.0)
        assert unit.run(ReadFiles()) == RemoteResult(Connection.UNREACHABLE, None, b"")
    clock.advance(3.0)
    files = read(unit, cfg, clock)
    assert files.uptime_s is not None
    assert files.uptime_s == pytest.approx(9.0 - SHUTDOWN_S)
    assert files.uptime_s < 9.0  # lower than the time since Apply
    assert files.channel == 165


@pytest.mark.parametrize("down", [0, 1, 4])
def test_down_reads(down: int, unit: FakeAirUnit, cfg: AirUnitConfig, clock: FakeClock) -> None:
    unit.down_reads = down
    unit.run(Apply())
    for _ in range(down):
        assert unit.run(ReadFiles()).connection is Connection.UNREACHABLE
    clock.advance(5.0)
    read(unit, cfg, clock)


def test_other_ops_while_down_do_not_count(unit: FakeAirUnit) -> None:
    unit.down_reads = 1
    unit.run(Apply())
    assert unit.run(Backup()).connection is Connection.UNREACHABLE
    assert unit.backup_text is None
    assert unit.run(ReadFiles()).connection is Connection.UNREACHABLE
    assert unit.run(ReadFiles()).connection is Connection.CONNECTED


def test_write_ignored(unit: FakeAirUnit, cfg: AirUnitConfig, clock: FakeClock) -> None:
    unit.write_ignored = True
    text = unit.wfb_text
    ok(unit.run(SetKey(KEY_CHANNEL, 165)))
    assert unit.wfb_text == text
    assert read(unit, cfg, clock).channel == 132


def test_restart_ignored(unit: FakeAirUnit, cfg: AirUnitConfig, clock: FakeClock) -> None:
    unit.restart_ignored = True
    unit.run(SetKey(KEY_CHANNEL, 165))
    clock.advance(1.0)
    ok(unit.run(Apply()))
    assert unit.radio_channel == 132
    clock.advance(3.0)
    files = read(unit, cfg, clock)  # no down reads
    assert files.uptime_s == pytest.approx(504.0)


def test_never_returns(unit: FakeAirUnit, clock: FakeClock) -> None:
    unit.never_returns = True
    unit.run(SetKey(KEY_CHANNEL, 165))
    unit.run(Apply())
    assert unit.radio_channel == 165
    for _ in range(20):
        clock.advance(10.0)
        assert unit.run(ReadFiles()) == RemoteResult(Connection.UNREACHABLE, None, b"")
    assert unit.run(Restore()).connection is Connection.UNREACHABLE


@pytest.mark.parametrize("conn", [c for c in Connection if c is not Connection.CONNECTED])
def test_scripted_connection(conn: Connection, unit: FakeAirUnit) -> None:
    unit.connection = conn
    text = unit.wfb_text
    for op in (ReadFiles(), Backup(), SetKey(KEY_CHANNEL, 165), Apply(), Restore()):
        assert unit.run(op) == RemoteResult(conn, None, b"")
    assert unit.wfb_text == text
    assert unit.backup_text is None
    assert unit.radio_channel == 132
    unit.connection = Connection.CONNECTED
    assert unit.run(ReadFiles()).connection is Connection.CONNECTED


def test_ops_recorded_in_order(unit: FakeAirUnit) -> None:
    unit.connection = Connection.AUTH_FAILED
    unit.run(ReadFiles())
    unit.connection = Connection.CONNECTED
    sequence: list[RemoteOp] = [
        ReadFiles(),
        Backup(),
        SetKey(KEY_POWER, 20),
        Apply(),
        ReadFiles(),
        Restore(),
    ]
    for op in sequence:
        unit.run(op)
    assert unit.ops == [ReadFiles(), *sequence]


def test_values_are_synthetic(unit: FakeAirUnit) -> None:
    text = unit.wfb_text + unit.telemetry_text
    assert "SYNTHETIC" in text
    assert "/" not in text.replace("# synthetic", "")
    assert "." not in text
