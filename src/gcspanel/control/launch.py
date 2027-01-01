"""Start QGroundControl and the video viewer (F-308).

The commands come from configuration. An application is offered only when its command is set.
A start is refused while a socket is bound to the video port, so that a second consumer of the
video stream is never started. The port tables are read through `Readers.read_text`
[PROPOSED: the table format is the kernel's, not observed on the target].

This module never stops or watches an application, and it is outside the validation lock,
because starting an application does not affect the link (O9).
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import PurePosixPath

from gcspanel.clock import Clock
from gcspanel.config import LaunchConfig
from gcspanel.control.types import LauncherView
from gcspanel.system.readers import Readers

Spawn = Callable[[tuple[str, ...]], bool]
"""Starts a detached process. False when it could not start."""

UDP_TABLES = ("/proc/net/udp", "/proc/net/udp6")

_LABELS = {"qgc": "QGroundControl", "viewer": "Video viewer"}

NOT_CONFIGURED = "application not configured"
NOT_VALID = "command not valid"
PORT_IN_USE = "video port in use"
PORT_UNKNOWN = "port state unknown"
SETTLING = "an application was just started"
NOT_STARTED = "application could not start"
STARTED = "started"


def is_app_command(argv: tuple[str, ...]) -> bool:
    """Whether `argv` is a usable command: not empty, text only, first item an absolute path."""
    if not argv or not all(isinstance(item, str) and "\x00" not in item for item in argv):
        return False
    return PurePosixPath(argv[0]).is_absolute()


def bound_ports(table: str) -> frozenset[int] | None:
    """The local ports in one `/proc/net/udp` or `/proc/net/udp6` text. None: not parseable."""
    lines = table.splitlines()
    if not lines or not lines[0].split() or lines[0].split()[0] != "sl":
        return None
    ports: set[int] = set()
    for line in lines[1:]:
        fields = line.split()
        if not fields:
            continue
        if len(fields) < 2 or not fields[0].endswith(":"):
            return None
        address, sep, port = fields[1].rpartition(":")
        if not sep or not address:
            return None
        try:
            ports.add(int(port, 16))
        except ValueError:
            return None
    return frozenset(ports)


def _default_spawn(argv: tuple[str, ...]) -> bool:
    try:
        subprocess.Popen(  # noqa: S603 - a fixed argument list from configuration, no shell
            list(argv),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
            shell=False,
        )
    except (OSError, ValueError):
        return False
    return True


class AppLauncher:
    def __init__(
        self,
        cfg: LaunchConfig,
        *,
        clock: Clock,
        readers: Readers,
        spawn: Spawn | None = None,
    ) -> None:
        self._cfg = cfg
        self._clock = clock
        self._readers = readers
        self._spawn: Spawn = spawn if spawn is not None else _default_spawn
        self._commands = {"qgc": tuple(cfg.qgc_command), "viewer": tuple(cfg.viewer_command)}
        self._port_in_use: bool | None = None  # None: not read yet, or could not be read
        self._last_start: float | None = None

    def refresh(self) -> None:
        """Read the bound UDP ports. Both tables must be readable, or the state is unknown."""
        in_use = False
        for path in UDP_TABLES:
            text = self._readers.read_text(path)
            ports = bound_ports(text) if text is not None else None
            if ports is None:
                self._port_in_use = None
                return
            in_use = in_use or self._cfg.video_port in ports
        self._port_in_use = in_use

    def views(self) -> tuple[LauncherView, ...]:
        """One view per application whose command is configured."""
        return tuple(
            LauncherView(name, _LABELS[name], *self._availability(name))
            for name, command in self._commands.items()
            if command
        )

    def start(self, name: str) -> tuple[bool, str]:
        """Start one application. Returns (started, reason)."""
        if not self._commands.get(name):
            return False, NOT_CONFIGURED
        self.refresh()
        available, reason = self._availability(name)
        if not available:
            return False, reason
        if not self._spawn(self._commands[name]):
            return False, NOT_STARTED
        self._last_start = self._clock.monotonic()
        return True, STARTED

    def _availability(self, name: str) -> tuple[bool, str]:
        if not is_app_command(self._commands[name]):
            return False, NOT_VALID
        if self._port_in_use is None:
            return False, PORT_UNKNOWN
        if self._port_in_use:
            return False, PORT_IN_USE
        if (
            self._last_start is not None
            and self._clock.monotonic() - self._last_start < self._cfg.settle_s
        ):
            return False, SETTLING
        return True, ""
