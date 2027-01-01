"""The append-only action log: one JSON line per intent, result, or refusal (Ref E.3).

Each line is flushed and synced before `write` returns, so a line that was reported as written
survives a crash of the panel. A failed write never raises; it sets `ok` to false until a later
write succeeds, so the panel can show that the log is not being kept.
"""

from __future__ import annotations

import dataclasses
import enum
import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import IO

from gcspanel.clock import Clock

KINDS = ("intent", "result", "refused", "bench_intent", "bench_step", "bench_result")


def _plain(value: object) -> object:
    """JSON form of the values an action line carries: dataclasses, enums, and mappings."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, set | frozenset):
        return sorted(value, key=str)
    raise TypeError("value cannot be logged")


def _ends_with_newline(path: Path) -> bool:
    """Whether the file is empty or its last byte is a newline. An unreadable file counts as not."""
    try:
        with path.open("rb") as handle:
            size = handle.seek(0, os.SEEK_END)
            if size == 0:
                return True
            handle.seek(size - 1)
            return handle.read(1) == b"\n"
    except OSError:
        return False


class ActionLog:
    def __init__(self, directory: Path, *, clock: Clock) -> None:
        self._path = Path(directory) / "actions" / "actions.jsonl"
        self._clock = clock
        self._handle: IO[str] | None = None
        # True when the file does not end with a newline, for example after a write that
        # failed partway. The next line then starts with one, so it always parses.
        self._needs_newline = False
        self._ok = True

    @property
    def path(self) -> Path:
        return self._path

    @property
    def ok(self) -> bool:
        return self._ok

    def write(self, kind: str, **fields: object) -> bool:
        """Append one line `{"t": <utc>, "kind": <kind>, ...fields}`. False when it failed."""
        body: dict[str, object] = {"t": self._clock.utc(), "kind": kind}
        body.update((key, value) for key, value in fields.items() if key not in body)
        try:
            line = json.dumps(body, default=_plain, allow_nan=False, sort_keys=False)
        except (TypeError, ValueError):
            self._ok = False
            return False
        try:
            handle = self._open()
            handle.write(("\n" if self._needs_newline else "") + line + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        except OSError:
            self._drop()
            self._ok = False
            return False
        self._needs_newline = False
        self._ok = True
        return True

    def close(self) -> None:
        self._drop()

    def _open(self) -> IO[str]:
        if self._handle is None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._handle = open(self._path, "a", encoding="utf-8")  # noqa: SIM115 - kept open
            self._needs_newline = not _ends_with_newline(self._path)
        return self._handle

    def _drop(self) -> None:
        handle, self._handle = self._handle, None
        if handle is not None:
            try:
                handle.close()
            except OSError:
                pass
