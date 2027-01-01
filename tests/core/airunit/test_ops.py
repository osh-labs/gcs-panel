"""Contract tests for the fixed air unit commands (Ref F.2). S14 and S17 must also pass them."""

from __future__ import annotations

import dataclasses
import re
import shlex
from pathlib import Path

import pytest

from gcspanel.airunit.ops import (
    BACKUP_SUFFIX,
    KEY_CHANNEL,
    KEY_POWER,
    MARKER,
    WRITABLE_KEYS,
    check_op,
    render,
)
from gcspanel.airunit.types import Apply, Backup, ReadFiles, RemoteOp, Restore, SetKey
from gcspanel.config import AirUnitConfig, load_config


@pytest.fixture
def base(tmp_path: Path) -> AirUnitConfig:
    loaded = load_config(env={"XDG_CONFIG_HOME": str(tmp_path)}, cwd=tmp_path)
    return loaded.config.air_unit


@pytest.fixture
def cfg(base: AirUnitConfig) -> AirUnitConfig:
    return dataclasses.replace(base, channel_allowlist=(165, 161), power_allowlist=(1, 20, 63))


@pytest.fixture
def other(cfg: AirUnitConfig) -> AirUnitConfig:
    return dataclasses.replace(cfg, wfb_file="/data/etc/wfb_v2.conf", telemetry_file="/opt/t.conf")


def test_constants() -> None:
    assert KEY_CHANNEL == "channel"
    assert KEY_POWER == "driver_txpower_override"
    assert WRITABLE_KEYS == frozenset({"channel", "driver_txpower_override"})
    assert BACKUP_SUFFIX == ".gcspanel.bak"
    assert MARKER == "@@gcspanel@@"


def test_default_paths(base: AirUnitConfig) -> None:
    assert base.wfb_file == "/etc/wfb.conf"
    assert base.telemetry_file == "/etc/telemetry.conf"


def test_render_default_paths(cfg: AirUnitConfig) -> None:
    assert render(ReadFiles(), cfg) == (
        "cat /proc/uptime; echo @@gcspanel@@; cat /etc/wfb.conf; echo; echo @@gcspanel@@; "
        "cat /etc/telemetry.conf; echo; echo @@gcspanel@@; "
        "cat /etc/wfb.conf.gcspanel.bak 2>/dev/null; echo; echo @@gcspanel@@"
    )
    assert render(Backup(), cfg) == "cp -p /etc/wfb.conf /etc/wfb.conf.gcspanel.bak"
    assert (
        render(SetKey("channel", 161), cfg) == "sed -i 's/^channel=.*/channel=161/' /etc/wfb.conf"
    )
    assert (
        render(SetKey("driver_txpower_override", 20), cfg)
        == "sed -i 's/^driver_txpower_override=.*/driver_txpower_override=20/' /etc/wfb.conf"
    )
    assert render(Apply(), cfg) == "reboot"
    assert render(Restore(), cfg) == "cp -p /etc/wfb.conf.gcspanel.bak /etc/wfb.conf"


def test_render_other_paths(other: AirUnitConfig) -> None:
    assert render(ReadFiles(), other) == (
        "cat /proc/uptime; echo @@gcspanel@@; cat /data/etc/wfb_v2.conf; echo; echo @@gcspanel@@; "
        "cat /opt/t.conf; echo; echo @@gcspanel@@; "
        "cat /data/etc/wfb_v2.conf.gcspanel.bak 2>/dev/null; echo; echo @@gcspanel@@"
    )
    assert (
        render(Backup(), other) == "cp -p /data/etc/wfb_v2.conf /data/etc/wfb_v2.conf.gcspanel.bak"
    )
    assert (
        render(SetKey("channel", 165), other)
        == "sed -i 's/^channel=.*/channel=165/' /data/etc/wfb_v2.conf"
    )
    assert render(Apply(), other) == "reboot"
    assert (
        render(Restore(), other) == "cp -p /data/etc/wfb_v2.conf.gcspanel.bak /data/etc/wfb_v2.conf"
    )


def _allowed_ops(cfg: AirUnitConfig) -> list[RemoteOp]:
    ops: list[RemoteOp] = [ReadFiles(), Backup(), Apply(), Restore()]
    ops += [SetKey(KEY_CHANNEL, c) for c in cfg.channel_allowlist]
    ops += [SetKey(KEY_POWER, p) for p in cfg.power_allowlist]
    return ops


def _written_paths(command: str) -> set[str]:
    """The paths a command can write: targets of `cp`, `sed -i`, and any redirection."""
    written: set[str] = set()
    for part in command.split(";"):
        words = shlex.split(part)
        if not words:
            continue
        if words[0] == "cp":
            written.add(words[-1])
        elif words[0] == "sed" and "-i" in words:
            written.add(words[-1])
        elif words[0] not in {"cat", "echo", "reboot"}:
            raise AssertionError(f"unexpected program {words[0]!r}")
        for i, word in enumerate(words):
            if word.startswith(">") or word.startswith("2>"):
                target = word.split(">", 1)[1] or words[i + 1]
                written.add(target)
    written.discard("/dev/null")
    return written


@pytest.mark.parametrize("which", ["cfg", "other"])
def test_only_wfb_and_backup_are_written(which: str, request: pytest.FixtureRequest) -> None:
    c: AirUnitConfig = request.getfixturevalue(which)
    allowed = {c.wfb_file, c.wfb_file + BACKUP_SUFFIX}
    for op in _allowed_ops(c):
        assert _written_paths(render(op, c)) <= allowed, op


@pytest.mark.parametrize("which", ["cfg", "other"])
def test_telemetry_path_only_after_cat(which: str, request: pytest.FixtureRequest) -> None:
    c: AirUnitConfig = request.getfixturevalue(which)
    tel = c.telemetry_file
    for op in _allowed_ops(c):
        command = render(op, c)
        for match in re.finditer(re.escape(tel), command):
            assert command[: match.start()].endswith("cat "), op
    assert render(ReadFiles(), c).count(tel) == 1


@pytest.mark.parametrize("which", ["cfg", "other"])
def test_no_shell_metacharacters(which: str, request: pytest.FixtureRequest) -> None:
    c: AirUnitConfig = request.getfixturevalue(which)
    template = render(ReadFiles(), c)
    for op in _allowed_ops(c):
        command = render(op, c)
        assert "`" not in command and "$" not in command, op
        assert command.replace("2>/dev/null", "", 1).count(">") == 0, op
        assert "<" not in command and "|" not in command, op
        if command != template:
            assert ";" not in command and "&" not in command, op
    assert "&" not in template
    assert template.count("2>/dev/null") == 1


def test_no_key_file_is_read(cfg: AirUnitConfig) -> None:
    for op in _allowed_ops(cfg):
        command = render(op, cfg)
        assert ".key" not in command and "drone" not in command and "gs.key" not in command


def test_allowed_ops_pass_check(cfg: AirUnitConfig) -> None:
    for op in _allowed_ops(cfg):
        assert check_op(op, cfg) is None, op


@pytest.mark.parametrize(
    "op",
    [
        SetKey("channels", 165),
        SetKey("router", 1),
        SetKey("chan'nel", 165),
        SetKey("a/b", 1),
        SetKey("channel/", 165),
        SetKey("", 165),
        SetKey("CHANNEL", 165),
        SetKey("channel", 149),
        SetKey("channel", 0),
        SetKey("channel", 178),
        SetKey("channel", -165),
        SetKey("channel", True),
        SetKey("driver_txpower_override", 0),
        SetKey("driver_txpower_override", 64),
        SetKey("driver_txpower_override", -1),
        SetKey("driver_txpower_override", True),
        SetKey("driver_txpower_override", 2),
    ],
)
def test_refused_setkey(op: SetKey, cfg: AirUnitConfig) -> None:
    reason = check_op(op, cfg)
    assert isinstance(reason, str) and reason
    assert "/etc" not in reason
    with pytest.raises(ValueError):
        render(op, cfg)


def test_value_not_int_is_refused(cfg: AirUnitConfig) -> None:
    op = SetKey("channel", "165; reboot")  # type: ignore[arg-type]
    assert check_op(op, cfg) is not None
    with pytest.raises(ValueError):
        render(op, cfg)
    op2 = SetKey("channel", 165.0)  # type: ignore[arg-type]
    assert check_op(op2, cfg) is not None


def test_power_refused_with_empty_allowlist(base: AirUnitConfig) -> None:
    assert base.power_allowlist == ()
    for value in (1, 20, 63):
        op = SetKey(KEY_POWER, value)
        assert check_op(op, base) is not None
        with pytest.raises(ValueError):
            render(op, base)


def test_channel_allowed_by_default(base: AirUnitConfig) -> None:
    assert check_op(SetKey(KEY_CHANNEL, 165), base) is None


def test_unknown_operation_refused(cfg: AirUnitConfig) -> None:
    op: object = object()
    assert check_op(op, cfg) is not None  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        render(op, cfg)  # type: ignore[arg-type]


BAD_PATHS = [
    "/etc/wfb conf",
    "/etc/wfb'.conf",
    '/etc/wfb".conf',
    "/etc/../wfb.conf",
    "/etc/wfb..conf",
    "/etc/wfb.conf;reboot",
    "etc/wfb.conf",
    "",
    "/etc/wfb.conf\n",
    "/etc/$HOME",
    "/etc/`x`",
    "/etc/a&b",
]


@pytest.mark.parametrize("path", BAD_PATHS)
@pytest.mark.parametrize("field", ["wfb_file", "telemetry_file"])
def test_bad_configured_path_refused(path: str, field: str, cfg: AirUnitConfig) -> None:
    if field == "wfb_file":
        bad = dataclasses.replace(cfg, wfb_file=path)
    else:
        bad = dataclasses.replace(cfg, telemetry_file=path)
    for op in _allowed_ops(cfg):
        reason = check_op(op, bad)
        assert reason is not None, op
        assert path not in reason or not path
        with pytest.raises(ValueError):
            render(op, bad)


@pytest.mark.parametrize(
    ("wfb", "tel"),
    [
        ("/etc/wfb.conf", "/etc/wfb.conf"),
        ("/etc/wfb.conf", "/etc/wfb.conf.gcspanel.bak"),
        ("/etc/telemetry.conf.gcspanel.bak", "/etc/telemetry.conf"),
    ],
)
def test_overlapping_paths_refused(wfb: str, tel: str, cfg: AirUnitConfig) -> None:
    bad = dataclasses.replace(cfg, wfb_file=wfb, telemetry_file=tel)
    for op in _allowed_ops(cfg):
        reason = check_op(op, bad)
        assert reason is not None, op
        assert "/etc" not in reason and ".conf" not in reason
        with pytest.raises(ValueError):
            render(op, bad)
