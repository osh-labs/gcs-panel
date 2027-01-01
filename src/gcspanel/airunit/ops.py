"""The fixed remote commands that the panel runs on the air unit (F-402, F-405).

`render` returns one of five fixed command strings. These are the only commands that the panel
sends to an air unit. Only the WFB file and its `.gcspanel.bak` backup are ever written. The
telemetry file is only read. `check_op` refuses anything outside the fixed set, so `render` never
builds a command from an unchecked value.

Reasons returned by `check_op` are for display and logs. They never hold a path.
"""

from __future__ import annotations

import re

from gcspanel.airunit.types import Apply, Backup, ReadFiles, RemoteOp, Restore, SetKey
from gcspanel.config import AirUnitConfig

KEY_CHANNEL = "channel"
KEY_POWER = "driver_txpower_override"
WRITABLE_KEYS: frozenset[str] = frozenset({KEY_CHANNEL, KEY_POWER})
BACKUP_SUFFIX = ".gcspanel.bak"
MARKER = "@@gcspanel@@"

# The rule of Ref C for `air_unit.wfb_file` and `air_unit.telemetry_file`, checked again here.
_REMOTE_FILE = re.compile(r"(?!.*\.\.)/[A-Za-z0-9._/-]+")

# Whole-number range for each writable key, and the allowlist that holds its allowed values.
_CHANNEL_RANGE = (1, 177)
_POWER_RANGE = (1, 63)


def _path_ok(path: object) -> bool:
    return isinstance(path, str) and _REMOTE_FILE.fullmatch(path) is not None


def _value_reason(key: str, value: object, cfg: AirUnitConfig) -> str | None:
    if type(value) is not int:
        return "the value is not a whole number"
    if key == KEY_CHANNEL:
        low, high = _CHANNEL_RANGE
        allowed = cfg.channel_allowlist
        what = "channel"
    else:
        low, high = _POWER_RANGE
        allowed = cfg.power_allowlist
        what = "power index"
    if not low <= value <= high:
        return f"the {what} is outside {low} to {high}"
    if not allowed:
        return f"no {what} is allowed by configuration"
    if value not in allowed:
        return f"the {what} is not in the allowlist"
    return None


def check_op(op: RemoteOp, cfg: AirUnitConfig) -> str | None:
    """Return `None` when the operation is allowed, else the reason it is refused."""
    if not _path_ok(cfg.wfb_file) or not _path_ok(cfg.telemetry_file):
        return "an air unit file path in configuration is not allowed"
    wfb, tel = cfg.wfb_file, cfg.telemetry_file
    if tel in (wfb, wfb + BACKUP_SUFFIX) or wfb == tel + BACKUP_SUFFIX:
        # The telemetry file would be written by Backup, SetKey, or Restore (F-405).
        return "the air unit telemetry file and WFB file in configuration overlap"
    if isinstance(op, SetKey):
        if not isinstance(op.key, str) or op.key not in WRITABLE_KEYS:
            return "the key is not one the panel may change"
        return _value_reason(op.key, op.value, cfg)
    if isinstance(op, ReadFiles | Backup | Apply | Restore):
        return None
    return "the operation is not one of the fixed air unit operations"


def render(op: RemoteOp, cfg: AirUnitConfig) -> str:
    """Return the fixed command for `op`. Raises `ValueError` when `check_op` refuses it."""
    reason = check_op(op, cfg)
    if reason is not None:
        raise ValueError(reason)
    wfb = cfg.wfb_file
    backup = wfb + BACKUP_SUFFIX
    if isinstance(op, ReadFiles):
        tel = cfg.telemetry_file
        return (
            f"cat /proc/uptime; echo {MARKER}; "
            f"cat {wfb}; echo; echo {MARKER}; "
            f"cat {tel}; echo; echo {MARKER}; "
            f"cat {backup} 2>/dev/null; echo; echo {MARKER}"
        )
    if isinstance(op, Backup):
        return f"cp -p {wfb} {backup}"
    if isinstance(op, SetKey):
        return f"sed -i 's/^{op.key}=.*/{op.key}={op.value}/' {wfb}"
    if isinstance(op, Apply):
        return "reboot"
    if isinstance(op, Restore):
        return f"cp -p {backup} {wfb}"
    raise ValueError("the operation is not one of the fixed air unit operations")
