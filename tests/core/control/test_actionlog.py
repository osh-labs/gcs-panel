"""Action log: durable JSON lines, failure reporting, and appending across instances."""

from __future__ import annotations

import json
from pathlib import Path
from typing import IO

import pytest

from gcspanel.clock import FakeClock
from gcspanel.control.actionlog import ActionLog
from gcspanel.control.types import Action, GroundState, Outcome


def _lines(path: Path) -> list[dict[str, object]]:
    with path.open(encoding="utf-8") as handle:  # a second handle, not the log's own
        return [json.loads(line) for line in handle]


def test_line_is_on_disk_when_write_returns(tmp_path: Path) -> None:
    clock = FakeClock()
    log = ActionLog(tmp_path, clock=clock)
    path = tmp_path / "actions" / "actions.jsonl"
    assert not path.exists()  # opened at the first write
    assert log.write("intent", number=1, action=Action.LINK_START, index=None) is True
    assert _lines(path) == [
        {"t": clock.utc(), "kind": "intent", "number": 1, "action": "link-start", "index": None}
    ]
    assert log.ok is True
    log.close()


def test_fields_are_json(tmp_path: Path) -> None:
    clock = FakeClock()
    log = ActionLog(tmp_path, clock=clock)
    state = GroundState("active", 1, 1, "monitor", 165, 1000.0, 1_800_000_000.0)
    assert log.write(
        "result",
        number=2,
        action=Action.SET_POWER,
        index=1,
        override=False,
        armed="DISARMED",
        last_known="DISARMED",
        last_known_age_s=None,
        demo=True,
        outcome=Outcome.CONFIRMED,
        detail="",
        helper_code="OK",
        steps=(("iw-set-txpower", 0),),
        before=None,
        after=state,
    )
    (line,) = _lines(log.path)
    assert line["outcome"] == "CONFIRMED"
    assert line["action"] == "set-power"
    assert line["steps"] == [["iw-set-txpower", 0]]
    assert line["before"] is None
    assert line["after"] == {
        "service": "active",
        "adapters": 1,
        "power_index": 1,
        "mode": "monitor",
        "channel": 165,
        "read_mono": 1000.0,
        "read_utc": 1_800_000_000.0,
    }
    log.close()


def test_unwritable_directory_then_recovery(tmp_path: Path) -> None:
    # A file where the directory must be: fails even when the tests run as root.
    blocker = tmp_path / "actions"
    blocker.write_text("", encoding="utf-8")
    log = ActionLog(tmp_path, clock=FakeClock())
    assert log.write("intent", number=1) is False
    assert log.ok is False
    blocker.unlink()
    assert log.write("intent", number=2) is True
    assert log.ok is True
    assert [line["number"] for line in _lines(log.path)] == [2]
    log.close()


def test_value_that_is_not_json_gives_false(tmp_path: Path) -> None:
    log = ActionLog(tmp_path, clock=FakeClock())
    assert log.write("intent", number=object()) is False
    assert log.ok is False
    assert log.write("intent", number=float("nan")) is False
    assert log.write("intent", number=3) is True
    assert log.ok is True
    log.close()


def test_second_log_appends(tmp_path: Path) -> None:
    clock = FakeClock()
    first = ActionLog(tmp_path, clock=clock)
    assert first.write("intent", number=1)
    first.close()
    clock.advance(1.0)
    second = ActionLog(tmp_path, clock=clock)
    assert second.write("result", number=1)
    lines = _lines(second.path)
    assert [(line["kind"], line["number"]) for line in lines] == [("intent", 1), ("result", 1)]
    assert lines[1]["t"] == lines[0]["t"] + 1.0  # type: ignore[operator]
    second.close()


def test_reserved_keys_are_not_overwritten(tmp_path: Path) -> None:
    clock = FakeClock()
    log = ActionLog(tmp_path, clock=clock)
    assert log.write("intent", t=0.0)
    assert _lines(log.path)[0]["t"] == clock.utc()
    log.close()


class _FailsPartway:
    """Wraps the log's handle: writes the first half of the text, then fails."""

    def __init__(self, inner: IO[str]) -> None:
        self._inner = inner

    def write(self, text: str) -> int:
        self._inner.write(text[: len(text) // 2])
        self._inner.flush()
        raise OSError("disk full")

    def close(self) -> None:
        self._inner.close()


def test_line_after_a_partial_write_starts_on_its_own_line(tmp_path: Path) -> None:
    log = ActionLog(tmp_path, clock=FakeClock())
    assert log.write("intent", number=1)
    handle = log._handle
    assert handle is not None
    log._handle = _FailsPartway(handle)  # type: ignore[assignment]
    assert log.write("result", number=1, detail="x" * 40) is False
    assert not log.path.read_bytes().endswith(b"\n")  # the partial line is on disk
    assert log.write("intent", number=2) is True
    assert log.write("intent", number=3) is True
    lines = log.path.read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0])["number"] == 1
    assert [json.loads(line)["number"] for line in lines[2:]] == [2, 3]
    with pytest.raises(ValueError):
        json.loads(lines[1])
    log.close()


def test_new_log_after_a_torn_file_starts_on_its_own_line(tmp_path: Path) -> None:
    (tmp_path / "actions").mkdir()
    path = tmp_path / "actions" / "actions.jsonl"
    path.write_bytes(b'{"t": 1, "kind": "intent"}\n{"t": 2, "ki')
    log = ActionLog(tmp_path, clock=FakeClock())
    assert log.write("intent", number=7)
    assert json.loads(path.read_text(encoding="utf-8").splitlines()[-1])["number"] == 7
    log.close()
