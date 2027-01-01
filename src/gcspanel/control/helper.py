"""The root helper: the only program of the panel that runs as root.

It takes one command from a fixed list, checks everything again on its own (the caller is not
trusted), runs a fixed sequence of system commands, and prints one line of JSON.

Checks, in this order; the first failure ends the run before any system command:

1. Arguments: `<command>` alone, or `set-power <index>`. Anything else is `USAGE`.
2. The effective user is root.
3. The helper file, the configuration directory, and the configuration file are owned by root and
   not writable by group or others.
4. The configuration parses, holds exactly the required keys, and every value passes its rule.
5. For `set-power`: the index is 1 to 63 and in the configured allowlist.
6. The adapter count fits the rule of the command.

This file imports nothing from `gcspanel` and only standard-library modules, because it is copied
alone to the ground station and runs under the system Python (3.12 or later) with `-I`.
The reply never holds an interface name or a path.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import stat
import subprocess
import sys
import time
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, TextIO

HELPER_PATH = "/usr/local/libexec/gcspanel-helper"
CONFIG_DIR = "/etc/gcspanel"
CONFIG_PATH = "/etc/gcspanel/helper.toml"
PROTOCOL = 1
COMMANDS: tuple[str, ...] = (
    "link-start",
    "link-stop",
    "link-restart",
    "set-power",
    "reload-driver",
)
EXIT: Mapping[str, int] = {
    "OK": 0,
    "USAGE": 2,
    "CONFIG": 3,
    "NOT_ALLOWED": 4,
    "ADAPTER": 5,
    "COMMAND_FAILED": 6,
    "TIMEOUT": 7,
}
COMMAND_TIMEOUT_S = 10.0

NET_DIR = "/sys/class/net"
POLL_INTERVAL_S = 0.5
POWER_MIN = 1
POWER_MAX = 63

_FIXED_PATH = ("/usr/sbin", "/usr/bin", "/sbin", "/bin")
_ENV = {"PATH": ":".join(_FIXED_PATH), "LC_ALL": "C"}
_READ_LIMIT = 65536

# A leading "-" is excluded so that a unit name can never be read as an option.
_UNIT = re.compile(r"(?!-)[A-Za-z0-9@._-]+")
_NAME = re.compile(r"[A-Za-z0-9_]+")
_GLOB = re.compile(r"[a-z0-9*?]+")
_INTERFACE = re.compile(r"[a-z0-9]+")
_MBM = re.compile(r"-[1-9][0-9]*00")
# A whole number as typed: optional minus, no leading zero, no sign "+", a bounded length.
_INDEX = re.compile(r"-?(0|[1-9][0-9]{0,7})")
_DIGITS = re.compile(r"[0-9]+")

_SERVICE_STATES = frozenset({"active", "inactive", "failed", "activating", "deactivating"})

_STRING_RULES: Mapping[str, re.Pattern[str]] = {
    "worker_service": _UNIT,
    "module": _NAME,
    "driver": _NAME,
    "power_param": _NAME,
    "interface_glob": _GLOB,
}
_KEYS = frozenset({*_STRING_RULES, "power_allowlist", "reload_wait_s"})

_SYSTEMCTL_VERBS = frozenset({"start", "stop", "restart", "is-active"})


class Backend(Protocol):
    def euid(self) -> int: ...

    def run(self, argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None:
        """(exit status, stdout). None: timed out or not started."""
        ...

    def read_text(self, path: str) -> str | None: ...

    def list_dir(self, path: str) -> tuple[str, ...] | None: ...

    def read_link(self, path: str) -> str | None: ...

    def owner_and_mode(self, path: str) -> tuple[int, int] | None:
        """(uid, permission bits) of the path itself, not of a link target."""
        ...

    def sleep(self, seconds: float) -> None: ...


def is_helper_command(argv: tuple[str, ...]) -> bool:
    """True only for the system command shapes that the helper may run."""
    match argv:
        case ("systemctl", verb, unit):
            return verb in _SYSTEMCTL_VERBS and _UNIT.fullmatch(unit) is not None
        case ("modprobe", "-r", module):
            return _NAME.fullmatch(module) is not None
        case ("modprobe", module):
            return _NAME.fullmatch(module) is not None
        case ("iw", "dev", interface, "set", "txpower", "fixed", mbm):
            return _INTERFACE.fullmatch(interface) is not None and _MBM.fullmatch(mbm) is not None
    return False


class RealBackend:
    """The only code that touches the system. No shell; PATH and locale are fixed."""

    def euid(self) -> int:
        return os.geteuid()

    def run(self, argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None:
        if not is_helper_command(argv):
            raise ValueError("command shape not allowed")
        program = _find_program(argv[0])
        if program is None:
            return None
        try:
            done = subprocess.run(
                (program, *argv[1:]),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=dict(_ENV),
                timeout=timeout_s,
                check=False,
                close_fds=True,
                shell=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return done.returncode, done.stdout[:_READ_LIMIT].decode("utf-8", errors="replace")

    def read_text(self, path: str) -> str | None:
        try:
            with open(path, encoding="utf-8") as handle:
                return handle.read(_READ_LIMIT)
        except (OSError, UnicodeDecodeError):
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

    def owner_and_mode(self, path: str) -> tuple[int, int] | None:
        try:
            st = os.lstat(path)
        except OSError:
            return None
        return st.st_uid, stat.S_IMODE(st.st_mode)

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


def _find_program(name: str) -> str | None:
    for directory in _FIXED_PATH:
        candidate = directory + "/" + name
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


@dataclass(frozen=True)
class _Settings:
    worker_service: str
    module: str
    driver: str
    power_param: str
    interface_glob: str
    power_allowlist: tuple[int, ...]
    reload_wait_s: int


class _Stop(Exception):
    """Ends the run with a code and a fixed detail text."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


@dataclass
class _Run:
    backend: Backend
    settings: _Settings
    steps: list[list[Any]] = field(default_factory=list)

    def step(self, name: str, argv: tuple[str, ...]) -> int | None:
        result = self.backend.run(argv, COMMAND_TIMEOUT_S)
        status = None if result is None else result[0]
        self.steps.append([name, status])
        return status

    def must(self, name: str, argv: tuple[str, ...]) -> None:
        status = self.step(name, argv)
        if status is None:
            raise _Stop("TIMEOUT", f"step {name} timed out")
        if status != 0:
            raise _Stop("COMMAND_FAILED", f"step {name} failed")

    def unit(self, verb: str) -> tuple[str, ...]:
        return ("systemctl", verb, self.settings.worker_service)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_args(argv: Sequence[str]) -> tuple[str, int | None] | None:
    args = tuple(argv)
    if len(args) == 1 and args[0] in COMMANDS and args[0] != "set-power":
        return args[0], None
    if len(args) == 2 and args[0] == "set-power" and _INDEX.fullmatch(args[1]) is not None:
        return "set-power", int(args[1])
    return None


def _check_trust(backend: Backend) -> None:
    if backend.euid() != 0:
        raise _Stop("CONFIG", "must run as root")
    for path, what in (
        (HELPER_PATH, "helper file"),
        (CONFIG_DIR, "configuration directory"),
        (CONFIG_PATH, "configuration file"),
    ):
        owner = backend.owner_and_mode(path)
        if owner is None:
            raise _Stop("CONFIG", f"{what} is missing")
        uid, mode = owner
        if uid != 0:
            raise _Stop("CONFIG", f"{what} is not owned by root")
        if mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise _Stop("CONFIG", f"{what} is writable by group or others")


def _load_settings(backend: Backend) -> _Settings:
    text = backend.read_text(CONFIG_PATH)
    if text is None:
        raise _Stop("CONFIG", "configuration file is unreadable")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise _Stop("CONFIG", "configuration file does not parse") from None
    missing = sorted(_KEYS - data.keys())
    if missing:
        raise _Stop("CONFIG", f"configuration key missing: {missing[0]}")
    if data.keys() - _KEYS:
        raise _Stop("CONFIG", "configuration has an unknown key")
    for key, rule in _STRING_RULES.items():
        value = data[key]
        if not isinstance(value, str) or rule.fullmatch(value) is None:
            raise _Stop("CONFIG", f"configuration value is not allowed: {key}")
    allow = data["power_allowlist"]
    if (
        not isinstance(allow, list)
        or not allow
        or not all(_is_int(i) and POWER_MIN <= i <= POWER_MAX for i in allow)
    ):
        raise _Stop("CONFIG", "configuration value is not allowed: power_allowlist")
    wait = data["reload_wait_s"]
    if not _is_int(wait) or not 1 <= wait <= 30:
        raise _Stop("CONFIG", "configuration value is not allowed: reload_wait_s")
    return _Settings(
        worker_service=data["worker_service"],
        module=data["module"],
        driver=data["driver"],
        power_param=data["power_param"],
        interface_glob=data["interface_glob"],
        power_allowlist=tuple(allow),
        reload_wait_s=wait,
    )


def _adapters(backend: Backend, settings: _Settings) -> tuple[str, ...] | None:
    """Names under /sys/class/net that match the glob and use the driver. None: unreadable."""
    names = backend.list_dir(NET_DIR)
    if names is None:
        return None
    found: list[str] = []
    for name in sorted(names):
        if _INTERFACE.fullmatch(name) is None:
            continue
        if not fnmatch.fnmatchcase(name, settings.interface_glob):
            continue
        target = backend.read_link(NET_DIR + "/" + name + "/device/driver")
        if target is not None and target.rstrip("/").rsplit("/", 1)[-1] == settings.driver:
            found.append(name)
    return tuple(found)


def _param_path(settings: _Settings) -> str:
    return "/sys/module/" + settings.module + "/parameters/" + settings.power_param


def _read_power(backend: Backend, settings: _Settings) -> int | None:
    text = backend.read_text(_param_path(settings))
    if text is None:
        return None
    text = text.strip()
    return int(text) if _DIGITS.fullmatch(text) is not None and len(text) <= 8 else None


def _read_state(run: _Run) -> dict[str, Any]:
    result = run.backend.run(run.unit("is-active"), COMMAND_TIMEOUT_S)
    service = None
    if result is not None:
        word = result[1].strip()
        service = word if word in _SERVICE_STATES else None
    adapters = _adapters(run.backend, run.settings)
    return {
        "service": service,
        "adapters": None if adapters is None else len(adapters),
        "power_index": _read_power(run.backend, run.settings),
    }


def _one_adapter(backend: Backend, settings: _Settings) -> str:
    adapters = _adapters(backend, settings)
    if adapters is None:
        raise _Stop("ADAPTER", "adapters could not be listed")
    if len(adapters) != 1:
        raise _Stop("ADAPTER", f"expected exactly one adapter, found {len(adapters)}")
    return adapters[0]


def _set_power(run: _Run, interface: str, index: int) -> None:
    run.must(
        "iw-set-txpower", ("iw", "dev", interface, "set", "txpower", "fixed", f"-{index * 100}")
    )
    if _read_power(run.backend, run.settings) != index:
        raise _Stop("COMMAND_FAILED", "read-back differs")


def _reload_driver(run: _Run) -> None:
    module = run.settings.module
    run.must("systemctl-stop", run.unit("stop"))
    status = run.step("modprobe-remove", ("modprobe", "-r", module))
    if status != 0:
        # The module is still loaded: start the service again to restore the link.
        run.step("systemctl-start", run.unit("start"))
        if status is None:
            raise _Stop("TIMEOUT", "step modprobe-remove timed out")
        raise _Stop("COMMAND_FAILED", "step modprobe-remove failed")
    run.must("modprobe-load", ("modprobe", module))
    polls = int(run.settings.reload_wait_s / POLL_INTERVAL_S)
    for poll in range(polls + 1):
        adapters = _adapters(run.backend, run.settings)
        if adapters is not None and len(adapters) == 1:
            break
        if poll < polls:
            run.backend.sleep(POLL_INTERVAL_S)
    else:
        raise _Stop("ADAPTER", "adapter did not return after the reload")
    run.must("systemctl-start", run.unit("start"))


def _execute(run: _Run, command: str, index: int | None) -> None:
    if command == "link-start":
        run.must("systemctl-start", run.unit("start"))
    elif command == "link-restart":
        run.must("systemctl-restart", run.unit("restart"))
    elif command == "link-stop":
        run.must("systemctl-stop", run.unit("stop"))
    elif command == "set-power" and index is not None:
        _set_power(run, _one_adapter(run.backend, run.settings), index)
    elif command == "reload-driver":
        _reload_driver(run)
    else:  # pragma: no cover - the argument check admits nothing else
        raise _Stop("USAGE", "unknown command")


def _precheck_adapters(backend: Backend, settings: _Settings, command: str) -> None:
    if command in ("link-start", "link-restart", "set-power"):
        _one_adapter(backend, settings)
    elif command == "reload-driver":
        adapters = _adapters(backend, settings)
        if adapters is None:
            raise _Stop("ADAPTER", "adapters could not be listed")
        if len(adapters) > 1:
            raise _Stop("ADAPTER", f"expected at most one adapter, found {len(adapters)}")


def _reply(
    stdout: TextIO,
    command: str | None,
    code: str,
    detail: str,
    steps: list[list[Any]],
    state: dict[str, Any] | None,
) -> int:
    body = {
        "v": PROTOCOL,
        "command": command,
        "ok": code == "OK",
        "code": code,
        "detail": detail,
        "steps": steps,
        "state": state,
    }
    stdout.write(json.dumps(body) + "\n")
    stdout.flush()
    return EXIT[code]


def main(argv: Sequence[str], *, backend: Backend, stdout: TextIO) -> int:
    """Run one command. Prints one JSON line and returns the exit status from EXIT.

    `state` is null when the run ended before the first system command, so that a refused
    command starts no program at all.
    """
    parsed = _parse_args(argv)
    if parsed is None:
        named = argv[0] if len(argv) >= 1 and argv[0] in COMMANDS else None
        return _reply(stdout, named, "USAGE", "usage: <command> | set-power <index>", [], None)
    command, index = parsed
    run: _Run | None = None
    try:
        _check_trust(backend)
        settings = _load_settings(backend)
        if command == "set-power":
            if index is None or not POWER_MIN <= index <= POWER_MAX:
                raise _Stop("NOT_ALLOWED", "power index is outside 1 to 63")
            if index not in settings.power_allowlist:
                raise _Stop("NOT_ALLOWED", "power index is not in the allowlist")
        _precheck_adapters(backend, settings, command)
        run = _Run(backend, settings)
        _execute(run, command, index)
        code, detail = "OK", ""
    except _Stop as stop:
        code, detail = stop.code, stop.detail
    except Exception:  # a defect must still give one JSON line and a failure status
        code, detail = "COMMAND_FAILED", "internal error"
    steps: list[list[Any]] = [] if run is None else run.steps
    state = None
    if run is not None:
        try:
            state = _read_state(run)
        except Exception:
            state = None
    return _reply(stdout, command, code, detail, steps, state)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], backend=RealBackend(), stdout=sys.stdout))
