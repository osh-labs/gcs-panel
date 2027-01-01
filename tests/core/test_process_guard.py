"""The guard in `tests/conftest.py` stops a test that would start a dangerous program."""

from __future__ import annotations

import subprocess
import sys
from typing import Any

import pytest


class Started(Exception):
    """Raised in place of the system call that would start the program."""


@pytest.fixture
def no_start(monkeypatch: pytest.MonkeyPatch) -> None:
    # If the guard has a fault, the test fails here and the program still does not run.
    def start(*args: Any, **kwargs: Any) -> None:
        raise Started

    monkeypatch.setattr(subprocess.Popen, "_execute_child", start)


@pytest.mark.usefixtures("no_start")
@pytest.mark.parametrize(
    ("command", "shell"),
    [
        (["sudo", "-n", "true"], False),
        (["pkexec", "true"], False),
        (["su"], False),
        (["modprobe", "x"], False),
        (["rmmod", "x"], False),
        (["ssh", "127.0.0.2"], False),
        (["/usr/sbin/reboot"], False),
        ("poweroff", False),
        ([b"halt"], False),
        (["shutdown", "now"], False),
        (["systemctl", "start", "x"], False),
        (["systemctl", "stop", "x"], False),
        (["systemctl", "--no-ask-password", "restart", "x"], False),
        (["iw", "dev", "sim0", "set", "txpower", "fixed", "-100"], False),
        ("reboot", True),
        ("true && /usr/bin/sudo -n true", True),
        ("LC_ALL=C systemctl stop x", True),
        ("echo $(reboot)", True),
        (["true | reboot"], True),
        (["/bin/sh", "-c", "true; reboot"], False),
        (["bash", "-ec", "true\nsystemctl stop x"], False),
        ("sh -c 'true; reboot'", True),
    ],
)
def test_forbidden_program_does_not_start(command: Any, shell: bool) -> None:
    with pytest.raises(AssertionError, match="forbidden program"):
        subprocess.run(command, shell=shell)


@pytest.mark.usefixtures("no_start")
def test_executable_argument_is_checked() -> None:
    with pytest.raises(AssertionError, match="forbidden program"):
        subprocess.Popen(["harmless"], executable="/usr/bin/sudo")


@pytest.mark.usefixtures("no_start")
@pytest.mark.parametrize(
    "command",
    [
        ["systemctl", "is-active", "x"],
        ["iw", "dev", "sim0", "info"],
        ["echo", "reboot"],
        ["/bin/sh", "-c", "echo reboot"],
    ],
)
def test_other_program_reaches_the_start(command: list[str]) -> None:
    with pytest.raises(Started):
        subprocess.run(command)


def test_other_programs_run_as_before() -> None:
    shell = subprocess.run(
        ["/bin/sh", "-c", "cat /proc/uptime; echo x"], capture_output=True, text=True, timeout=10
    )
    assert shell.stdout.endswith("x\n")
    python = subprocess.run([sys.executable, "-c", "print(1)"], capture_output=True, timeout=10)
    assert python.stdout == b"1\n"
