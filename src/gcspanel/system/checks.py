"""The preflight checks. Each one reads the system and never changes it.

A check that cannot read its value reports UNKNOWN, never PASS. Result text never contains a
network interface name or a home directory, because either may identify a machine or its owner.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from fnmatch import fnmatchcase

from gcspanel.clock import Clock
from gcspanel.config import Config
from gcspanel.system.readers import CommandResult, Readers, is_allowed_command

_NET = "/sys/class/net"
_POWER = "/sys/class/power_supply"
_NO_VALUE = "not available"


class Status(str, Enum):  # noqa: UP042  (the plan fixes the base classes)
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class CheckResult:
    check_id: str
    label: str
    status: Status
    value: str
    detail: str
    ran_mono: float
    ran_utc: float


@dataclass(frozen=True)
class LinkFacts:
    """What the statistics client knows. `None` means nothing was received yet."""

    last_record_age_s: float | None
    wfb_version: str | None


@dataclass(frozen=True)
class _Inputs:
    cfg: Config
    readers: Readers
    link: LinkFacts
    data_path: str


@dataclass(frozen=True)
class _Outcome:
    status: Status
    value: str
    detail: str = ""


def run_checks(
    cfg: Config, readers: Readers, clock: Clock, *, link: LinkFacts, data_path: str
) -> tuple[CheckResult, ...]:
    """Run every check once, in `CHECK_IDS` order."""
    inputs = _Inputs(cfg, readers, link, data_path)
    results = []
    for check_id, label, check in _CHECKS:
        # Stamped before reading, so a slow command makes a result look older, never newer.
        mono, utc = clock.monotonic(), clock.utc()
        outcome = check(inputs)
        results.append(
            CheckResult(check_id, label, outcome.status, outcome.value, outcome.detail, mono, utc)
        )
    return tuple(results)


def _unknown(detail: str, value: str = _NO_VALUE) -> _Outcome:
    return _Outcome(Status.UNKNOWN, value, detail)


def _run(readers: Readers, *argv: str) -> CommandResult | None:
    # A configured name that does not fit the allowed shape is a failed read, not a crash.
    return readers.run(argv) if is_allowed_command(argv) else None


def _interfaces(inputs: _Inputs) -> tuple[str, ...] | None:
    names = inputs.readers.list_dir(_NET)
    if names is None:
        return None
    pattern = inputs.cfg.preflight.interface_glob
    return tuple(name for name in names if fnmatchcase(name, pattern))


def _single_interface(inputs: _Inputs) -> str | None:
    names = _interfaces(inputs)
    return names[0] if names is not None and len(names) == 1 else None


def _kernel(inputs: _Inputs) -> _Outcome:
    release = inputs.readers.kernel_release()
    expected = inputs.cfg.preflight.expected_kernel
    if release is None:
        return _unknown("kernel release could not be read")
    if not expected:
        return _unknown("not configured: no expected kernel is set", release)
    if release != expected:
        return _Outcome(Status.FAIL, release, f"expected {expected}")
    return _Outcome(Status.PASS, release)


def _worker_service(inputs: _Inputs) -> _Outcome:
    unit = inputs.cfg.preflight.worker_service
    result = _run(inputs.readers, "systemctl", "is-active", unit)
    if result is None:
        return _unknown(f"systemctl could not report on {unit}")
    state = result.stdout.strip() or "no state reported"
    return _Outcome(Status.PASS if state == "active" else Status.FAIL, state, unit)


def _services_enabled(inputs: _Inputs) -> _Outcome:
    units = (inputs.cfg.preflight.parent_service, inputs.cfg.preflight.worker_service)
    states = []
    for unit in units:
        result = _run(inputs.readers, "systemctl", "is-enabled", unit)
        if result is None:
            return _unknown(f"systemctl could not report on {unit}")
        states.append(result.stdout.strip() or "no state reported")
    value = ", ".join(f"{unit}: {state}" for unit, state in zip(units, states, strict=True))
    if all(state == "enabled" for state in states):
        return _Outcome(Status.PASS, value)
    return _Outcome(Status.FAIL, value, "both services must be enabled")


def _adapter(inputs: _Inputs) -> _Outcome:
    names = _interfaces(inputs)
    if names is None:
        return _unknown("network interfaces could not be listed")
    if len(names) != 1:
        return _Outcome(Status.FAIL, f"{len(names)} adapters", "expected exactly one adapter")
    link = inputs.readers.read_link(f"{_NET}/{names[0]}/device/driver")
    if link is None:
        return _unknown("the adapter's driver could not be read", "1 adapter")
    driver = os.path.basename(link)
    expected = inputs.cfg.preflight.driver
    value = f"1 adapter, driver {driver}"
    if driver != expected:
        return _Outcome(Status.FAIL, value, f"expected driver {expected}")
    return _Outcome(Status.PASS, value)


def _network_manager(inputs: _Inputs) -> _Outcome:
    interface = _single_interface(inputs)
    if interface is None:
        return _unknown("needs exactly one adapter")
    result = _run(inputs.readers, "nmcli", "-t", "-f", "DEVICE,STATE", "device", "status")
    if result is None or result.returncode != 0:
        return _unknown("nmcli could not report device states")
    for line in result.stdout.splitlines():
        device, _, state = line.partition(":")
        if device == interface:
            if state == "unmanaged":
                return _Outcome(Status.PASS, state)
            return _Outcome(Status.FAIL, state, "NetworkManager must not manage the adapter")
    return _Outcome(Status.FAIL, "not listed", "NetworkManager does not list the adapter")


def _mode_channel(inputs: _Inputs) -> _Outcome:
    interface = _single_interface(inputs)
    if interface is None:
        return _unknown("needs exactly one adapter")
    result = _run(inputs.readers, "iw", "dev", interface, "info")
    if result is None or result.returncode != 0:
        return _unknown("iw could not report on the adapter")
    mode = re.search(r"^\s*type (\S+)", result.stdout, re.MULTILINE)
    channel = re.search(r"^\s*channel ([0-9]+)", result.stdout, re.MULTILINE)
    value = f"{mode[1] if mode else 'no mode'}, {f'ch {channel[1]}' if channel else 'no channel'}"
    expected = f"monitor, ch {inputs.cfg.preflight.channel}"
    if value != expected:
        return _Outcome(Status.FAIL, value, f"expected {expected}")
    return _Outcome(Status.PASS, value)


def _power_index(inputs: _Inputs) -> _Outcome:
    preflight = inputs.cfg.preflight
    index = _whole_number(
        inputs.readers.read_text(
            f"/sys/module/{preflight.module}/parameters/{preflight.power_param}"
        )
    )
    if index is None:
        return _unknown("the driver's power parameter could not be read")
    if index == 0:
        return _Outcome(Status.WARN, "0", "no transmit power override is set")
    return _Outcome(Status.PASS, str(index))


def _stats_api(inputs: _Inputs) -> _Outcome:
    age = inputs.link.last_record_age_s
    if age is None:
        return _unknown("no statistics record received")
    limit = inputs.cfg.wfb.stale_after_s
    value = f"last record {age:.1f} s ago"
    if age > limit:
        return _Outcome(Status.FAIL, value, f"older than {limit:g} s")
    return _Outcome(Status.PASS, value)


def _wfb_version(inputs: _Inputs) -> _Outcome:
    version = inputs.link.wfb_version
    expected = inputs.cfg.wfb.expected_version
    if not version:
        return _unknown("WFB-ng has not reported a version")
    if not expected:
        return _Outcome(Status.PASS, version, "not compared: no expected version is set")
    if version != expected:
        return _Outcome(Status.WARN, version, f"expected {expected}")
    return _Outcome(Status.PASS, version)


def _battery(inputs: _Inputs) -> _Outcome:
    supplies = inputs.readers.list_dir(_POWER)
    if supplies is None:
        return _unknown("power supplies could not be listed")
    levels = []
    for name in supplies:
        if fnmatchcase(name, "BAT*"):
            level = _whole_number(inputs.readers.read_text(f"{_POWER}/{name}/capacity"))
            if level is None:
                return _unknown("the battery level could not be read")
            levels.append(level)
    if not levels:
        return _unknown("no battery found")
    lowest = min(levels)
    note = f"lowest of {len(levels)} batteries" if len(levels) > 1 else ""
    limit = inputs.cfg.preflight.battery_warn_pct
    if lowest < limit:
        detail = f"below {limit} %"
        return _Outcome(Status.WARN, f"{lowest} %", f"{detail}, {note}" if note else detail)
    return _Outcome(Status.PASS, f"{lowest} %", note)


def _disk(inputs: _Inputs) -> _Outcome:
    free = inputs.readers.disk_free_mb(inputs.data_path)
    if free is None:
        return _unknown("free space could not be read")
    limit = inputs.cfg.preflight.disk_warn_mb
    value = f"{int(free)} MB free"
    if free < limit:
        return _Outcome(Status.WARN, value, f"below {limit} MB")
    return _Outcome(Status.PASS, value)


def _sleep(inputs: _Inputs) -> _Outcome:
    """Automatic suspend on mains power.

    [PROPOSED] The file, group, key, and the meaning of 0 are not verified on an installed
    system. An absent key is therefore UNKNOWN, not a default.
    """
    text = inputs.readers.read_text(os.path.expanduser("~/.config/powerdevilrc"))
    if text is None:
        return _unknown("the desktop power settings could not be read")
    group = ""
    action = None
    for line in map(str.strip, text.splitlines()):
        if line.startswith("["):
            group = line
        elif group == "[AC][SuspendAndShutdown]":
            key, _, value = line.partition("=")
            if key.strip() == "AutoSuspendAction":
                action = _whole_number(value)
    if action is None:
        return _unknown("no automatic suspend setting found")
    if action != 0:
        return _Outcome(Status.WARN, "automatic suspend on", "the computer may sleep in use")
    return _Outcome(Status.PASS, "automatic suspend off")


def _whole_number(text: str | None) -> int | None:
    try:
        return None if text is None else int(text)
    except ValueError:
        return None


_CHECKS: tuple[tuple[str, str, Callable[[_Inputs], _Outcome]], ...] = (
    ("kernel", "Kernel", _kernel),
    ("worker_service", "WFB-ng service", _worker_service),
    ("services_enabled", "Services enabled at boot", _services_enabled),
    ("adapter", "Radio adapter", _adapter),
    ("network_manager", "NetworkManager", _network_manager),
    ("mode_channel", "Mode and channel", _mode_channel),
    ("power_index", "Transmit power index", _power_index),
    ("stats_api", "Statistics feed", _stats_api),
    ("wfb_version", "WFB-ng version", _wfb_version),
    ("battery", "Battery", _battery),
    ("disk", "Disk space", _disk),
    ("sleep", "Automatic suspend", _sleep),
)
CHECK_IDS: tuple[str, ...] = tuple(check_id for check_id, _, _ in _CHECKS)
