"""Session log (JSON lines) and CSV export.

The log never holds a host name, a user name, or a path. The WFB-ng `settings` record can contain
private values, so it is stored only through `redact_settings`. MAVLink position values are replaced
by `redact_position` unless the configuration keeps them. Credentials in MAVLink messages are never
stored.
"""

from __future__ import annotations

import csv
import json
import math
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from gcspanel.clock import Clock
from gcspanel.mavlink.types import MavMessage
from gcspanel.wfb.model import (
    RxRecord,
    SettingsRecord,
    TxRecord,
    antenna_views,
    best_antenna,
    parse_line,
    resolve_interval,
    rx_metrics,
    rx_state,
    tx_state,
)

# Dotted paths that are stored as received. `*` matches one section name.
SETTINGS_ALLOWLIST: tuple[str, ...] = (
    "type",
    "settings.common.version",
    "settings.common.log_interval",
    "settings.common.wifi_channel",
    "settings.common.wifi_region",
    "settings.*.fec_k",
    "settings.*.fec_n",
    "settings.*.fec_type",
    "settings.*.fec_timeout",
    "settings.*.fec_delay",
)
_ALLOWED_PATHS = tuple(tuple(path.split(".")) for path in SETTINGS_ALLOWLIST)
# Far deeper than any real configuration. Stops hostile nesting from exhausting the stack.
_MAX_DEPTH = 32

# A field with one of these words in its name is a position: `lat_int`, `next_lon`, `gpsAlt`.
_POSITION_WORDS = frozenset({"lat", "lon", "lng", "latitude", "longitude", "alt", "altitude"})
_NOT_POSITION = frozenset(
    {"alt_error", "altitude_minimum_delta", "altitude_type", "terrain_alt_variance"}
)
# Redacted in every message. `x`, `y`, and `z` are too, except in `_XYZ_NOT_POSITION`.
_POSITION_FIELDS = frozenset(
    {
        "terrain_height",
        "current_height",
        "bottom_clearance",
        "area_ceiling",
        "area_floor",
        "position_delta",
        *(f"baseline_{axis}_mm" for axis in "abc"),
        *(f"pos_{axis}" for axis in "xyz"),
        *(f"{axis}_pos" for axis in "xyz"),
        *(f"p{corner}{axis}" for corner in "12" for axis in "xyz"),
        # Raw bytes, which can hold another message.
        "data",
        "payload",
        "messages",
        "authentication_data",
    }
)
_XYZ_NOT_POSITION = frozenset({"MANUAL_CONTROL", "VISION_SPEED_ESTIMATE"})
_POSITION_IN_MESSAGE: Mapping[str, frozenset[str]] = {
    "COMMAND_LONG": frozenset({"param5", "param6", "param7"}),
    "MEMORY_VECT": frozenset({"value"}),
    "MOUNT_CONTROL": frozenset({"input_a", "input_b", "input_c"}),
    "OPEN_DRONE_ID_LOCATION": frozenset({"height"}),
}
_POSITION_MESSAGES = frozenset({"HOME_POSITION", "GPS_GLOBAL_ORIGIN", "SET_HOME_POSITION"})
_COMMAND_MESSAGES = frozenset({"COMMAND_LONG", "COMMAND_INT", "MISSION_ITEM", "MISSION_ITEM_INT"})
_FIRST_PARAMS = frozenset({"param1", "param2", "param3", "param4"})
# MAV_CMD values with a latitude, longitude, or altitude in param1 to param4 [SOURCE].
_POSITION_IN_FIRST_PARAMS = frozenset({21, 83, 85, 186, 190, 191, 205, 222, 42002, 42006, 43005})
# Messages that carry a named value: the field with the name, and the name parts of a position.
_LABEL_FIELDS = ("param_id", "name")
_LABELLED_PREFIXES = ("PARAM_", "NAMED_VALUE_")
_LABELLED_VALUES = frozenset(
    {"value", "param_value", "param_value0", "param_value_min", "param_value_max"}
)
_POSITION_LABEL = re.compile(r"LAT|LON|LNG|ALT|POS|HOME|ORIG", re.IGNORECASE)
_CAMEL_BREAK = re.compile(r"(?<=[a-z])(?=[A-Z])")
# A field whose name ends in one of these words is never logged. A URI can hold a login, and a
# network name identifies the site.
_SECRET_WORDS = frozenset(
    {"key", "login", "passkey", "passphrase", "password", "secret", "ssid", "token", "uri", "url"}
)
# Keys and signatures travel in the data of these messages.
_SECRET_DATA_MESSAGES = frozenset({"SECURE_COMMAND", "SECURE_COMMAND_REPLY"})
_SECRET_LABEL = re.compile(r"KEY|PASS|PSK|PWD|SECRET|SSID|TOKEN", re.IGNORECASE)
# A message outside the dialect. Its one field is the whole frame, which can hold a position.
_UNKNOWN_PREFIX = "UNKNOWN_"

_MAVLINK_FLUSH_S = 1.0

_SESSIONS_DIR = "sessions"
_NAME_TIME = "%Y%m%dT%H%M%SZ"
_NAME = re.compile(r"session-(\d{8}T\d{6}Z)(?:-(\d+))?\.jsonl")

CSV_COMMENT = (
    "# statistics are per interval (about 1 s); "
    "an event shorter than one interval may leave no trace"
)
CSV_COLUMNS: tuple[str, ...] = (
    "t_utc",
    "iso_utc",
    "kind",
    "stream",
    "record_state",
    "all",
    "out",
    "lost",
    "fec_rec",
    "frags",
    "frags_lost",
    "loss_before_fec_pct",
    "loss_after_fec_pct",
    "errors",
    "out_bitrate_bps",
    "best_rssi_dbm",
    "best_snr_db",
    "marker_number",
    "marker_note",
    "event",
)
_COUNTER_COLUMNS = ("all", "out", "lost", "fec_rec", "frags", "frags_lost")


def redact_settings(raw: Mapping[str, object]) -> dict[str, object]:
    """Copy of a settings record with every leaf outside the allowlist replaced by its type name."""
    return _redact(raw, ())


def _redact(section: Mapping[str, object], path: tuple[str, ...]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in section.items():
        here = (*path, key)
        if isinstance(value, Mapping):
            result[key] = _redact(value, here) if len(here) < _MAX_DEPTH else "dict"
        elif isinstance(value, list | tuple) or not _is_allowed(here):
            result[key] = type(value).__name__
        else:
            result[key] = value
    return result


def _is_allowed(path: tuple[str, ...]) -> bool:
    return any(
        len(path) == len(allowed)
        and all(want in ("*", name) for want, name in zip(allowed, path, strict=True))
        for allowed in _ALLOWED_PATHS
    )


def redact_position(name: str, fields: Mapping[str, object]) -> dict[str, object]:
    """Copy of the fields of message `name` with each position value replaced by its type name.

    When in doubt, a value is replaced. Free text (`STATUSTEXT`) is kept.
    """
    whole = name in _POSITION_MESSAGES or name.startswith(_UNKNOWN_PREFIX)
    scoped = _scoped_position_fields(name, fields)
    return {
        key: type(value).__name__ if whole or key in scoped or _is_position(key) else value
        for key, value in fields.items()
    }


def _is_position(field: str) -> bool:
    if field in _POSITION_FIELDS:
        return True
    return field not in _NOT_POSITION and not _POSITION_WORDS.isdisjoint(_words(field))


def _words(field: str) -> list[str]:
    return _CAMEL_BREAK.sub("_", field).lower().split("_")


def _scoped_position_fields(name: str, fields: Mapping[str, object]) -> frozenset[str]:
    """Fields that hold a position only in this message, or only with these contents."""
    found = _POSITION_IN_MESSAGE.get(name, frozenset())
    if name not in _XYZ_NOT_POSITION:
        found |= {"x", "y", "z"}
    if name in _COMMAND_MESSAGES and fields.get("command") in _POSITION_IN_FIRST_PARAMS:
        found |= _FIRST_PARAMS
    if _label_matches(_POSITION_LABEL, name, fields):
        found |= _LABELLED_VALUES
    return found


def _label_matches(pattern: re.Pattern[str], name: str, fields: Mapping[str, object]) -> bool:
    """Whether a named value has a matching name. A missing or unreadable name counts as one."""
    if not name.startswith(_LABELLED_PREFIXES):
        return False
    label = next((fields[key] for key in _LABEL_FIELDS if key in fields), None)
    return not isinstance(label, str) or pattern.search(label) is not None


def redact_secrets(name: str, fields: Mapping[str, object]) -> dict[str, object]:
    """Copy of the fields of message `name` with each credential replaced by its type name."""
    scoped: frozenset[str] = frozenset()
    if name in _SECRET_DATA_MESSAGES:
        scoped |= {"data"}
    if _label_matches(_SECRET_LABEL, name, fields):
        scoped |= _LABELLED_VALUES
    return {
        key: type(value).__name__ if key in scoped or _words(key)[-1] in _SECRET_WORDS else value
        for key, value in fields.items()
    }


class SessionRecorder:
    """Appends to one new session file.

    Every line is on disk when the call returns, except a `mavlink` line, which can wait up to one
    second for the next `flush_if_due`.
    """

    def __init__(self, directory: Path, *, clock: Clock) -> None:
        self._clock = clock
        self._started_utc = clock.utc()
        sessions = directory / _SESSIONS_DIR
        sessions.mkdir(parents=True, exist_ok=True)
        self._path = _create_unique(sessions, self._started_utc)
        self._file = self._path.open("ab")
        self._unflushed = False
        self._flush_mono = -math.inf

    @property
    def path(self) -> Path:
        return self._path

    @property
    def started_utc(self) -> float:
        return self._started_utc

    def write_raw(self, t_utc: float, kind: Literal["rx", "tx"], line: bytes) -> None:
        """Store a statistics record as received.

        Raises `ValueError` for any other line, so a settings record cannot get past redaction.
        """
        if not isinstance(parse_line(line), RxRecord if kind == "rx" else TxRecord):
            raise ValueError(f"not a valid {kind} record")
        # A newline in valid JSON can only be white space between tokens.
        self._write(t_utc, kind, line.strip().replace(b"\n", b" "))

    def write_settings(self, t_utc: float, raw: Mapping[str, object]) -> None:
        self._write(t_utc, "settings", _dump(redact_settings(raw)))

    def write_event(self, t_utc: float, event: str, **fields: object) -> None:
        """Store an event. The caller keeps host names, user names, and paths out of `fields`."""
        self._write(t_utc, "event", _dump({"event": event, **fields}))

    def write_marker(self, t_utc: float, number: int, note: str | None) -> None:
        """Store a marker. To set the note later, call again with the same number."""
        self._write(t_utc, "marker", _dump({"number": number, "note": note}))

    def write_check(self, t_utc: float, check_id: str, value: bool) -> None:
        self._write(t_utc, "check", _dump({"id": check_id, "value": value}))

    def write_mavlink(self, t_utc: float, msg: MavMessage, *, keep_position: bool) -> None:
        """Store a message. Credentials are always replaced, whatever `keep_position` is."""
        fields = redact_secrets(msg.name, msg.fields)
        if not keep_position:
            fields = redact_position(msg.name, fields)
        data = {
            "sysid": msg.sysid,
            "compid": msg.compid,
            "seq": msg.seq,
            "msg_id": msg.msg_id,
            "name": msg.name,
            "fields": fields,
        }
        self._write(t_utc, "mavlink", _dump(data), flush=False)
        self.flush_if_due()

    def write_armed(self, t_utc: float, state: str, last_known: str) -> None:
        self._write(t_utc, "armed", _dump({"state": state, "last_known": last_known}))

    def flush_if_due(self) -> None:
        """Put waiting `mavlink` lines on disk, at most once per second. Call it regularly."""
        if self._unflushed and self._clock.monotonic() - self._flush_mono >= _MAVLINK_FLUSH_S:
            self._flush()

    def close(self) -> None:
        self._file.close()

    def _write(self, t_utc: float, kind: str, data: bytes, *, flush: bool = True) -> None:
        head = b'{"t":%s,"kind":%s,"data":' % (_dump(t_utc), _dump(kind))
        self._file.write(head + data + b"}\n")
        self._unflushed = True
        if flush:
            self._flush()

    def _flush(self) -> None:
        self._file.flush()
        self._unflushed = False
        self._flush_mono = self._clock.monotonic()


def _dump(value: object) -> bytes:
    return json.dumps(value, separators=(",", ":")).encode("ascii")


def _create_unique(sessions: Path, started_utc: float) -> Path:
    stem = f"session-{datetime.fromtimestamp(started_utc, UTC).strftime(_NAME_TIME)}"
    number = 1
    while True:
        path = sessions / (f"{stem}.jsonl" if number == 1 else f"{stem}-{number}.jsonl")
        try:
            path.touch(exist_ok=False)
        except FileExistsError:
            number += 1
        else:
            return path


@dataclass(frozen=True)
class SessionFile:
    """`started_utc` comes from the file name, in whole seconds. `None` for a foreign name."""

    path: Path
    started_utc: float | None
    size_bytes: int


@dataclass(frozen=True)
class ExportResult:
    """`rows` counts every data row, markers included."""

    out_path: Path
    rows: int
    markers: int
    skipped_lines: int


def list_sessions(directory: Path) -> tuple[SessionFile, ...]:
    """Session files under the data directory, newest first. Unreadable names come last."""
    found: list[tuple[float, int, str, SessionFile]] = []
    for path in (directory / _SESSIONS_DIR).glob("session-*.jsonl"):
        try:
            size = path.stat().st_size
        except OSError:  # removed since it was listed
            continue
        started, number = _parse_name(path.name)
        order = -math.inf if started is None else started
        found.append((order, number, path.name, SessionFile(path, started, size)))
    found.sort(key=lambda item: item[:3], reverse=True)
    return tuple(item[3] for item in found)


def _parse_name(name: str) -> tuple[float | None, int]:
    match = _NAME.fullmatch(name)
    if match is None:
        return None, 0
    try:
        started = datetime.strptime(match[1], _NAME_TIME).replace(tzinfo=UTC)
    except ValueError:
        return None, 0
    return started.timestamp(), int(match[2] or 1)


@dataclass(frozen=True)
class _Entry:
    t_utc: float
    iso_utc: str
    kind: str
    data: dict[str, object]


def export_csv(session: Path, out: Path, *, default_interval_ms: int) -> ExportResult:
    """Replay a session through the model, with one row per record, marker, event, and armed change.

    A line that cannot be read is skipped and counted. The session may still be recording: lines
    added after the export starts are left out.
    """
    end = session.stat().st_size
    if out.exists() and out.samefile(session):
        raise ValueError("the export would overwrite the session file")

    # A note can be stored after its marker, so the notes are collected first.
    notes: dict[int, str] = {}
    for entry in _read_entries(session, end):
        if entry is not None and entry.kind == "marker":
            number, note = _marker(entry.data)
            if number is not None and note is not None:
                notes[number] = note

    rows = skipped = 0
    exported: set[int] = set()
    interval_s, assumed = resolve_interval(None, default_interval_ms)
    out.parent.mkdir(parents=True, exist_ok=True)
    # A JSON string can hold a lone surrogate, which UTF-8 cannot encode.
    with out.open("w", encoding="utf-8", errors="backslashreplace", newline="") as file:
        file.write(CSV_COMMENT + "\n")
        writer = csv.DictWriter(file, CSV_COLUMNS, restval="", lineterminator="\n")
        writer.writeheader()
        for entry in _read_entries(session, end):
            if entry is None:
                skipped += 1
                continue
            cells: dict[str, object] | None = None
            if entry.kind == "settings":
                settings = parse_line(_dump(entry.data))
                if isinstance(settings, SettingsRecord):
                    interval_s, assumed = resolve_interval(settings, default_interval_ms)
                else:
                    skipped += 1
                continue
            if entry.kind in ("rx", "tx"):
                cells = _record_cells(entry, interval_s, assumed)
            elif entry.kind == "marker":
                number, _ = _marker(entry.data)
                if number in exported:
                    continue
                if number is not None:
                    exported.add(number)
                    cells = {"marker_number": number, "marker_note": notes.get(number)}
            elif entry.kind == "event":
                event = entry.data.get("event")
                cells = {"event": event} if isinstance(event, str) else None
            elif entry.kind == "armed":
                state = entry.data.get("state")
                cells = {"event": state} if isinstance(state, str) else None
            else:  # not part of the export
                continue
            if cells is None:
                skipped += 1
                continue
            writer.writerow(
                {"t_utc": entry.t_utc, "iso_utc": entry.iso_utc, "kind": entry.kind, **cells}
            )
            rows += 1
    return ExportResult(out_path=out, rows=rows, markers=len(exported), skipped_lines=skipped)


def _read_entries(session: Path, end: int) -> Iterator[_Entry | None]:
    """Entries in the first `end` bytes, `None` for each line that is not a valid one."""
    position = 0
    with session.open("rb") as file:
        for line in file:
            if position >= end:
                return
            position += len(line)
            yield _parse_entry(line)


def _parse_entry(line: bytes) -> _Entry | None:
    try:
        obj = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if not isinstance(obj, dict):
        return None
    t_utc, kind, data = obj.get("t"), obj.get("kind"), obj.get("data")
    if isinstance(t_utc, bool) or not isinstance(t_utc, int | float):
        return None
    if not isinstance(kind, str) or not isinstance(data, dict):
        return None
    try:
        iso = datetime.fromtimestamp(t_utc, UTC).isoformat(timespec="milliseconds")
    except (ValueError, OverflowError, OSError):
        return None
    return _Entry(float(t_utc), iso.replace("+00:00", "Z"), kind, data)


def _marker(data: dict[str, object]) -> tuple[int | None, str | None]:
    number, note = data.get("number"), data.get("note")
    return (
        number if isinstance(number, int) and not isinstance(number, bool) else None,
        note if isinstance(note, str) else None,
    )


def _record_cells(entry: _Entry, interval_s: float, assumed: bool) -> dict[str, object] | None:
    """Cells of an `rx` or `tx` row. `None` in a cell is written as an empty cell."""
    record = parse_line(_dump(entry.data))
    if entry.kind == "tx" and isinstance(record, TxRecord):
        tx = tx_state(connected=True, record=record, age_s=0.0, stale_after_s=math.inf)
        return {"stream": record.stream_id, "record_state": tx.value}
    if entry.kind != "rx" or not isinstance(record, RxRecord):
        return None

    metrics = rx_metrics(record, interval_s=interval_s, interval_assumed=assumed)
    rx = rx_state(connected=True, record=record, age_s=0.0, stale_after_s=math.inf, metrics=metrics)
    best = best_antenna(antenna_views(record))
    return {
        "stream": record.stream_id,
        "record_state": rx.value,
        **{name: record.interval.get(name) for name in _COUNTER_COLUMNS},
        "loss_before_fec_pct": _percent(metrics.loss_before_fec),
        "loss_after_fec_pct": _percent(metrics.loss_after_fec),
        "errors": metrics.errors,
        "out_bitrate_bps": metrics.out_bitrate_bps,
        "best_rssi_dbm": None if best is None else best.entry.rssi_avg,
        "best_snr_db": None if best is None else best.entry.snr_avg,
    }


def _percent(fraction: float | None) -> float | None:
    return None if fraction is None else fraction * 100
