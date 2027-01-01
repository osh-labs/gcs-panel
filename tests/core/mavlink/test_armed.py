from __future__ import annotations

import io
import json
import os
from pathlib import Path

import pytest

from gcspanel.config import MavlinkConfig, load_config
from gcspanel.mavlink.armed import ArmedTracker, LastKnownStore
from gcspanel.mavlink.types import ArmedState, LastKnown, MavMessage

ARMED, DISARMED, UNKNOWN = ArmedState.ARMED, ArmedState.DISARMED, ArmedState.UNKNOWN
UTC = 1_800_000_000.0
UNTRUSTED = LastKnown(ARMED, None, store_error=True)


@pytest.fixture
def cfg(tmp_path: Path) -> MavlinkConfig:
    env = {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path)}
    return load_config(env=env, cwd=tmp_path).config.mavlink


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "state" / "armed.json"


class CountingStore(LastKnownStore):
    def __init__(self, path: Path) -> None:
        super().__init__(path)
        self.saved: list[tuple[ArmedState, float]] = []
        self.fail = False

    def save(self, state: ArmedState, t_utc: float) -> None:
        self.saved.append((state, t_utc))
        if self.fail:
            raise OSError("disk full")
        super().save(state, t_utc)


def marker(path: Path) -> Path:
    return path.with_name(path.name + ".seen")


def beat(
    t: float,
    base_mode: object = 0,
    *,
    sysid: int = 1,
    compid: int = 1,
    name: str = "HEARTBEAT",
) -> MavMessage:
    """A message at `t` seconds on both clocks, counted from their own origins."""
    return MavMessage(t, UTC + t, sysid, compid, 0, 0, name, {"base_mode": base_mode})


def test_never_seen(cfg: MavlinkConfig, path: Path) -> None:
    for store in (None, LastKnownStore(path)):
        view = ArmedTracker(cfg, store=store).view(0.0, UTC)
        assert view.state is UNKNOWN
        assert view.heartbeat_age_s is None
        assert view.last_known == LastKnown(UNKNOWN, None)
        assert view.last_known_age_s is None


@pytest.mark.parametrize(
    ("base_mode", "state"),
    [(0, DISARMED), (127, DISARMED), (128, ARMED), (128 | 81, ARMED), (255, ARMED)],
)
def test_state_follows_the_armed_bit(cfg: MavlinkConfig, base_mode: int, state: ArmedState) -> None:
    tracker = ArmedTracker(cfg, store=None)
    assert tracker.on_message(beat(10.0, base_mode))
    view = tracker.view(11.0, UTC + 12.0)
    assert view.state is state
    assert view.heartbeat_age_s == 1.0
    assert view.last_known == LastKnown(state, UTC + 10.0)
    assert view.last_known_age_s == 2.0


@pytest.mark.parametrize(("base_mode", "state"), [(0, DISARMED), (128, ARMED)])
def test_silence_gives_unknown_and_keeps_last_known(
    cfg: MavlinkConfig, base_mode: int, state: ArmedState
) -> None:
    tracker = ArmedTracker(cfg, store=None)
    tracker.on_message(beat(10.0, base_mode))
    limit = 10.0 + cfg.heartbeat_timeout_s
    assert tracker.view(limit, UTC).state is state
    late = tracker.view(limit + 0.001, UTC)
    assert late.state is UNKNOWN
    assert late.last_known.state is state


def test_change_is_reported_once_and_after_a_timeout(cfg: MavlinkConfig) -> None:
    tracker = ArmedTracker(cfg, store=None)
    beats = [(0.0, 0), (1.0, 0), (2.0, 128), (3.0, 128), (9.0, 128), (10.0, 0)]
    changes = [tracker.on_message(beat(t, mode)) for t, mode in beats]
    assert changes == [True, False, True, False, True, True]


@pytest.mark.parametrize(
    "other",
    [
        beat(14.0, 0, sysid=2),
        beat(14.0, 0, compid=190),
        beat(14.0, 0, sysid=3, compid=68),
        beat(14.0, 0, name="SYS_STATUS"),
        beat(14.0, None),
        beat(14.0, "0"),
        beat(14.0, False),
    ],
)
def test_other_messages_are_ignored(cfg: MavlinkConfig, path: Path, other: MavMessage) -> None:
    store = CountingStore(path)
    tracker = ArmedTracker(cfg, store=store)
    assert not tracker.on_message(other)
    assert tracker.view(14.0, UTC).state is UNKNOWN

    tracker.on_message(beat(10.0, 128))
    before = tracker.view(14.0, UTC + 14.0)
    assert not tracker.on_message(other)
    assert tracker.view(14.0, UTC + 14.0) == before
    assert tracker.view(15.5, UTC).state is UNKNOWN
    assert store.saved == [(ARMED, UTC + 10.0)]


@pytest.mark.parametrize(("base_mode", "state"), [(0, DISARMED), (128, ARMED)])
def test_restart_reports_unknown_with_the_stored_state(
    cfg: MavlinkConfig, path: Path, base_mode: int, state: ArmedState
) -> None:
    ArmedTracker(cfg, store=LastKnownStore(path)).on_message(beat(10.0, base_mode))
    assert json.loads(path.read_text()) == {"state": state.value, "t_utc": UTC + 10.0}

    # The monotonic clock restarted; only UTC spans the restart.
    view = ArmedTracker(cfg, store=LastKnownStore(path)).view(0.0, UTC + 70.0)
    assert view.state is UNKNOWN
    assert view.heartbeat_age_s is None
    assert view.last_known == LastKnown(state, UTC + 10.0)
    assert view.last_known_age_s == 60.0


def test_stored_armed_is_cleared_only_by_a_disarmed_vehicle(cfg: MavlinkConfig, path: Path) -> None:
    LastKnownStore(path).save(ARMED, UTC)
    tracker = ArmedTracker(cfg, store=LastKnownStore(path))
    tracker.on_message(beat(1.0, 0, sysid=2))
    assert tracker.view(1.0, UTC).last_known.state is ARMED
    tracker.on_message(beat(2.0, 0))
    assert tracker.view(2.0, UTC).last_known.state is DISARMED
    assert LastKnownStore(path).load() == LastKnown(DISARMED, UTC + 2.0)


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"{",
        b"\xff\xfe",
        b"null",
        b"[]",
        b'"DISARMED"',
        b"{}",
        b'{"state": "DISARMED"}',
        b'{"state": "DISARMED", "t_utc": null}',
        b'{"state": "DISARMED", "t_utc": "1"}',
        b'{"state": "DISARMED", "t_utc": true}',
        b'{"state": "DISARMED", "t_utc": NaN}',
        b'{"state": "DISARMED", "t_utc": 1' + b"0" * 400 + b"}",
        b'{"state": "UNKNOWN", "t_utc": 1.0}',
        b'{"state": "disarmed", "t_utc": 1.0}',
        b'{"state": ["DISARMED"], "t_utc": 1.0}',
        b"[" * 100_000,
    ],
)
def test_untrusted_content_loads_as_armed(
    cfg: MavlinkConfig, tmp_path: Path, content: bytes
) -> None:
    path = tmp_path / "armed.json"
    path.write_bytes(content)
    view = ArmedTracker(cfg, store=LastKnownStore(path)).view(0.0, UTC)
    assert view.state is UNKNOWN
    assert view.last_known == UNTRUSTED
    assert view.last_known_age_s is None


def test_unreadable_path_loads_as_armed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert LastKnownStore(tmp_path).load() == UNTRUSTED  # a directory in place of the file

    def denied(_: Path) -> bytes:
        raise PermissionError

    # Permission bits do not stop a test that runs as root, so the error is injected.
    monkeypatch.setattr(Path, "read_bytes", denied)
    assert LastKnownStore(tmp_path / "armed.json").load() == UNTRUSTED


def test_heartbeat_repairs_a_corrupt_store(cfg: MavlinkConfig, tmp_path: Path) -> None:
    path = tmp_path / "armed.json"
    path.write_bytes(b"{")
    tracker = ArmedTracker(cfg, store=LastKnownStore(path))
    tracker.on_message(beat(1.0, 0))
    expected = LastKnown(DISARMED, UTC + 1.0)
    assert tracker.view(1.0, UTC).last_known == expected
    assert LastKnownStore(path).load() == expected


def test_failed_replace_keeps_the_old_file(
    cfg: MavlinkConfig, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = LastKnownStore(path)
    store.save(ARMED, UTC)
    old = path.read_bytes()

    def fail(*_: object) -> None:
        raise OSError("injected")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail)
        with pytest.raises(OSError, match="injected"):
            store.save(DISARMED, UTC + 1.0)
        assert path.read_bytes() == old

        tracker = ArmedTracker(cfg, store=store)
        assert tracker.on_message(beat(1.0, 0))
        view = tracker.view(1.0, UTC)
        assert view.state is DISARMED
        assert view.last_known.store_error
        assert path.read_bytes() == old

    tracker.on_message(beat(11.0, 0))
    assert store.load() == LastKnown(DISARMED, UTC + 11.0)
    assert not tracker.view(11.0, UTC).last_known.store_error


def test_unknown_is_never_stored(path: Path) -> None:
    with pytest.raises(ValueError, match="UNKNOWN"):
        LastKnownStore(path).save(UNKNOWN, UTC)
    assert not path.exists()
    assert not marker(path).exists()


def test_saves_are_throttled(cfg: MavlinkConfig, path: Path) -> None:
    store = CountingStore(path)
    tracker = ArmedTracker(cfg, store=store)
    for second in range(22):
        tracker.on_message(beat(float(second), 128 if second >= 15 else 0))
    # First heartbeat, 10 s refresh, change at 15 s. The next refresh is due at 25 s.
    assert store.saved == [(DISARMED, UTC), (DISARMED, UTC + 10.0), (ARMED, UTC + 15.0)]


@pytest.mark.parametrize(("base_mode", "state", "saves"), [(0, DISARMED, 1), (128, ARMED, 10)])
def test_only_a_failed_armed_save_is_retried_on_every_heartbeat(
    cfg: MavlinkConfig, path: Path, base_mode: int, state: ArmedState, saves: int
) -> None:
    store = CountingStore(path)
    store.fail = True
    tracker = ArmedTracker(cfg, store=store)
    for second in range(10):
        tracker.on_message(beat(float(second), base_mode))
        assert tracker.view(float(second), UTC).last_known.store_error
    assert len(store.saved) == saves
    store.fail = False
    for second in range(10, 15):  # Once saved, the 10 s throttle applies again.
        tracker.on_message(beat(float(second), base_mode))
        assert not tracker.view(float(second), UTC).last_known.store_error
    assert len(store.saved) == saves + 1
    assert LastKnownStore(path).load() == LastKnown(state, UTC + 10.0)


def test_failed_armed_save_invalidates_a_disarmed_file(cfg: MavlinkConfig, path: Path) -> None:
    store = CountingStore(path)
    tracker = ArmedTracker(cfg, store=store)
    tracker.on_message(beat(0.0, 0))
    store.fail = True
    assert tracker.on_message(beat(1.0, 128))
    assert path.read_bytes() == b""
    assert LastKnownStore(path).load() == UNTRUSTED
    view = tracker.view(1.0, UTC)
    assert view.state is ARMED
    assert view.last_known == LastKnown(ARMED, UTC + 1.0, store_error=True)


def test_failed_armed_save_keeps_an_armed_file(cfg: MavlinkConfig, path: Path) -> None:
    store = CountingStore(path)
    store.save(ARMED, UTC)
    store.fail = True
    ArmedTracker(cfg, store=store).on_message(beat(1.0, 128))
    assert LastKnownStore(path).load() == LastKnown(ARMED, UTC)


def test_failed_truncation_removes_the_file_or_tries_again(
    cfg: MavlinkConfig, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = LastKnownStore(path)
    tracker = ArmedTracker(cfg, store=store)
    tracker.on_message(beat(0.0, 0))

    def fail(*_: object, **__: object) -> None:
        raise OSError("read-only")

    def read_only(file: Path, mode: str = "r", *_: object, **__: object) -> io.FileIO:
        if mode != "rb":
            raise OSError("read-only")
        return io.FileIO(file)

    with monkeypatch.context() as no_write:
        no_write.setattr(Path, "open", read_only)
        with monkeypatch.context() as no_unlink:
            no_unlink.setattr(Path, "unlink", fail)
            tracker.on_message(beat(1.0, 128))  # Nothing works, and nothing is raised.
            view = tracker.view(1.0, UTC)
            assert view.state is ARMED
            assert view.last_known.store_error
            assert store.load().state is DISARMED  # the documented gap
        tracker.on_message(beat(2.0, 128))
        assert not path.exists()
        # The marker from the first save keeps a removed file from reading as "never seen".
        assert store.load() == UNTRUSTED

    tracker.on_message(beat(3.0, 128))
    assert store.load() == LastKnown(ARMED, UTC + 3.0)
    assert not tracker.view(3.0, UTC).last_known.store_error


def test_clock_stepped_back_gives_no_age(cfg: MavlinkConfig, path: Path) -> None:
    LastKnownStore(path).save(DISARMED, UTC)
    tracker = ArmedTracker(cfg, store=LastKnownStore(path))
    assert tracker.view(0.0, UTC - 0.5).last_known_age_s == 0.0
    assert tracker.view(0.0, UTC - 3600.0).last_known_age_s is None


def test_first_save_creates_the_marker(path: Path) -> None:
    store = LastKnownStore(path)
    assert store.load() == LastKnown(UNKNOWN, None)  # a new directory: never seen
    assert not marker(path).exists()
    store.save(DISARMED, UTC)
    assert marker(path).is_file()
    store.save(ARMED, UTC + 1.0)
    assert marker(path).is_file()
    assert store.load() == LastKnown(ARMED, UTC + 1.0)


@pytest.mark.parametrize("state", [ARMED, DISARMED])
def test_removed_state_file_loads_as_armed(
    cfg: MavlinkConfig, path: Path, state: ArmedState
) -> None:
    LastKnownStore(path).save(state, UTC)
    path.unlink()
    assert LastKnownStore(path).load() == UNTRUSTED
    view = ArmedTracker(cfg, store=LastKnownStore(path)).view(0.0, UTC)
    assert view.state is UNKNOWN
    assert view.last_known == UNTRUSTED


def test_state_file_without_marker_still_loads(path: Path) -> None:
    LastKnownStore(path).save(DISARMED, UTC)
    marker(path).unlink()
    assert LastKnownStore(path).load() == LastKnown(DISARMED, UTC)
    path.unlink()
    assert LastKnownStore(path).load() == LastKnown(UNKNOWN, None)


def test_unchecked_marker_loads_as_armed(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def denied(*_: object, **__: object) -> os.stat_result:
        raise PermissionError

    monkeypatch.setattr(os, "lstat", denied)
    assert LastKnownStore(path).load() == UNTRUSTED


def test_failed_marker_creation_is_a_failed_save(
    cfg: MavlinkConfig, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object, **__: object) -> None:
        raise OSError("read-only")

    monkeypatch.setattr(Path, "touch", fail)
    store = LastKnownStore(path)
    with pytest.raises(OSError, match="read-only"):
        store.save(DISARMED, UTC)
    assert not path.exists()

    tracker = ArmedTracker(cfg, store=store)
    tracker.on_message(beat(1.0, 0))
    assert tracker.view(1.0, UTC).last_known == LastKnown(DISARMED, UTC + 1.0, store_error=True)
    tracker.on_message(beat(2.0, 128))
    assert tracker.view(2.0, UTC).last_known == LastKnown(ARMED, UTC + 2.0, store_error=True)
    # The failed ARMED save was followed by `invalidate`, which leaves an empty file.
    assert path.read_bytes() == b""
    assert store.load() == UNTRUSTED
