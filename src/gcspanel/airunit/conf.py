"""Reads the output of the `ReadFiles` command into what may be shown (F-403).

The output holds the uptime, the WFB file, the telemetry file, and the backup of the WFB file,
separated by marker lines. Only the configured display keys are kept, and never a key whose name
looks like key material. The raw text and every other value are discarded before `read_view`
returns.

File syntax [SOURCE: owner's record, not observed]: one `key=value` per line. White space around
the key and the value is dropped, and one pair of surrounding quotes. A line that starts with `#`,
an empty line, and a line without `=` are ignored. The last line for a key wins.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from types import MappingProxyType

from gcspanel.airunit.ops import KEY_CHANNEL, KEY_POWER, MARKER
from gcspanel.airunit.types import AirFiles
from gcspanel.clock import Clock
from gcspanel.config import AirUnitConfig

SECRET_NAME: re.Pattern[str] = re.compile(r"key|pass|secret|psk|token|ssid|link_id", re.IGNORECASE)

_WHOLE = re.compile(r"[0-9]{1,6}")
_PARTS = 5  # uptime, WFB file, telemetry file, backup, and the empty rest after the last marker


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _parse(lines: Sequence[str]) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key:
            pairs[key] = _unquote(value.strip())
    return pairs


def _whole(value: str | None) -> int | None:
    if value is None or _WHOLE.fullmatch(value) is None:
        return None
    return int(value)


def _uptime(lines: Sequence[str]) -> float | None:
    text = " ".join(lines).split()
    if not text:
        return None
    try:
        value = float(text[0])
    except ValueError:
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return value


def _shown(pairs: Mapping[str, str], keys: Sequence[str]) -> Mapping[str, str]:
    kept = {k: pairs[k] for k in keys if k in pairs and SECRET_NAME.search(k) is None}
    return MappingProxyType(kept)


def read_view(data: bytes, cfg: AirUnitConfig, *, clock: Clock) -> AirFiles | None:
    """Return the displayable view of a `ReadFiles` output, or `None` when it is not complete."""
    # Bytes that are not UTF-8 are replaced, so one bad byte in an unshown value does not lose
    # the read. A key name that holds a replaced byte matches no display key and is hidden.
    text = data.decode("utf-8", errors="replace")
    parts: list[list[str]] = [[]]
    # Split on "\n" only, so other line-break characters inside a line do not start a new one.
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    for raw in lines:
        line = raw.removesuffix("\r")
        if line.strip() == MARKER:
            parts.append([])
        else:
            parts[-1].append(line)
    del text, lines
    if len(parts) != _PARTS or any(line.strip() for line in parts[-1]):
        return None
    uptime_part, wfb_part, tel_part, backup_part, _ = parts
    wfb_pairs = _parse(wfb_part)
    tel_pairs = _parse(tel_part)
    backup_pairs = _parse(backup_part)
    uptime_s = _uptime(uptime_part)
    del parts, uptime_part, wfb_part, tel_part, backup_part

    wfb = _shown(wfb_pairs, cfg.display_keys_wfb)
    telemetry = _shown(tel_pairs, cfg.display_keys_telemetry)
    hidden = len(wfb_pairs) - len(wfb) + len(tel_pairs) - len(telemetry)
    has_backup = bool(backup_pairs)
    return AirFiles(
        wfb=wfb,
        telemetry=telemetry,
        hidden=hidden,
        channel=_whole(wfb_pairs.get(KEY_CHANNEL)),
        power_index=_whole(wfb_pairs.get(KEY_POWER)),
        has_backup=has_backup,
        backup_channel=_whole(backup_pairs.get(KEY_CHANNEL)),
        backup_power_index=_whole(backup_pairs.get(KEY_POWER)),
        uptime_s=uptime_s,
        read_mono=clock.monotonic(),
        read_utc=clock.utc(),
    )
