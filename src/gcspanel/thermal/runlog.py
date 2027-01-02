"""The thermal run log: one CSV file per run, its writer, and its reader.

Layout of a file:

    # gcspanel thermal run v1
    # label: <clean label>
    # started_utc: <YYYY-MM-DDTHH:MM:SS.sssZ>
    # <key>: <value>            (one line per meta entry)
    t_utc,iso_utc,run_s,...      (the column line, COLUMNS)
    <rows>

`None` is the empty cell, so a missing value is never read back as 0. The file holds no
directory, host, address, or user name: only what the caller passes as meta.
"""

from __future__ import annotations

import csv
import io
import math
import os
import re
import time
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import fields, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

from gcspanel.thermal.types import T0_SOURCES, TEMP_SOURCES, Run, RunFile, ThermalSample

FORMAT_LINE = "# gcspanel thermal run v1"

_SAMPLE_FIELDS: tuple[str, ...] = tuple(f.name for f in fields(ThermalSample))
COLUMNS: tuple[str, ...] = ("t_utc", "iso_utc", *_SAMPLE_FIELDS[1:])

_LABEL_MAX = 60
_SLUG_MAX = 24
_UNLABELED = "unlabeled"
_RESERVED_KEYS = ("label", "started_utc")
_KEY_FORM = re.compile(r"[A-Za-z0-9_]+")

# Cell forms by field. Fixed decimals: 3 for times, ages, volts, and percent; 2 for
# temperatures; 1 for the radio levels in dBm and dB.
_TEMPS = frozenset(
    {
        "air_temp_c",
        "air_temp_page_c",
        "air_temp_mav_c",
        "radio_temp_c",
        "fc_imu_temp_c",
        "fc_mcu_temp_c",
    }
)
_LEVELS = frozenset({"rssi_dbm", "snr_db"})
_FLOATS3 = frozenset(
    {
        "t_utc",
        "run_s",
        "since_up_s",
        "page_age_s",
        "fc_hb_age_s",
        "air_msg_age_s",
        "link_age_s",
        "loss_before_pct",
        "loss_after_pct",
        "fc_vcc_v",
        "fc_vservo_v",
        "batt_v",
        "fc_mcu_v",
        "fc_boot_s",
    }
)
_INTS = frozenset({"fc_hb_count", "air_msg_count"})
_OPT_INTS = frozenset({"fc_gap_messages", "rx_packets", "fec_rec"})
_TEXTS = frozenset({"t0_source", "air_temp_src", "link_state", "armed"})
_ARMED = ("", "ARMED", "DISARMED", "UNKNOWN")


def _decimals(name: str) -> int:
    if name in _TEMPS:
        return 2
    if name in _LEVELS:
        return 1
    return 3


def clean_label(label: str) -> str:
    """Control characters removed, whitespace collapsed, at most 60 characters."""
    chars: list[str] = []
    for ch in label:
        if ch.isspace():
            chars.append(" ")
        elif unicodedata.category(ch).startswith("C"):
            continue
        else:
            chars.append(ch)
    text = " ".join("".join(chars).split())
    text = text[:_LABEL_MAX].strip()
    return text or _UNLABELED


def run_slug(label: str) -> str:
    """Lower case ASCII letters and digits; every other run of characters becomes "-"."""
    slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
    slug = slug[:_SLUG_MAX].rstrip("-")
    return slug or _UNLABELED


def iso_utc(t_utc: float) -> str:
    """`YYYY-MM-DDTHH:MM:SS.sssZ`, from the time rounded to milliseconds."""
    secs, ms = divmod(round(t_utc * 1000), 1000)
    stamp = datetime.fromtimestamp(secs, UTC).strftime("%Y-%m-%dT%H:%M:%S")
    return f"{stamp}.{ms:03d}Z"


def _parse_iso(text: str) -> float | None:
    try:
        moment = datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)
    except ValueError:
        return None
    return round(moment.timestamp(), 3)


def _float_cell(value: float | None, decimals: int) -> str:
    if value is None or not math.isfinite(value):
        return ""
    return f"{value:.{decimals}f}"


def sample_to_row(sample: ThermalSample) -> dict[str, str]:
    row: dict[str, str] = {
        "t_utc": _float_cell(sample.t_utc, 3),
        "iso_utc": iso_utc(sample.t_utc),
    }
    for name in _SAMPLE_FIELDS[1:]:
        value = getattr(sample, name)
        if name == "events":
            row[name] = _one_line(";".join(value))
        elif name == "dropout":
            row[name] = "" if value is None else ("1" if value else "0")
        elif name in _TEXTS:
            row[name] = _one_line(value)
        elif name in _INTS or name in _OPT_INTS:
            row[name] = "" if value is None else str(int(value))
        else:
            row[name] = _float_cell(value, _decimals(name))
    return row


def _one_line(text: str) -> str:
    return " ".join(text.splitlines()) if ("\n" in text or "\r" in text) else text


def _read_float(name: str, cell: str) -> float | None:
    if cell == "":
        return None
    value = float(cell)
    if not math.isfinite(value):
        raise ValueError(f"{name}: not a finite number")
    return value


def _read_int(name: str, cell: str) -> int | None:
    if cell == "":
        return None
    if not re.fullmatch(r"-?[0-9]+", cell):
        raise ValueError(f"{name}: not a whole number")
    return int(cell)


def row_to_sample(row: Mapping[str, str]) -> ThermalSample:
    """The sample of one row. ValueError for a row that cannot be read."""
    cells: dict[str, str] = {}
    for name in _SAMPLE_FIELDS:
        cell = row.get(name)
        if not isinstance(cell, str):
            raise ValueError(f"{name}: missing")
        cells[name] = cell
    values: dict[str, object] = {}
    for name, cell in cells.items():
        if name == "events":
            values[name] = tuple(part for part in cell.split(";") if part)
        elif name == "dropout":
            if cell not in ("", "0", "1"):
                raise ValueError("dropout: not 0, 1, or empty")
            values[name] = None if cell == "" else cell == "1"
        elif name in _TEXTS:
            values[name] = cell
        elif name in _INTS:
            number = _read_int(name, cell)
            if number is None:
                raise ValueError(f"{name}: empty")
            values[name] = number
        elif name in _OPT_INTS:
            values[name] = _read_int(name, cell)
        else:
            values[name] = _read_float(name, cell)
    if values["t_utc"] is None:
        raise ValueError("t_utc: empty")
    if values["t0_source"] not in T0_SOURCES:
        raise ValueError("t0_source: unknown")
    if values["air_temp_src"] not in TEMP_SOURCES:
        raise ValueError("air_temp_src: unknown")
    if values["armed"] not in _ARMED:
        raise ValueError("armed: unknown")
    return ThermalSample(**values)  # type: ignore[arg-type]


def _header_value(value: str) -> str:
    return value.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")


def _format_record(cells: Sequence[str]) -> str:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerow(cells)
    return buffer.getvalue()


class RunWriter:
    """Writes one run file. Every row is flushed before `write` returns."""

    def __init__(
        self,
        directory: Path,
        label: str,
        *,
        started_utc: float,
        meta: Mapping[str, str],
    ) -> None:
        for key in meta:
            if not _KEY_FORM.fullmatch(key):
                raise ValueError("meta keys are letters, digits, and '_'")
        self._label = clean_label(label)
        try:
            stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(math.floor(started_utc)))
            started_iso = iso_utc(started_utc)
        except (OverflowError, ValueError, OSError) as exc:
            raise OSError("run start time is out of range") from exc
        lines = [FORMAT_LINE, f"# label: {self._label}", f"# started_utc: {started_iso}"]
        for key, value in meta.items():
            if key in _RESERVED_KEYS:
                continue
            lines.append(f"# {key}: {_header_value(str(value))}")
        header = "\n".join(lines) + "\n" + _format_record(COLUMNS)
        stem = f"run-{stamp}-{run_slug(self._label)}"
        directory.mkdir(parents=True, exist_ok=True)
        self._file, self._name = self._create(directory, stem)
        self._rows = 0
        self._closed = False
        try:
            self._file.write(header)
            self._file.flush()
        except Exception as exc:
            # Leave no empty or partial file behind.
            self._closed = True
            path = directory / self._name
            try:
                self._file.close()
            except Exception:
                pass
            try:
                os.unlink(path)
            except OSError:
                pass
            if isinstance(exc, OSError):
                raise
            raise OSError("cannot write the run file header") from exc

    @staticmethod
    def _create(directory: Path, stem: str) -> tuple[IO[str], str]:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND
        number = 1
        while True:
            name = f"{stem}.csv" if number == 1 else f"{stem}-{number}.csv"
            try:
                fd = os.open(directory / name, flags, 0o644)
            except FileExistsError:
                number += 1
                continue
            return os.fdopen(fd, "a", encoding="utf-8", newline=""), name

    @property
    def name(self) -> str:
        return self._name

    @property
    def rows(self) -> int:
        return self._rows

    def write(self, sample: ThermalSample) -> None:
        """Append one row and flush it. OSError for every failure, also after `close`."""
        if self._closed:
            raise OSError("the run file is closed")
        try:
            row = sample_to_row(sample)
            line = _format_record([row[name] for name in COLUMNS])
        except (OverflowError, ValueError, TypeError, OSError) as exc:
            raise OSError("the sample cannot be written") from exc
        try:
            self._file.write(line)
            self._file.flush()
        except ValueError as exc:  # a file closed underneath
            raise OSError("the run file is closed") from exc
        self._rows += 1

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._file.close()


def _parse_header(lines: list[str]) -> dict[str, str]:
    meta: dict[str, str] = {}
    for line in lines:
        if line == FORMAT_LINE or not line.startswith("# "):
            continue
        key, sep, value = line[2:].partition(": ")
        if sep:
            meta[key] = value
    return meta


def _run_file(path: Path, header: Mapping[str, str], size: int) -> RunFile:
    started = header.get("started_utc")
    return RunFile(
        path=path,
        name=path.name,
        label=header.get("label", ""),
        started_utc=None if started is None else _parse_iso(started),
        size_bytes=size,
    )


def _read_header(path: Path) -> dict[str, str]:
    lines: list[str] = []
    with path.open(encoding="utf-8", errors="replace", newline="") as handle:
        for line in handle:
            if not line.startswith("#"):
                break
            lines.append(line.rstrip("\r\n"))
    return _parse_header(lines)


def list_runs(directory: Path) -> tuple[RunFile, ...]:
    """The run files of a directory, newest first. Reads header lines only."""
    try:
        paths = [p for p in directory.glob("run-*.csv") if p.is_file()]
    except OSError:
        return ()
    found: list[RunFile] = []
    for path in paths:
        try:
            header = _read_header(path)
            size = path.stat().st_size
        except OSError:
            continue
        found.append(_run_file(path, header, size))
    found.sort(key=lambda f: f.name, reverse=True)
    found.sort(
        key=lambda f: -math.inf if f.started_utc is None else f.started_utc,
        reverse=True,
    )
    return tuple(found)


def load_run(path: Path) -> Run:
    """Read a run file. OSError only; a row that cannot be read is skipped and counted."""
    raw = path.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    lines = text.split("\n")
    header_lines: list[str] = []
    index = 0
    while index < len(lines) and lines[index].startswith("#"):
        header_lines.append(lines[index].rstrip("\r"))
        index += 1
    header = _parse_header(header_lines)
    # One line is one row: text cells never hold a line break (see sample_to_row), so each line
    # is read alone and a stray quote or an overlong field costs only its own line.
    body = [line.rstrip("\r") for line in lines[index:]]
    truncated = bool(body) and body[-1] != ""
    samples: list[ThermalSample] = []
    skipped = 0
    columns: list[str] | None = None
    for number, line in enumerate(body):
        if line == "":
            continue
        record = _parse_line(line)
        if columns is None:
            columns = record
            if columns is None:
                columns = []
            continue
        if (number == len(body) - 1 and truncated) or record is None:
            skipped += 1
            continue
        if len(record) != len(columns):
            skipped += 1
            continue
        try:
            samples.append(row_to_sample(dict(zip(columns, record, strict=True))))
        except ValueError:
            skipped += 1

    t0_utc, t0_source = _power_on(samples)
    if t0_utc is not None:
        samples = [_with_since_up(s, round(s.t_utc - t0_utc, 3)) for s in samples]
    return Run(
        file=_run_file(path, header, len(raw)),
        meta=header,
        samples=tuple(samples),
        t0_utc=t0_utc,
        t0_source=t0_source,
        skipped_lines=skipped,
    )


def _parse_line(line: str) -> list[str] | None:
    """The cells of one line, or None when the line is not one well-formed CSV record."""
    try:
        records = list(csv.reader([line], strict=True))
    except csv.Error:
        return None
    return records[0] if len(records) == 1 else None


def _power_on(samples: list[ThermalSample]) -> tuple[float | None, str]:
    for source in ("fc_boot", "first_packet"):
        for sample in reversed(samples):
            if sample.t0_source == source and sample.since_up_s is not None:
                return round(sample.t_utc - sample.since_up_s, 3), source
    return None, ""


def _with_since_up(sample: ThermalSample, since_up_s: float) -> ThermalSample:
    return replace(sample, since_up_s=since_up_s)
