"""Starts the root helper through pkexec or sudo and reads its one-line reply (Ref E.3).

The process is started without a shell, with a fixed command line: the launcher, the helper's
installed path, the command word, and for `set-power` the index. `HelperClient.call` never
raises: every failure gives a `HelperReply` with `ok` false.

A helper that is still running after the timeout is left alone. It runs as root, so this user
cannot signal it, and the helper bounds every one of its own steps.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from gcspanel.control.helper import COMMANDS, EXIT, HELPER_PATH, PROTOCOL
from gcspanel.control.types import Action, Launcher

LAUNCH_METHODS = ("pkexec", "sudo")
LAUNCH_CODE = "LAUNCH"

_DIGITS = re.compile(r"[0-9]{1,2}")
_MAX_DETAIL = 200
# The only status words and counts the helper's state may carry into the action log.
_STATE_KEYS = ("service", "adapters", "power_index")


@dataclass(frozen=True)
class HelperReply:
    ok: bool
    code: str
    detail: str
    exit_status: int | None
    steps: tuple[tuple[str, int | None], ...] = ()
    state: Mapping[str, object] = field(default_factory=dict)


def helper_argv(launch: str, action: Action, index: int | None) -> tuple[str, ...]:
    """The launch command line. ValueError for an unknown method or a wrong index."""
    command = Action(action).value
    if command == Action.SET_POWER.value:
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index <= 99:
            raise ValueError("set-power needs a whole number index")
        args: tuple[str, ...] = (command, str(index))
    else:
        if index is not None:
            raise ValueError("only set-power takes an index")
        args = (command,)
    if launch == "pkexec":
        return ("pkexec", HELPER_PATH, *args)
    if launch == "sudo":
        return ("sudo", "-n", HELPER_PATH, *args)
    raise ValueError("unknown launch method")


def is_launch_command(argv: tuple[str, ...]) -> bool:
    """Whether argv is exactly one of the two launch shapes of a helper command."""
    match tuple(argv):
        case ("pkexec", path, *rest) if path == HELPER_PATH:
            args = tuple(rest)
        case ("sudo", "-n", path, *rest) if path == HELPER_PATH:
            args = tuple(rest)
        case _:
            return False
    match args:
        case ("set-power", index):
            return _DIGITS.fullmatch(index) is not None
        case (command,):
            return command in COMMANDS and command != "set-power"
    return False


def launch_process(argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None:
    """The default launcher. ValueError for an argv that is not a launch command.

    Returns (exit status, standard output), or None when the helper gave no answer in time or
    could not be started. A launcher that is not installed gives status 127.
    """
    if not is_launch_command(argv):
        raise ValueError("not a helper launch command")
    try:
        process = subprocess.Popen(
            list(argv),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            errors="replace",
            shell=False,
        )
    except FileNotFoundError:
        return 127, ""
    except OSError:
        return None
    try:
        stdout, _ = process.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        # Leave the helper running (it is root and bounds its own steps), but release this
        # side's pipe so that repeated timeouts do not leak file descriptors. Closing the
        # pipe neither signals nor waits on the process.
        pipe = process.stdout
        if pipe is not None:
            try:
                pipe.close()
            except OSError:
                pass
        return None
    return process.returncode, stdout or ""


def _failure(detail: str, exit_status: int | None) -> HelperReply:
    return HelperReply(ok=False, code=LAUNCH_CODE, detail=detail, exit_status=exit_status)


def _launch_failure(exit_status: int | None) -> HelperReply:
    if exit_status is None:
        return _failure("no answer in time", None)
    if exit_status == 126:
        return _failure("not authorized", 126)
    if exit_status == 127:
        return _failure("helper or launcher not found", 127)
    return _failure("no valid reply", exit_status)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _steps(value: object) -> tuple[tuple[str, int | None], ...] | None:
    if not isinstance(value, list):
        return None
    steps: list[tuple[str, int | None]] = []
    for item in value:
        if not isinstance(item, list) or len(item) != 2:
            return None
        name, status = item
        if not isinstance(name, str) or not (status is None or _is_int(status)):
            return None
        steps.append((name, status))
    return tuple(steps)


def _state(value: object) -> dict[str, object] | None:
    if value is None:
        return {}
    if not isinstance(value, dict):
        return None
    state: dict[str, object] = {}
    for key in _STATE_KEYS:
        item = value.get(key)
        state[key] = item if item is None or isinstance(item, str) or _is_int(item) else None
    return state


def parse_reply(exit_status: int | None, stdout: str) -> HelperReply:
    """A reply is valid when stdout is one JSON object with "v": 1 and a code from EXIT."""
    lines = stdout.splitlines()
    if exit_status is None or len(lines) != 1:
        return _launch_failure(exit_status)
    try:
        body: Any = json.loads(lines[0])
    except ValueError:
        return _launch_failure(exit_status)
    if not isinstance(body, dict):
        return _launch_failure(exit_status)
    version, code = body.get("v"), body.get("code")
    if not _is_int(version) or version != PROTOCOL or not isinstance(code, str):
        return _launch_failure(exit_status)
    if code not in EXIT or EXIT[code] != exit_status:
        return _launch_failure(exit_status)
    steps, state = _steps(body.get("steps", [])), _state(body.get("state"))
    if steps is None or state is None:
        return _launch_failure(exit_status)
    detail = body.get("detail")
    return HelperReply(
        ok=code == "OK" and body.get("ok") is True,
        code=code,
        detail=detail[:_MAX_DETAIL] if isinstance(detail, str) else "",
        exit_status=exit_status,
        steps=steps,
        state=state,
    )


class HelperClient:
    def __init__(
        self, launch: str, *, launcher: Launcher | None = None, timeout_s: float = 90.0
    ) -> None:
        if launch not in LAUNCH_METHODS:
            raise ValueError("unknown launch method")
        self._launch = launch
        self._launcher: Launcher = launch_process if launcher is None else launcher
        self._timeout_s = timeout_s

    @property
    def launch(self) -> str:
        return self._launch

    def call(self, action: Action, index: int | None = None) -> HelperReply:
        """Run one helper command. Never raises."""
        try:
            argv = helper_argv(self._launch, action, index)
        except ValueError:
            return _failure("request not valid", None)
        try:
            result = self._launcher(argv, self._timeout_s)
        except ValueError:
            return _failure("launch command refused", None)
        except Exception:
            return _failure("helper could not be started", None)
        try:
            if result is None:
                return _launch_failure(None)
            status, stdout = result
            return parse_reply(status, stdout)
        except Exception:
            return _failure("no valid reply", None)
