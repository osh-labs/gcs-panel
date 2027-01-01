"""Fixtures for both test trees. Nothing here may import Qt."""

from __future__ import annotations

import inspect
import os
import re
import subprocess
from collections.abc import Iterator, Sequence
from pathlib import PurePath
from typing import Any

import pytest

from gcspanel.clock import FakeClock

# Programs that no test may start, and programs that no test may start with one of these arguments.
FORBIDDEN = {
    "pkexec",
    "sudo",
    "su",
    "modprobe",
    "rmmod",
    "ssh",
    "reboot",
    "poweroff",
    "halt",
    "shutdown",
}
FORBIDDEN_WITH = {"systemctl": {"start", "stop", "restart"}, "iw": {"set"}}
SHELLS = {"sh", "bash", "dash", "ash", "ksh", "zsh"}

_popen_signature = inspect.signature(subprocess.Popen)


def _refused(words: Sequence[str]) -> bool:
    """Whether this command line would start a forbidden program."""
    if not words:
        return False
    name, arguments = PurePath(words[0]).name, words[1:]
    if name in FORBIDDEN or FORBIDDEN_WITH.get(name, set()) & set(arguments):
        return True
    if name in SHELLS:
        for index, argument in enumerate(arguments):
            if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", argument):  # also "-ec" and "-lc"
                rest = [word for word in arguments[index + 1 :] if not word.startswith("-")]
                return bool(rest) and _script_refused(rest[0])
    return False


def _script_refused(script: str) -> bool:
    # Quotes are ignored, so a separator inside a quoted text also splits. That errs on the safe
    # side. "(" and "`" start a command as well.
    for command in re.split(r"[;&|\n(`]", script):
        words = [word.strip("'\"(){}") for word in command.split()]
        while words and (not words[0] or re.match(r"\w+=", words[0])):  # "{ cmd", "NAME=x cmd"
            del words[0]
        if _refused(words):
            return True
    return False


class _GuardedPopen(subprocess.Popen[Any]):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        given = _popen_signature.bind(*args, **kwargs).arguments
        command = given["args"]
        if isinstance(command, str | bytes | os.PathLike):
            command = [command]
        words = [os.fsdecode(word) for word in command]
        if given.get("shell"):
            refused = bool(words) and _script_refused(words[0])
        else:
            refused = _refused(words)
            if given.get("executable") is not None:  # the program that really starts
                refused = refused or _refused([os.fsdecode(given["executable"]), *words[1:]])
        if refused:
            raise AssertionError(f"a test tried to start a forbidden program: {words}")
        super().__init__(*args, **kwargs)


@pytest.fixture(autouse=True)
def _process_guard() -> Iterator[None]:
    """Keep every test from changing the system. It may run as root in a build container."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(subprocess, "Popen", _GuardedPopen)
        yield


@pytest.fixture
def fake_clock() -> FakeClock:
    return FakeClock()
