"""Read-only access to the system. This is the only module that starts processes.

`SystemReaders.run` accepts four fixed command shapes, all of them queries, and refuses anything
else. Every reader returns `None` when the value cannot be read.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

# `iw` lives in an sbin directory, which some distributions leave out of a normal user's PATH.
_EXTRA_PATH = ("/usr/sbin", "/sbin")

# A leading "-" is excluded so that a unit name can never be read as an option.
_UNIT = re.compile(r"(?!-)[A-Za-z0-9@._-]+")
_INTERFACE = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str


class Readers(Protocol):
    def run(self, argv: tuple[str, ...]) -> CommandResult | None:
        """Run an allowed command. None: not installed, timed out, or failed to start."""
        ...

    def read_text(self, path: str) -> str | None: ...

    def list_dir(self, path: str) -> tuple[str, ...] | None: ...

    def read_link(self, path: str) -> str | None: ...

    def disk_free_mb(self, path: str) -> float | None: ...

    def kernel_release(self) -> str | None: ...


def is_allowed_command(argv: tuple[str, ...]) -> bool:
    match argv:
        case ("systemctl", "is-active" | "is-enabled", unit):
            return _UNIT.fullmatch(unit) is not None
        case ("nmcli", "-t", "-f", "DEVICE,STATE", "device", "status"):
            return True
        case ("iw", "dev", interface, "info"):
            return _INTERFACE.fullmatch(interface) is not None
    return False


class SystemReaders:
    def __init__(self, *, timeout_s: float = 2.0) -> None:
        self._timeout_s = timeout_s

    def run(self, argv: tuple[str, ...]) -> CommandResult | None:
        if not is_allowed_command(argv):
            raise ValueError("command is not on the allowed list")
        path = os.pathsep.join((os.environ.get("PATH", os.defpath), *_EXTRA_PATH))
        try:
            done = subprocess.run(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                encoding="utf-8",
                errors="replace",
                timeout=self._timeout_s,
                check=False,
                # The C locale keeps the state words untranslated.
                env={**os.environ, "PATH": path, "LC_ALL": "C"},
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        return CommandResult(done.returncode, done.stdout)

    def read_text(self, path: str) -> str | None:
        try:
            return Path(path).read_text(encoding="utf-8", errors="replace")
        except (OSError, ValueError):  # ValueError: a null byte in a configured name
            return None

    def list_dir(self, path: str) -> tuple[str, ...] | None:
        try:
            return tuple(sorted(os.listdir(path)))
        except OSError:
            return None

    def read_link(self, path: str) -> str | None:
        try:
            return os.readlink(path)
        except OSError:
            return None

    def disk_free_mb(self, path: str) -> float | None:
        """Free space for this user. A path not created yet is measured at its nearest parent."""
        target = Path(path).absolute()
        for candidate in (target, *target.parents):
            try:
                stat = os.statvfs(candidate)
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                return None
            return stat.f_bavail * stat.f_frsize / 1_000_000
        return None

    def kernel_release(self) -> str | None:
        return os.uname().release or None
