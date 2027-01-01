"""Tests for the SSH transport (Ref F.3). No test starts `ssh`."""

from __future__ import annotations

import dataclasses
import subprocess
from pathlib import Path
from typing import Any

import pytest

from gcspanel.airunit import transport
from gcspanel.airunit.ops import render
from gcspanel.airunit.transport import SshTransport, classify, is_ssh_command, ssh_argv
from gcspanel.airunit.types import (
    Apply,
    Backup,
    Connection,
    ReadFiles,
    RemoteOp,
    Restore,
    SetKey,
)
from gcspanel.config import AirUnitConfig, load_config

HOME = "/var/lib/panel"
SECRET = b"ssh: connect to host 127.0.0.2 port 22: Permission denied (publickey)."


@pytest.fixture
def cfg(tmp_path: Path) -> AirUnitConfig:
    loaded = load_config(env={"XDG_CONFIG_HOME": str(tmp_path)}, cwd=tmp_path)
    return dataclasses.replace(
        loaded.config.air_unit,
        host="127.0.0.2",
        port=2222,
        user="bench",
        identity_file="~/.ssh/air_unit_ed25519",
        known_hosts_file="/srv/panel/known_hosts",
        ssh_options=("HostKeyAlgorithms=+ssh-rsa", "PubkeyAcceptedAlgorithms=+ssh-rsa"),
        connect_timeout_s=4.2,
        command_timeout_s=12.0,
        channel_allowlist=(165, 161),
        power_allowlist=(1, 20),
    )


FULL = (
    "ssh",
    "-F",
    "none",
    "-T",
    "-o",
    "BatchMode=yes",
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "UserKnownHostsFile=/srv/panel/known_hosts",
    "-o",
    "GlobalKnownHostsFile=/dev/null",
    "-o",
    "UpdateHostKeys=no",
    "-o",
    "IdentitiesOnly=yes",
    "-o",
    "IdentityFile=/var/lib/panel/.ssh/air_unit_ed25519",
    "-o",
    "IdentityAgent=none",
    "-o",
    "PasswordAuthentication=no",
    "-o",
    "KbdInteractiveAuthentication=no",
    "-o",
    "ForwardAgent=no",
    "-o",
    "ClearAllForwardings=yes",
    "-o",
    "ControlMaster=no",
    "-o",
    "ControlPath=none",
    "-o",
    "ConnectTimeout=5",
    "-o",
    "LogLevel=ERROR",
    "-o",
    "HostKeyAlgorithms=+ssh-rsa",
    "-o",
    "PubkeyAcceptedAlgorithms=+ssh-rsa",
    "-p",
    "2222",
    "-l",
    "bench",
    "--",
    "127.0.0.2",
    "cp -p /etc/wfb.conf /etc/wfb.conf.gcspanel.bak",
)


def test_ssh_argv_full(cfg: AirUnitConfig) -> None:
    argv = ssh_argv(cfg, render(Backup(), cfg), home=HOME)
    assert argv == FULL
    assert is_ssh_command(argv)


def test_ssh_argv_without_options_and_home_slash(cfg: AirUnitConfig) -> None:
    plain = dataclasses.replace(cfg, ssh_options=(), connect_timeout_s=5.0)
    argv = ssh_argv(plain, "reboot", home=HOME + "/")
    assert argv[:-7] == FULL[:-11]
    assert argv[-7:] == ("-p", "2222", "-l", "bench", "--", "127.0.0.2", "reboot")
    assert is_ssh_command(argv)


def test_every_rendered_command_is_accepted(cfg: AirUnitConfig) -> None:
    ops: list[RemoteOp] = [
        ReadFiles(),
        Backup(),
        SetKey("channel", 161),
        SetKey("driver_txpower_override", 20),
        Apply(),
        Restore(),
    ]
    for op in ops:
        assert is_ssh_command(ssh_argv(cfg, render(op, cfg), home=HOME)), op


def _swap(argv: tuple[str, ...], old: str, new: str) -> tuple[str, ...]:
    assert old in argv
    return tuple(new if word == old else word for word in argv)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("BatchMode=yes", "BatchMode=no"),
        ("StrictHostKeyChecking=yes", "StrictHostKeyChecking=accept-new"),
        ("GlobalKnownHostsFile=/dev/null", "GlobalKnownHostsFile=/etc/ssh/ssh_known_hosts"),
        ("IdentityAgent=none", "IdentityAgent=SSH_AUTH_SOCK"),
        ("PasswordAuthentication=no", "PasswordAuthentication=yes"),
        ("ForwardAgent=no", "ForwardAgent=yes"),
        ("ControlPath=none", "ControlPath=/tmp/x"),
        ("LogLevel=ERROR", "LogLevel=DEBUG3"),
        ("ConnectTimeout=5", "ConnectTimeout=0"),
        ("UserKnownHostsFile=/srv/panel/known_hosts", "UserKnownHostsFile=/dev/null x"),
        ("none", "/var/lib/panel/.ssh/config"),
        ("HostKeyAlgorithms=+ssh-rsa", "ProxyCommand=sh"),
        ("127.0.0.2", "air.example"),
        ("bench", "Bench;x"),
        ("2222", "0"),
        ("ssh", "/usr/bin/ssh"),
    ],
)
def test_is_ssh_command_rejects_changed_option(old: str, new: str) -> None:
    assert not is_ssh_command(_swap(FULL, old, new))


def test_is_ssh_command_rejects_missing_or_moved_parts() -> None:
    index = FULL.index("BatchMode=yes")
    assert not is_ssh_command(FULL[: index - 1] + FULL[index + 1 :])
    assert not is_ssh_command(FULL[:-1])
    assert not is_ssh_command(())
    dash = FULL.index("--")
    after = FULL[: dash + 1] + ("-o", "ProxyCommand=sh") + FULL[dash + 1 :]
    assert not is_ssh_command(after)
    after_ok = FULL[: dash + 1] + ("-o", "Ciphers=aes128-ctr") + FULL[dash + 1 :]
    assert not is_ssh_command(after_ok)
    assert not is_ssh_command(FULL + ("extra",))


@pytest.mark.parametrize(
    "command",
    [
        "cat /etc/shadow",
        "cp -p /etc/wfb.conf /etc/telemetry.conf",
        "cp -p /etc/wfb.conf /etc/wfb.conf.gcspanel.bak; reboot",
        "sed -i 's/^ssid=.*/ssid=1/' /etc/wfb.conf",
        "sed -i 's/^channel=.*/channel=1; rm -rf //' /etc/wfb.conf",
        "cp -p /etc/../wfb.conf /etc/../wfb.conf.gcspanel.bak",
        "reboot -f",
        "",
    ],
)
def test_is_ssh_command_rejects_other_commands(command: str) -> None:
    assert not is_ssh_command(FULL[:-1] + (command,))


def test_is_ssh_command_rejects_other_programs() -> None:
    assert not is_ssh_command(("scp",) + FULL[1:])
    assert not is_ssh_command(("sh", "-c", FULL[-1]))


@pytest.mark.parametrize(
    ("status", "stderr", "expected"),
    [
        (None, b"", Connection.UNREACHABLE),
        (0, b"", Connection.CONNECTED),
        (1, b"sed: can't read /etc/wfb.conf: No such file", Connection.CONNECTED),
        (255, b"Host key verification failed.\r\n", Connection.HOST_KEY),
        (
            255,
            b"@    WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!     @\r\n",
            Connection.HOST_KEY,
        ),
        (255, SECRET, Connection.AUTH_FAILED),
        (
            255,
            b"ssh: connect to host 127.0.0.2 port 22: Connection timed out",
            Connection.UNREACHABLE,
        ),
        (255, b"ssh: connect to host 127.0.0.2 port 22: No route to host", Connection.UNREACHABLE),
        (
            255,
            b"ssh: connect to host 127.0.0.2 port 22: Connection refused",
            Connection.UNREACHABLE,
        ),
        (
            255,
            b"ssh: connect to host 127.0.0.2 port 22: Network is unreachable",
            Connection.UNREACHABLE,
        ),
        (255, b"Unable to negotiate with 127.0.0.2 port 22", Connection.ERROR),
        (255, b"", Connection.ERROR),
    ],
)
def test_classify(status: int | None, stderr: bytes, expected: Connection) -> None:
    assert classify(status, stderr) is expected


class Recorder:
    def __init__(self, outcome: tuple[int, bytes, bytes] | None) -> None:
        self.outcome = outcome
        self.calls: list[tuple[tuple[str, ...], float]] = []

    def __call__(self, argv: tuple[str, ...], timeout: float) -> tuple[int, bytes, bytes] | None:
        self.calls.append((argv, timeout))
        return self.outcome


def test_run_sends_rendered_command(cfg: AirUnitConfig) -> None:
    runner = Recorder((0, b"out", b""))
    result = SshTransport(cfg, runner=runner, home=HOME).run(ReadFiles())
    assert len(runner.calls) == 1
    argv, timeout = runner.calls[0]
    assert argv == ssh_argv(cfg, render(ReadFiles(), cfg), home=HOME)
    assert argv[-1] == render(ReadFiles(), cfg)
    assert timeout == 12.0
    assert result.connection is Connection.CONNECTED
    assert result.exit_status == 0
    assert result.stdout == b"out"


def test_run_keeps_stdout_only_for_read(cfg: AirUnitConfig) -> None:
    runner = Recorder((1, b"noise", b""))
    result = SshTransport(cfg, runner=runner, home=HOME).run(SetKey("channel", 161))
    assert runner.calls[0][0][-1] == "sed -i 's/^channel=.*/channel=161/' /etc/wfb.conf"
    assert result.connection is Connection.CONNECTED
    assert result.exit_status == 1
    assert result.stdout == b""


def test_run_refused_op_does_not_call_runner(cfg: AirUnitConfig) -> None:
    runner = Recorder((0, b"", b""))
    t = SshTransport(cfg, runner=runner, home=HOME)
    for op in (SetKey("channel", 36), SetKey("ssid", 1), SetKey("driver_txpower_override", 63)):
        result = t.run(op)
        assert result.connection is Connection.ERROR
        assert result.exit_status is None
    assert runner.calls == []


def test_run_not_configured(cfg: AirUnitConfig) -> None:
    runner = Recorder((0, b"", b""))
    result = SshTransport(dataclasses.replace(cfg, host=""), runner=runner, home=HOME).run(Backup())
    assert result.connection is Connection.NOT_CONFIGURED
    assert runner.calls == []


def test_run_error_text_never_returned(cfg: AirUnitConfig) -> None:
    result = SshTransport(cfg, runner=Recorder((255, SECRET, SECRET)), home=HOME).run(ReadFiles())
    assert result.connection is Connection.AUTH_FAILED
    assert result.exit_status is None
    assert result.stdout == b""
    assert b"127.0.0.2" not in repr(result).encode()
    assert "Permission" not in repr(result)


def test_run_timeout_is_unreachable(cfg: AirUnitConfig) -> None:
    result = SshTransport(cfg, runner=Recorder(None), home=HOME).run(Apply())
    assert result.connection is Connection.UNREACHABLE
    assert result.exit_status is None


def test_run_never_raises(cfg: AirUnitConfig) -> None:
    def boom(argv: tuple[str, ...], timeout: float) -> tuple[int, bytes, bytes] | None:
        raise RuntimeError("boom 127.0.0.2")

    result = SshTransport(cfg, runner=boom, home=HOME).run(Restore())
    assert result.connection is Connection.ERROR
    assert "boom" not in repr(result)


class FakePopen:
    made: list[FakePopen] = []
    timeout_first = False

    def __init__(self, args: Any, **kwargs: Any) -> None:
        self.args = args
        self.kwargs = kwargs
        self.returncode = 0
        self.killed = False
        self.waits: list[float | None] = []
        FakePopen.made.append(self)

    def communicate(self, timeout: float | None = None) -> tuple[bytes, bytes]:
        self.waits.append(timeout)
        if FakePopen.timeout_first and len(self.waits) == 1:
            raise subprocess.TimeoutExpired(self.args, timeout or 0.0)
        return (b"stdout", b"stderr")

    def kill(self) -> None:
        self.killed = True


@pytest.fixture
def fake_popen(monkeypatch: pytest.MonkeyPatch) -> type[FakePopen]:
    FakePopen.made = []
    FakePopen.timeout_first = False
    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("SSH_ASKPASS", "/usr/bin/askpass")
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    return FakePopen


def test_default_runner(fake_popen: type[FakePopen], cfg: AirUnitConfig) -> None:
    result = SshTransport(cfg, home=HOME).run(ReadFiles())
    assert result.connection is Connection.CONNECTED
    assert result.stdout == b"stdout"
    (made,) = fake_popen.made
    assert tuple(made.args) == ssh_argv(cfg, render(ReadFiles(), cfg), home=HOME)
    assert made.kwargs.get("shell", False) is False
    assert "executable" not in made.kwargs
    assert made.kwargs["stdin"] is subprocess.DEVNULL
    env = made.kwargs["env"]
    assert "DISPLAY" not in env
    assert "SSH_ASKPASS" not in env
    assert env["LC_ALL"] == "C"
    assert made.waits == [12.0]


def test_default_runner_timeout(fake_popen: type[FakePopen]) -> None:
    fake_popen.timeout_first = True
    assert transport.default_runner(FULL, 3.0) is None
    (made,) = fake_popen.made
    assert made.killed


def test_default_runner_missing_program(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*args: Any, **kwargs: Any) -> None:
        raise FileNotFoundError("ssh")

    monkeypatch.setattr(subprocess, "Popen", missing)
    assert transport.default_runner(FULL, 3.0) == (255, b"", b"")
