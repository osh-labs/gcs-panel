"""Run the fixed air unit commands through the system `ssh` client (F-401, F-402).

The host key is pinned by the owner's known-hosts file and only key authentication is used. An
unknown or changed host key ends the connection. The panel never reads the identity file or the
known-hosts file itself. `-F none` keeps the user's SSH configuration out, so the algorithm
options that an old server needs come from `air_unit.ssh_options`.

The remote command is always a string from `render`. The error text of `ssh` is used only by
`classify`. It can hold the address, so it is never returned, logged, or shown.
"""

from __future__ import annotations

import ipaddress
import math
import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

from gcspanel.airunit.ops import BACKUP_SUFFIX, MARKER, WRITABLE_KEYS, check_op, render
from gcspanel.airunit.types import Connection, ReadFiles, RemoteOp, RemoteResult
from gcspanel.config import AirUnitConfig

Runner = Callable[[tuple[str, ...], float], tuple[int, bytes, bytes] | None]
"""argv and timeout in, (exit status, stdout, stderr) out. `None` means the command timed out."""

SSH_EXIT_ERROR = 255

# The rules of Ref C, checked again when an argument list is inspected.
_LOCAL_PATH = r"/[^\s]+"
_SSH_OPTION = re.compile(
    r"(?:HostKeyAlgorithms|PubkeyAcceptedAlgorithms|KexAlgorithms|Ciphers|MACs)=[A-Za-z0-9@.,+-]+"
)
_USER = re.compile(r"[a-z_][a-z0-9_-]*")
_PORT = re.compile(r"[1-9][0-9]{0,4}")
_REMOTE_FILE = r"(?!\S*\.\.)/[A-Za-z0-9._/-]+"
_BAK = re.escape(BACKUP_SUFFIX)
_KEYS = "|".join(re.escape(key) for key in sorted(WRITABLE_KEYS))
_MARK = re.escape(MARKER)

# Every command that `render` can produce, as a pattern. Back references tie the paths together.
_COMMANDS = (
    re.compile(
        rf"cat /proc/uptime; echo {_MARK}; "
        rf"cat (?P<w>{_REMOTE_FILE}); echo; echo {_MARK}; "
        rf"cat {_REMOTE_FILE}; echo; echo {_MARK}; "
        rf"cat (?P=w){_BAK} 2>/dev/null; echo; echo {_MARK}"
    ),
    re.compile(rf"cp -p (?P<w>{_REMOTE_FILE}) (?P=w){_BAK}"),
    re.compile(rf"sed -i 's/\^(?P<k>{_KEYS})=\.\*/(?P=k)=[1-9][0-9]*/' {_REMOTE_FILE}"),
    re.compile(r"reboot"),
    re.compile(rf"cp -p (?P<w>{_REMOTE_FILE}){_BAK} (?P=w)"),
)

# Fixed options before the configurable ones. `None` marks a value that is checked by a pattern.
_FIXED: tuple[tuple[str, str | None], ...] = (
    ("BatchMode", "yes"),
    ("StrictHostKeyChecking", "yes"),
    ("UserKnownHostsFile", None),
    ("GlobalKnownHostsFile", "/dev/null"),
    ("UpdateHostKeys", "no"),
    ("IdentitiesOnly", "yes"),
    ("IdentityFile", None),
    ("IdentityAgent", "none"),
    ("PasswordAuthentication", "no"),
    ("KbdInteractiveAuthentication", "no"),
    ("ForwardAgent", "no"),
    ("ClearAllForwardings", "yes"),
    ("ControlMaster", "no"),
    ("ControlPath", "none"),
    ("ConnectTimeout", None),
    ("LogLevel", "ERROR"),
)
_PATTERNS = {
    "UserKnownHostsFile": re.compile(_LOCAL_PATH),
    "IdentityFile": re.compile(_LOCAL_PATH),
    "ConnectTimeout": re.compile(r"[1-9][0-9]*"),
}

_HOST_KEY_TEXTS = (b"Host key verification failed", b"HOST IDENTIFICATION HAS CHANGED")
_AUTH_TEXTS = (b"Permission denied",)
_UNREACHABLE_TEXTS = (
    b"timed out",
    b"No route to host",
    b"Connection refused",
    b"Network is unreachable",
)


def _expand(path: str, home: str) -> str:
    if path.startswith("~/"):
        return home.rstrip("/") + path[1:]
    return path


def ssh_argv(cfg: AirUnitConfig, command: str, *, home: str) -> tuple[str, ...]:
    """Return the `ssh` argument list that runs `command` on the air unit."""
    values = {
        "UserKnownHostsFile": _expand(cfg.known_hosts_file, home),
        "IdentityFile": _expand(cfg.identity_file, home),
        "ConnectTimeout": str(max(1, math.ceil(cfg.connect_timeout_s))),
    }
    argv: list[str] = ["ssh", "-F", "none", "-T"]
    for name, fixed in _FIXED:
        argv += ["-o", f"{name}={fixed if fixed is not None else values[name]}"]
    for item in cfg.ssh_options:
        argv += ["-o", item]
    argv += ["-p", str(cfg.port), "-l", cfg.user, "--", cfg.host, command]
    return tuple(argv)


def _is_host(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


def is_ssh_command(argv: tuple[str, ...]) -> bool:
    """Whether `argv` is exactly an argument list that `ssh_argv` builds for a fixed command."""
    words = list(argv)
    if words[:4] != ["ssh", "-F", "none", "-T"]:
        return False
    index = 4
    for name, fixed in _FIXED:
        if words[index : index + 1] != ["-o"] or index + 1 >= len(words):
            return False
        option_name, sep, value = words[index + 1].partition("=")
        if option_name != name or not sep:
            return False
        if fixed is not None and value != fixed:
            return False
        if fixed is None and _PATTERNS[name].fullmatch(value) is None:
            return False
        index += 2
    while words[index : index + 1] == ["-o"]:
        if index + 1 >= len(words) or _SSH_OPTION.fullmatch(words[index + 1]) is None:
            return False
        index += 2
    tail = words[index:]
    if len(tail) != 7 or tail[0] != "-p" or tail[2] != "-l" or tail[4] != "--":
        return False
    port, user, host, command = tail[1], tail[3], tail[5], tail[6]
    if _PORT.fullmatch(port) is None or not 1 <= int(port) <= 65535:
        return False
    if _USER.fullmatch(user) is None or not _is_host(host):
        return False
    return any(pattern.fullmatch(command) is not None for pattern in _COMMANDS)


def classify(exit_status: int | None, stderr: bytes) -> Connection:
    """Map the outcome of one `ssh` run to a connection state. The text is never kept.

    [PROPOSED: message texts of the OpenSSH client, not observed against the air unit.]
    """
    if exit_status is None:
        return Connection.UNREACHABLE
    if exit_status != SSH_EXIT_ERROR:
        return Connection.CONNECTED
    if any(text in stderr for text in _HOST_KEY_TEXTS):
        return Connection.HOST_KEY
    if any(text in stderr for text in _AUTH_TEXTS):
        return Connection.AUTH_FAILED
    if any(text in stderr for text in _UNREACHABLE_TEXTS):
        return Connection.UNREACHABLE
    return Connection.ERROR


def _environment() -> dict[str, str]:
    env = {
        name: value
        for name, value in os.environ.items()
        if name not in {"DISPLAY", "SSH_ASKPASS", "SSH_ASKPASS_REQUIRE", "SSH_AUTH_SOCK"}
    }
    env["LC_ALL"] = "C"
    return env


def default_runner(argv: tuple[str, ...], timeout: float) -> tuple[int, bytes, bytes] | None:
    """Start `ssh` without a shell and without standard input, and wait at most `timeout`."""
    try:
        process = subprocess.Popen(
            list(argv),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_environment(),
            shell=False,
            start_new_session=True,
        )
    except OSError:
        return (SSH_EXIT_ERROR, b"", b"")
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        return None
    return (process.returncode, stdout, stderr)


def _result(connection: Connection) -> RemoteResult:
    return RemoteResult(connection=connection, exit_status=None, stdout=b"")


class SshTransport:
    """The `Transport` that reaches the real air unit. `run` never raises."""

    def __init__(
        self, cfg: AirUnitConfig, *, runner: Runner | None = None, home: str | None = None
    ) -> None:
        self._cfg = cfg
        self._runner: Runner = runner if runner is not None else default_runner
        self._home = home if home is not None else str(Path.home())

    def run(self, op: RemoteOp) -> RemoteResult:
        cfg = self._cfg
        try:
            if not (cfg.host and cfg.identity_file and cfg.known_hosts_file):
                return _result(Connection.NOT_CONFIGURED)
            if check_op(op, cfg) is not None:
                return _result(Connection.ERROR)
            argv = ssh_argv(cfg, render(op, cfg), home=self._home)
            if not is_ssh_command(argv):
                return _result(Connection.ERROR)
            outcome = self._runner(argv, cfg.command_timeout_s)
        except Exception:  # noqa: BLE001 - run never raises; the reason is not kept
            return _result(Connection.ERROR)
        if outcome is None:
            return _result(Connection.UNREACHABLE)
        status, stdout, stderr = outcome
        connection = classify(status, stderr)
        del stderr
        if connection is not Connection.CONNECTED:
            return _result(connection)
        kept = stdout if isinstance(op, ReadFiles) else b""
        return RemoteResult(connection=Connection.CONNECTED, exit_status=status, stdout=kept)
