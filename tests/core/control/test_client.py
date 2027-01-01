"""Helper client: launch command lines, reply parsing, and failures that never raise."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest

from gcspanel.control.client import (
    HelperClient,
    HelperReply,
    helper_argv,
    is_launch_command,
    launch_process,
)
from gcspanel.control.helper import EXIT, HELPER_PATH
from gcspanel.control.types import Action

PATH = "/usr/local/libexec/gcspanel-helper"


def test_helper_path_literal() -> None:
    assert HELPER_PATH == PATH


@pytest.mark.parametrize(
    ("launch", "action", "index", "expected"),
    [
        ("pkexec", Action.LINK_START, None, ("pkexec", PATH, "link-start")),
        ("pkexec", Action.LINK_STOP, None, ("pkexec", PATH, "link-stop")),
        ("pkexec", Action.LINK_RESTART, None, ("pkexec", PATH, "link-restart")),
        ("pkexec", Action.RELOAD_DRIVER, None, ("pkexec", PATH, "reload-driver")),
        ("pkexec", Action.SET_POWER, 1, ("pkexec", PATH, "set-power", "1")),
        ("sudo", Action.LINK_START, None, ("sudo", "-n", PATH, "link-start")),
        ("sudo", Action.LINK_STOP, None, ("sudo", "-n", PATH, "link-stop")),
        ("sudo", Action.LINK_RESTART, None, ("sudo", "-n", PATH, "link-restart")),
        ("sudo", Action.RELOAD_DRIVER, None, ("sudo", "-n", PATH, "reload-driver")),
        ("sudo", Action.SET_POWER, 23, ("sudo", "-n", PATH, "set-power", "23")),
    ],
)
def test_helper_argv(
    launch: str, action: Action, index: int | None, expected: tuple[str, ...]
) -> None:
    argv = helper_argv(launch, action, index)
    assert argv == expected
    assert is_launch_command(argv)


@pytest.mark.parametrize(
    ("launch", "action", "index"),
    [
        ("su", Action.LINK_START, None),
        ("pkexec", Action.SET_POWER, None),
        ("pkexec", Action.SET_POWER, -1),
        ("pkexec", Action.SET_POWER, 100),
        ("pkexec", Action.LINK_STOP, 1),
    ],
)
def test_helper_argv_refuses(launch: str, action: Action, index: int | None) -> None:
    with pytest.raises(ValueError):
        helper_argv(launch, action, index)


@pytest.mark.parametrize(
    "argv",
    [
        ("pkexec", "/usr/bin/gcspanel-helper", "link-start"),
        ("pkexec", "--user", "root", PATH, "link-start"),
        ("pkexec", PATH, "link-start", "--verbose"),
        ("pkexec", PATH, "link-start", "1"),
        ("sudo", PATH, "link-start"),
        ("sudo", "-n", "-u", "root", PATH, "link-start"),
        ("doas", PATH, "link-start"),
        ("sh", "-c", PATH),
        ("pkexec", PATH, "set-power"),
        ("pkexec", PATH, "set-power", "-1"),
        ("pkexec", PATH, "set-power", "1", "2"),
        ("pkexec", PATH, "unload"),
        ("pkexec", PATH),
        (),
    ],
)
def test_is_launch_command_rejects(argv: tuple[str, ...]) -> None:
    assert not is_launch_command(argv)


def _line(**over: Any) -> str:
    body: dict[str, Any] = {
        "v": 1,
        "command": "link-start",
        "ok": True,
        "code": "OK",
        "detail": "",
        "steps": [["systemctl-start", 0]],
        "state": {"service": "active", "adapters": 1, "power_index": 1},
    }
    body.update(over)
    return json.dumps(body) + "\n"


class Scripted:
    def __init__(self, result: tuple[int, str] | None | Exception) -> None:
        self.result = result
        self.calls: list[tuple[tuple[str, ...], float]] = []

    def __call__(self, argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None:
        self.calls.append((argv, timeout_s))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_valid_reply() -> None:
    launcher = Scripted((0, _line()))
    reply = HelperClient("pkexec", launcher=launcher, timeout_s=5.0).call(Action.LINK_START)
    assert reply == HelperReply(
        ok=True,
        code="OK",
        detail="",
        exit_status=0,
        steps=(("systemctl-start", 0),),
        state={"service": "active", "adapters": 1, "power_index": 1},
    )
    assert launcher.calls == [(("pkexec", PATH, "link-start"), 5.0)]


def test_not_allowed_reply() -> None:
    line = _line(
        command="set-power",
        ok=False,
        code="NOT_ALLOWED",
        detail="power index is not in the allowlist",
        steps=[],
        state=None,
    )
    launcher = Scripted((EXIT["NOT_ALLOWED"], line))
    reply = HelperClient("sudo", launcher=launcher).call(Action.SET_POWER, 5)
    assert reply.ok is False
    assert reply.code == "NOT_ALLOWED"
    assert reply.detail == "power index is not in the allowlist"
    assert reply.exit_status == 4
    assert reply.steps == ()
    assert reply.state == {}
    assert launcher.calls[0][0] == ("sudo", "-n", PATH, "set-power", "5")


def test_timeout_step_status_is_none() -> None:
    line = _line(
        ok=False, code="TIMEOUT", detail="step timed out", steps=[["systemctl-start", None]]
    )
    reply = HelperClient("pkexec", launcher=Scripted((7, line))).call(Action.LINK_START)
    assert (reply.ok, reply.code, reply.steps) == (False, "TIMEOUT", (("systemctl-start", None),))


@pytest.mark.parametrize(
    ("result", "detail", "status"),
    [
        ((126, ""), "not authorized", 126),
        ((127, ""), "helper or launcher not found", 127),
        (None, "no answer in time", None),
        ((0, ""), "no valid reply", 0),
        ((0, _line() + _line()), "no valid reply", 0),
        ((0, _line(v=2)), "no valid reply", 0),
        ((0, _line(v=True)), "no valid reply", 0),
        ((0, "[1, 2]\n"), "no valid reply", 0),
        ((0, "not json\n"), "no valid reply", 0),
        ((0, _line(code="MAYBE")), "no valid reply", 0),
        ((3, _line()), "no valid reply", 3),
        ((0, _line(steps=[["a", "b"]])), "no valid reply", 0),
        ((0, _line(state=[1])), "no valid reply", 0),
        ((126, _line(code="OK")), "not authorized", 126),
    ],
)
def test_invalid_replies_give_launch(
    result: tuple[int, str] | None, detail: str, status: int | None
) -> None:
    reply = HelperClient("pkexec", launcher=Scripted(result)).call(Action.LINK_START)
    assert reply == HelperReply(ok=False, code="LAUNCH", detail=detail, exit_status=status)


@pytest.mark.parametrize("error", [ValueError("bad shape"), OSError("gone"), RuntimeError("x")])
def test_launcher_exception_does_not_raise(error: Exception) -> None:
    reply = HelperClient("pkexec", launcher=Scripted(error)).call(Action.LINK_STOP)
    assert (reply.ok, reply.code, reply.exit_status) == (False, "LAUNCH", None)


def test_bad_request_does_not_raise_or_launch() -> None:
    launcher = Scripted((0, _line()))
    reply = HelperClient("pkexec", launcher=launcher).call(Action.SET_POWER, None)
    assert (reply.ok, reply.code) == (False, "LAUNCH")
    assert launcher.calls == []


def test_state_keeps_only_known_keys() -> None:
    line = _line(state={"service": "active", "adapters": 1, "power_index": 1, "iface": "sim0"})
    reply = HelperClient("pkexec", launcher=Scripted((0, line))).call(Action.LINK_START)
    assert "sim0" not in json.dumps(dict(reply.state))


def test_unknown_launch_method() -> None:
    with pytest.raises(ValueError):
        HelperClient("su")


class RecordingPopen:
    calls: list[tuple[Any, dict[str, Any]]] = []
    returncode = 0

    def __init__(self, args: Any, **kwargs: Any) -> None:
        RecordingPopen.calls.append((args, kwargs))

    def communicate(self, timeout: float | None = None) -> tuple[str, None]:
        return _line(), None


class _Pipe:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class HangingPopen(RecordingPopen):
    killed = False
    waited = False
    last: HangingPopen | None = None

    def __init__(self, args: Any, **kwargs: Any) -> None:
        super().__init__(args, **kwargs)
        self.stdout = _Pipe()
        HangingPopen.last = self

    def wait(self, timeout: float | None = None) -> int:
        HangingPopen.waited = True
        return 0

    def send_signal(self, sig: int) -> None:
        HangingPopen.killed = True

    def communicate(self, timeout: float | None = None) -> tuple[str, None]:
        raise subprocess.TimeoutExpired("x", timeout or 0)

    def kill(self) -> None:
        HangingPopen.killed = True

    terminate = kill


def test_default_launcher_checks_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    RecordingPopen.calls = []
    monkeypatch.setattr(subprocess, "Popen", RecordingPopen)
    with pytest.raises(ValueError):
        launch_process(("sh", "-c", "true"), 1.0)
    with pytest.raises(ValueError):
        launch_process(("pkexec", PATH, "link-start", "--x"), 1.0)
    assert RecordingPopen.calls == []

    assert launch_process(("pkexec", PATH, "link-start"), 1.0) == (0, _line())
    args, kwargs = RecordingPopen.calls[0]
    assert args == ["pkexec", PATH, "link-start"]
    assert kwargs.get("shell") is False
    assert kwargs["stdin"] is subprocess.DEVNULL


def test_default_launcher_through_client(monkeypatch: pytest.MonkeyPatch) -> None:
    RecordingPopen.calls = []
    monkeypatch.setattr(subprocess, "Popen", RecordingPopen)
    reply = HelperClient("sudo").call(Action.SET_POWER, 1)
    assert reply.ok is True
    assert RecordingPopen.calls[0][0] == ["sudo", "-n", PATH, "set-power", "1"]


def test_default_launcher_timeout_leaves_process(monkeypatch: pytest.MonkeyPatch) -> None:
    HangingPopen.killed = False
    monkeypatch.setattr(subprocess, "Popen", HangingPopen)
    reply = HelperClient("pkexec", timeout_s=0.01).call(Action.LINK_START)
    assert (reply.code, reply.detail) == ("LAUNCH", "no answer in time")
    assert HangingPopen.killed is False


def test_default_launcher_timeout_closes_the_pipe(monkeypatch: pytest.MonkeyPatch) -> None:
    HangingPopen.killed = HangingPopen.waited = False
    monkeypatch.setattr(subprocess, "Popen", HangingPopen)
    for _ in range(3):
        HangingPopen.last = None
        assert launch_process(("pkexec", PATH, "link-start"), 0.01) is None
        assert HangingPopen.last is not None and HangingPopen.last.stdout.closed
    assert (HangingPopen.killed, HangingPopen.waited) == (False, False)


def test_default_launcher_missing_program(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*args: Any, **kwargs: Any) -> None:
        raise FileNotFoundError("pkexec")

    monkeypatch.setattr(subprocess, "Popen", missing)
    reply = HelperClient("pkexec").call(Action.LINK_START)
    assert (reply.code, reply.detail, reply.exit_status) == (
        "LAUNCH",
        "helper or launcher not found",
        127,
    )
