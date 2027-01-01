"""Reads the ground state back from the system as an unprivileged user (rule 4, Ref E.3).

Only the query shapes of `is_allowed_command` are used. Every field is `None` when its source
cannot be read, and no field holds an interface name.
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Callable
from typing import TypeVar

from gcspanel.clock import Clock
from gcspanel.config import Config, PreflightConfig
from gcspanel.control.types import Action, GroundState
from gcspanel.system.readers import Readers, is_allowed_command

NET_DIR = "/sys/class/net"
SERVICE_STATES = frozenset({"active", "inactive", "failed", "activating", "deactivating"})

_INTERFACE = re.compile(r"[a-z0-9]+")
_NAME = re.compile(r"[A-Za-z0-9_]+")
_DIGITS = re.compile(r"[0-9]{1,8}")
_MODE = re.compile(r"^\s*type (\S+)", re.MULTILINE)
_CHANNEL = re.compile(r"^\s*channel ([0-9]+)", re.MULTILINE)
_MODE_WORD = re.compile(r"[A-Za-z0-9_-]{1,32}")

T = TypeVar("T")


def _safe(read: Callable[[], T | None]) -> T | None:
    try:
        return read()
    except Exception:
        return None


def _service(pre: PreflightConfig, readers: Readers) -> str | None:
    argv = ("systemctl", "is-active", pre.worker_service)
    if not is_allowed_command(argv):
        return None
    result = readers.run(argv)
    if result is None:
        return None
    word = result.stdout.strip()
    return word if word in SERVICE_STATES else None


def _adapter_names(pre: PreflightConfig, readers: Readers) -> tuple[str, ...] | None:
    """Ref G item 10: names that match the glob and whose driver link ends in the driver."""
    names = readers.list_dir(NET_DIR)
    if names is None:
        return None
    found: list[str] = []
    for name in sorted(names):
        if _INTERFACE.fullmatch(name) is None or not fnmatch.fnmatchcase(name, pre.interface_glob):
            continue
        target = readers.read_link(f"{NET_DIR}/{name}/device/driver")
        if target is not None and target.rstrip("/").rsplit("/", 1)[-1] == pre.driver:
            found.append(name)
    return tuple(found)


def _power_index(pre: PreflightConfig, readers: Readers) -> int | None:
    if _NAME.fullmatch(pre.module) is None or _NAME.fullmatch(pre.power_param) is None:
        return None
    text = readers.read_text(f"/sys/module/{pre.module}/parameters/{pre.power_param}")
    if text is None:
        return None
    text = text.strip()
    return int(text) if _DIGITS.fullmatch(text) else None


def _radio(interface: str, readers: Readers) -> tuple[str | None, int | None]:
    argv = ("iw", "dev", interface, "info")
    if not is_allowed_command(argv):
        return None, None
    result = readers.run(argv)
    if result is None or result.returncode != 0:
        return None, None
    mode_match = _MODE.search(result.stdout)
    mode = mode_match.group(1) if mode_match else None
    if mode is not None and _MODE_WORD.fullmatch(mode) is None:
        mode = None
    channel_match = _CHANNEL.search(result.stdout)
    channel = int(channel_match.group(1)) if channel_match else None
    return mode, channel


def read_ground_state(cfg: Config, readers: Readers, clock: Clock) -> GroundState:
    """One read of the ground state. Never raises. The times are those at the start of the read."""
    read_mono, read_utc = clock.monotonic(), clock.utc()
    pre = cfg.preflight
    service = _safe(lambda: _service(pre, readers))
    names = _safe(lambda: _adapter_names(pre, readers))
    power_index = _safe(lambda: _power_index(pre, readers))
    mode: str | None = None
    channel: int | None = None
    if names is not None and len(names) == 1:
        radio = _safe(lambda: _radio(names[0], readers))
        if radio is not None:
            mode, channel = radio
    return GroundState(
        service=service,
        adapters=None if names is None else len(names),
        power_index=power_index,
        mode=mode,
        channel=channel,
        read_mono=read_mono,
        read_utc=read_utc,
    )


def expectation_met(action: Action, index: int | None, state: GroundState) -> bool:
    """Whether the state read back shows the result the action asks for."""
    match Action(action):
        case Action.LINK_START | Action.LINK_RESTART:
            return state.service == "active"
        case Action.LINK_STOP:
            return state.service == "inactive"
        case Action.SET_POWER:
            return index is not None and state.power_index == index
        case Action.RELOAD_DRIVER:
            return state.adapters == 1 and state.service == "active"
    return False  # pragma: no cover - every action is matched above
