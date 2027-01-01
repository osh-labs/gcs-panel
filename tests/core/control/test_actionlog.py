"""Action log: durable JSON lines, failure reporting, and appending across instances."""

from __future__ import annotations

import json
from pathlib import Path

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
