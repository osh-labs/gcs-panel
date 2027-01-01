"""Contract tests for the bench service (Ref F.4). S20 and S22 must also pass this file.

Tested against the simulator (`FakeAirUnit`) only.
"""

from __future__ import annotations

import dataclasses
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from gcspanel.airunit.conf import read_view
from gcspanel.airunit.ops import KEY_CHANNEL, KEY_POWER
from gcspanel.airunit.service import BenchService, bench_gate
from gcspanel.airunit.types import (
    Apply,
    Backup,
    BenchOp,
    BenchOutcome,
    BenchSnapshot,
    Connection,
    ReadFiles,
    RemoteOp,
    RemoteResult,
    Restore,
    SetKey,
    Transport,
)
from gcspanel.clock import FakeClock
from gcspanel.config import Config, load_config
from gcspanel.control.actionlog import ActionLog
from gcspanel.control.types import Permit
from gcspanel.mavlink.types import ArmedState, ArmedView, LastKnown
from gcspanel.monitor import LinkSnapshot, PlotData, StreamView
from gcspanel.sim.airunit import FakeAirUnit
from gcspanel.wfb.model import AntennaEntry, AntennaView

A = ArmedState
SECRET_TEXTS = ("127.0.0.2", "SYNTHETIC", "/etc", "wfb.conf", "link_id")


def view(
    state: ArmedState, last: ArmedState = A.UNKNOWN, *, store_error: bool = False
) -> ArmedView:
    t_utc = None if last is A.UNKNOWN else 1_799_999_000.0
    age = None if last is A.UNKNOWN else 1000.0
    hb = 0.5 if state is not A.UNKNOWN else None
    return ArmedView(state, hb, LastKnown(last, t_utc, store_error), age)


DISARMED = view(A.DISARMED, A.DISARMED)
ARMED = view(A.ARMED, A.ARMED)
NO_HB = view(A.UNKNOWN, A.DISARMED)


def link(
    state: str = "OK", freq: int | None = 5825, rssi: int | None = -60, t_mono: float = 1000.0
) -> LinkSnapshot:
    entry = AntennaEntry(0, freq, 1, 20, 100, rssi, rssi, rssi, 20, 25, 30)
    best = AntennaView(0, 0, 0, entry)
    stream = StreamView("video rx", "rx", state, 0.5, None, None, None, (best,), best)
    return LinkSnapshot(
        seq=1,
        t_mono=t_mono,
        t_utc=1_800_000_000.0,
        connected=state != "DISCONNECTED",
        primary_id="video rx",
        primary=stream,
        streams=(stream,),
        wfb_version=None,
        channel=None,
        region=None,
        freq_mhz=freq,
        bw_mhz=20,
        mcs=1,
        channel_mismatch=False,
        interval_s=1.0,
        interval_assumed=False,
        last_record_age_s=0.5,
        markers=(),
        plots=PlotData(60.0, 0, {}, {}, ()),
        recording=False,
        rec_elapsed_s=None,
        rec_file=None,
        parse_errors=0,
    )


LINK = link()
NO_LINK = link(state="DISCONNECTED", freq=None, rssi=None)


@pytest.fixture
def defaults(tmp_path: Path) -> Config:
    conf = tmp_path / "conf"
    conf.mkdir()
    base = load_config(env={"XDG_CONFIG_HOME": str(conf)}, cwd=conf).config
    air = dataclasses.replace(base.air_unit, power_allowlist=(5, 10), host="127.0.0.2")
    return dataclasses.replace(base, air_unit=air)


def stamp(cfg: Config, **air: Any) -> Config:
    validation = dataclasses.replace(cfg.validation, air_unit="stage4:2026-12-01")
    return dataclasses.replace(
        cfg, validation=validation, air_unit=dataclasses.replace(cfg.air_unit, **air)
    )


@pytest.fixture
def cfg(defaults: Config) -> Config:
    return stamp(defaults)


class Bench:
    def __init__(
        self,
        cfg: Config,
        tmp_path: Path,
        *,
        clock: FakeClock | None = None,
        fake: FakeAirUnit | None = None,
        transport: Transport | None | str = "fake",
        log_dir: Path | None = None,
        demo: bool = False,
        threaded: bool = False,
    ) -> None:
        self.clock = clock or FakeClock()
        self.fake = fake if fake is not None else FakeAirUnit(clock=self.clock)
        self.log = ActionLog(log_dir or tmp_path / "data", clock=self.clock)
        chosen = self.fake if transport == "fake" else transport
        assert not isinstance(chosen, str)
        self.service = BenchService(
            cfg,
            clock=self.clock,
            transport=chosen,
            log=self.log,
            sleep=self.clock.advance,
            demo=demo,
            threaded=threaded,
        )

    def run(
        self,
        op: BenchOp,
        value: int | None = None,
        armed: ArmedView = DISARMED,
        lk: LinkSnapshot = LINK,
        *,
        settle: bool = True,
    ) -> BenchSnapshot:
        """Request and run `op`. With `settle`, one more tick follows with `lk` observed
        0.5 s later, because the ground link step counts only a link newer than its start.
        """
        self.service.set_props_off(True)
        self.service.request(op, value, armed)
        snap = self.service.tick(armed, lk)
        if settle:
            snap = self.settle(lk, armed)
        return snap

    def settle(self, lk: LinkSnapshot, armed: ArmedView = DISARMED) -> BenchSnapshot:
        self.clock.advance(0.5)
        fresh = dataclasses.replace(lk, t_mono=self.clock.monotonic())
        return self.service.tick(armed, fresh)

    def lines(self) -> list[dict[str, object]]:
        if not self.log.path.exists():
            return []
        return [json.loads(line) for line in self.log.path.read_text().splitlines()]


type Make = Callable[..., Bench]


@pytest.fixture
def make(cfg: Config, tmp_path: Path) -> Make:
    def build(config: Config | None = None, **kwargs: object) -> Bench:
        return Bench(config or cfg, tmp_path, **kwargs)  # type: ignore[arg-type]

    return build


def last(snap: BenchSnapshot) -> tuple[BenchOutcome, str]:
    assert snap.last is not None
    return snap.last.outcome, snap.last.detail


class Hooked:
    """A transport that calls `hook` once, after the first operation of type `after`."""

    def __init__(self, fake: FakeAirUnit, after: type, hook: Callable[[], object]) -> None:
        self.fake, self.after, self.hook, self.done = fake, after, hook, False

    def run(self, op: RemoteOp) -> RemoteResult:
        result = self.fake.run(op)
        if isinstance(op, self.after) and not self.done:
            self.done = True
            self.hook()
        return result


# ----- lock ------------------------------------------------------------------------------


def test_tracked_defaults_refuse_everything(defaults: Config, make: Make) -> None:
    b = make(defaults)
    b.service.set_props_off(True)
    for op, value in ((BenchOp.READ, None), (BenchOp.SET_CHANNEL, 165), (BenchOp.RESTORE, None)):
        b.service.request(op, value, DISARMED)
        snap = b.service.tick(DISARMED, LINK)
        assert last(snap)[0] is BenchOutcome.REFUSED
        assert "locked" in last(snap)[1]
    b.service.set_active(True)
    snap = b.service.tick(DISARMED, LINK)
    assert b.fake.ops == []
    assert snap.locked is True


def test_stage4_stamp_and_demo_pass_the_lock(defaults: Config, cfg: Config, make: Make) -> None:
    b = make(cfg)
    assert last(b.run(BenchOp.READ))[0] is BenchOutcome.CONFIRMED
    assert b.fake.ops == [ReadFiles()]
    d = make(defaults, demo=True)
    snap = d.run(BenchOp.READ)
    assert last(snap)[0] is BenchOutcome.CONFIRMED
    assert snap.locked is False and snap.demo is True


# ----- bench gate ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("armed", "permit", "start"),
    [
        (None, Permit.BLOCKED, "telemetry is off"),
        (view(A.ARMED, A.ARMED), Permit.BLOCKED, "vehicle is ARMED"),
        (view(A.DISARMED, A.DISARMED), Permit.ALLOWED, "vehicle is DISARMED"),
        (view(A.UNKNOWN, A.ARMED), Permit.BLOCKED, "last known state is ARMED"),
        (view(A.UNKNOWN, A.DISARMED), Permit.ALLOWED, "no heartbeat"),
        (view(A.UNKNOWN, A.UNKNOWN), Permit.ALLOWED, "no heartbeat"),
    ],
)
def test_gate_rows(armed: ArmedView | None, permit: Permit, start: str) -> None:
    decision = bench_gate(armed)
    assert decision.permit is permit
    assert decision.reason.startswith(start)


def test_gate_texts_and_precedence() -> None:
    assert "enable telemetry to use the bench page" in bench_gate(None).reason
    row4 = bench_gate(view(A.UNKNOWN, A.ARMED)).reason
    assert "a DISARMED heartbeat unblocks the bench page" in row4 and "min ago" in row4
    # State ARMED is row 2 whatever the last known state is.
    for known in A:
        assert bench_gate(view(A.ARMED, known)).reason.startswith("vehicle is ARMED")
    # State DISARMED is row 3, also after a last known ARMED state.
    assert bench_gate(view(A.DISARMED, A.ARMED)).permit is Permit.ALLOWED
    # A stored state that cannot be trusted loads as ARMED with store_error: row 4.
    untrusted = bench_gate(view(A.UNKNOWN, A.ARMED, store_error=True))
    assert untrusted.permit is Permit.BLOCKED
    assert untrusted.reason.startswith("last known state is ARMED")
    # store_error with a last known DISARMED state is row 5.
    row5 = bench_gate(view(A.UNKNOWN, A.DISARMED, store_error=True))
    assert row5.permit is Permit.ALLOWED and row5.reason.startswith("no heartbeat")


def test_gate_never_allows_armed_or_none() -> None:
    assert bench_gate(None).permit is Permit.BLOCKED
    for known in A:
        for error in (False, True):
            assert bench_gate(view(A.ARMED, known, store_error=error)).permit is Permit.BLOCKED
    for error in (False, True):
        assert bench_gate(view(A.UNKNOWN, A.ARMED, store_error=error)).permit is Permit.BLOCKED
    for state in A:
        for known in A:
            assert bench_gate(view(state, known)).permit is not Permit.OVERRIDE


@pytest.mark.parametrize("blocked", [None, ARMED, view(A.UNKNOWN, A.ARMED)])
def test_blocked_view_refuses_every_operation(make: Make, blocked: ArmedView | None) -> None:
    b = make()
    for op, value in (
        (BenchOp.READ, None),
        (BenchOp.SET_CHANNEL, 165),
        (BenchOp.SET_POWER, 5),
        (BenchOp.RESTORE, None),
    ):
        b.service.set_props_off(True)
        b.service.request(op, value, blocked)
        snap = b.service.tick(blocked, LINK)
        assert last(snap) == (BenchOutcome.REFUSED, bench_gate(blocked).reason)
        assert snap.props_off is False
        assert snap.gate.permit is Permit.BLOCKED
    assert b.fake.ops == []


# ----- gates 1 and 3 to 8 ----------------------------------------------------------------


def test_gate1_expired_command(make: Make) -> None:
    b = make()
    b.service.request(BenchOp.READ, None, DISARMED, age_s=2.5)
    assert last(b.service.tick(DISARMED, LINK)) == (BenchOutcome.REFUSED, "command expired")
    assert b.fake.ops == []


def test_gate3_no_transport(make: Make) -> None:
    b = make(transport=None)
    snap = b.run(BenchOp.READ)
    assert last(snap) == (BenchOutcome.REFUSED, "air unit is not configured")
    assert snap.configured is False and snap.connection is Connection.NOT_CONFIGURED


def test_gate4_bench_gate(make: Make) -> None:
    b = make()
    snap = b.run(BenchOp.READ, armed=ARMED)
    assert last(snap) == (BenchOutcome.REFUSED, "vehicle is ARMED")
    assert b.fake.ops == []


def test_gate5_one_operation_at_a_time(make: Make) -> None:
    b = make()
    b.service.set_props_off(True)
    b.service.request(BenchOp.READ, None, DISARMED)
    b.service.request(BenchOp.SET_CHANNEL, 165, DISARMED)
    assert b.service.tick(DISARMED, LINK).last is not None
    assert b.fake.ops == [ReadFiles()]
    refused = [x for x in b.lines() if x["kind"] == "refused"]
    assert refused[0]["reason"] == "an air unit operation is running"


def test_gate6_props_off_needed_except_for_read(make: Make) -> None:
    b = make()
    b.service.request(BenchOp.SET_CHANNEL, 165, DISARMED)
    snap = b.service.tick(DISARMED, LINK)
    assert last(snap) == (BenchOutcome.REFUSED, "confirm that the propellers are off")
    assert b.fake.ops == []
    b.service.request(BenchOp.READ, None, DISARMED)
    assert last(b.service.tick(DISARMED, LINK))[0] is BenchOutcome.CONFIRMED


def test_gate7_value_outside_allowlist(make: Make, cfg: Config) -> None:
    b = make()
    assert last(b.run(BenchOp.SET_CHANNEL, 161))[0] is BenchOutcome.REFUSED
    assert last(b.run(BenchOp.SET_POWER, 20))[0] is BenchOutcome.REFUSED
    assert last(b.run(BenchOp.SET_CHANNEL, None))[0] is BenchOutcome.REFUSED
    empty = make(stamp(cfg, power_allowlist=()))
    outcome, detail = last(empty.run(BenchOp.SET_POWER, 5))
    assert outcome is BenchOutcome.REFUSED and "no power index is allowed" in detail
    assert b.fake.ops == [] and empty.fake.ops == []


def test_gate8_intent_must_be_written(make: Make, tmp_path: Path) -> None:
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("")
    b = make(log_dir=blocker)
    snap = b.run(BenchOp.SET_CHANNEL, 165)
    assert last(snap) == (BenchOutcome.REFUSED, "the action log cannot be written")
    assert b.fake.ops == [] and snap.log_ok is False


# ----- set channel and set power ---------------------------------------------------------


def test_set_channel_sequence_and_confirmed(make: Make) -> None:
    b = make()
    snap = b.run(BenchOp.SET_CHANNEL, 165)
    assert b.fake.ops[:5] == [ReadFiles(), Backup(), SetKey(KEY_CHANNEL, 165), ReadFiles(), Apply()]
    assert b.fake.ops[5:] == [ReadFiles()] * 3  # two reads while down, then the restart shows
    assert last(snap)[0] is BenchOutcome.CONFIRMED
    assert snap.last is not None and snap.last.file_value == 165
    assert "5825 MHz" in snap.last.ground_note
    assert [s.state for s in snap.last.steps] == ["done"] * 8
    assert snap.busy is None and b.fake.radio_channel == 165


def test_set_channel_other_frequency_not_confirmed(make: Make) -> None:
    snap = make().run(BenchOp.SET_CHANNEL, 165, lk=link(freq=5660))
    assert last(snap)[0] is BenchOutcome.NOT_CONFIRMED


def test_set_channel_no_link_is_file_only(make: Make, cfg: Config) -> None:
    b = make()
    snap = b.run(BenchOp.SET_CHANNEL, 165, lk=NO_LINK, settle=False)
    assert snap.last is not None and snap.last.outcome is BenchOutcome.RUNNING
    assert snap.busy is BenchOp.SET_CHANNEL
    b.clock.advance(cfg.air_unit.link_wait_s - 1)
    assert b.service.tick(DISARMED, NO_LINK).busy is BenchOp.SET_CHANNEL
    b.clock.advance(1)
    snap = b.service.tick(DISARMED, NO_LINK)
    assert last(snap)[0] is BenchOutcome.FILE_ONLY and snap.busy is None


def test_set_power_confirmed_with_rssi_note(make: Make) -> None:
    b = make()
    b.service.tick(DISARMED, link(rssi=-61))
    snap = b.run(BenchOp.SET_POWER, 5, lk=link(rssi=-54))
    assert last(snap)[0] is BenchOutcome.CONFIRMED
    assert snap.last is not None
    note = snap.last.ground_note
    assert "-61 dBm" in note and "-54 dBm" in note and "not proof" in note
    assert b.fake.radio_power_index == 5


def test_set_power_no_link_is_file_only(make: Make, cfg: Config) -> None:
    b = make()
    b.run(BenchOp.SET_POWER, 5, lk=NO_LINK, settle=False)
    b.clock.advance(cfg.air_unit.link_wait_s)
    assert last(b.service.tick(DISARMED, NO_LINK))[0] is BenchOutcome.FILE_ONLY


@pytest.mark.parametrize(
    ("lk", "outcome"), [(LINK, BenchOutcome.CONFIRMED), (NO_LINK, BenchOutcome.FILE_ONLY)]
)
def test_already_set(make: Make, cfg: Config, lk: LinkSnapshot, outcome: BenchOutcome) -> None:
    clock = FakeClock()
    b = make(clock=clock, fake=FakeAirUnit(clock=clock, channel=165))
    b.run(BenchOp.SET_CHANNEL, 165, lk=lk)
    b.clock.advance(cfg.air_unit.link_wait_s)
    snap = b.service.tick(DISARMED, lk)
    assert last(snap) == (outcome, "already set, nothing changed")
    assert b.fake.ops == [ReadFiles()]


# ----- gate during an operation ----------------------------------------------------------


def test_armed_after_first_read_fails_before_write(make: Make) -> None:
    clock = FakeClock()
    fake = FakeAirUnit(clock=clock)
    hooked = Hooked(fake, ReadFiles, lambda: None)
    b = make(clock=clock, fake=fake, transport=hooked)
    hooked.hook = lambda: b.service.tick(ARMED, LINK)
    snap = b.run(BenchOp.SET_CHANNEL, 165)
    outcome, detail = last(snap)
    assert outcome is BenchOutcome.FAILED
    assert "vehicle is ARMED" in detail and "the file was not changed" in detail
    assert fake.ops == [ReadFiles()]


def test_armed_after_write_fails_before_restart(make: Make) -> None:
    clock = FakeClock()
    fake = FakeAirUnit(clock=clock)
    hooked = Hooked(fake, SetKey, lambda: None)
    b = make(clock=clock, fake=fake, transport=hooked)
    hooked.hook = lambda: b.service.tick(ARMED, LINK)
    snap = b.run(BenchOp.SET_CHANNEL, 165)
    outcome, detail = last(snap)
    assert outcome is BenchOutcome.FAILED and "the file was already changed" in detail
    assert Apply() not in fake.ops
    assert fake.ops == [ReadFiles(), Backup(), SetKey(KEY_CHANNEL, 165), ReadFiles()]


# ----- failures --------------------------------------------------------------------------


def test_key_removed_fails_without_write(make: Make) -> None:
    b = make()
    b.fake.remove_key(KEY_CHANNEL)
    assert last(b.run(BenchOp.SET_CHANNEL, 165)) == (
        BenchOutcome.FAILED,
        "key not found in the file",
    )
    assert b.fake.ops == [ReadFiles()]


def test_write_ignored_fails_without_apply(make: Make) -> None:
    b = make()
    b.fake.write_ignored = True
    assert last(b.run(BenchOp.SET_CHANNEL, 165)) == (BenchOutcome.FAILED, "the file did not change")
    assert Apply() not in b.fake.ops


def test_restart_ignored_not_confirmed(make: Make) -> None:
    b = make()
    b.fake.restart_ignored = True
    assert last(b.run(BenchOp.SET_CHANNEL, 165)) == (
        BenchOutcome.NOT_CONFIRMED,
        "the air unit did not restart",
    )


def test_never_returns_no_readback(make: Make, cfg: Config) -> None:
    b = make()
    b.fake.never_returns = True
    start = b.clock.monotonic()
    snap = b.run(BenchOp.SET_CHANNEL, 165)
    assert last(snap)[0] is BenchOutcome.NO_READBACK
    assert b.clock.monotonic() - start >= cfg.air_unit.reboot_timeout_s
    assert snap.connection is Connection.UNREACHABLE


@pytest.mark.parametrize("conn", [c for c in Connection if c is not Connection.CONNECTED])
def test_connection_failure_at_first_read(make: Make, conn: Connection) -> None:
    b = make()
    b.fake.connection = conn
    snap = b.run(BenchOp.SET_CHANNEL, 165, settle=False)
    assert last(snap)[0] is BenchOutcome.FAILED
    assert snap.connection is conn and snap.connection_age_s == 0.0
    assert b.fake.ops == [ReadFiles()]


# ----- restore ---------------------------------------------------------------------------


def test_restore_without_backup_fails(make: Make) -> None:
    b = make()
    assert last(b.run(BenchOp.RESTORE)) == (BenchOutcome.FAILED, "no backup on the air unit")
    assert b.fake.ops == [ReadFiles()]


def test_restore_backup_outside_allowlist_fails(make: Make) -> None:
    b = make()
    b.fake.backup_text = b.fake.wfb_text  # channel 132, allowlist [165]
    outcome, detail = last(b.run(BenchOp.RESTORE))
    assert outcome is BenchOutcome.FAILED and "132" in detail and "allowlist" in detail
    assert Restore() not in b.fake.ops


def test_restore_within_allowlists(make: Make) -> None:
    clock = FakeClock()
    fake = FakeAirUnit(clock=clock, channel=165, power_index=5)
    fake.backup_text = fake.wfb_text
    fake.wfb_text = fake.wfb_text.replace(f"{KEY_POWER}=5", f"{KEY_POWER}=10")
    b = make(clock=clock, fake=fake)
    snap = b.run(BenchOp.RESTORE)
    assert fake.ops[:4] == [ReadFiles(), Restore(), ReadFiles(), Apply()]
    assert set(fake.ops[4:]) == {ReadFiles()}
    assert last(snap)[0] is BenchOutcome.CONFIRMED
    assert fake.radio_power_index == 5


# ----- log -------------------------------------------------------------------------------


def test_intent_on_disk_before_first_change(make: Make) -> None:
    seen: list[list[str]] = []
    clock = FakeClock()
    fake = FakeAirUnit(clock=clock)
    hooked = Hooked(fake, ReadFiles, lambda: None)
    b = make(clock=clock, fake=fake, transport=hooked)
    hooked.hook = lambda: seen.append([str(x["kind"]) for x in b.lines()])
    b.run(BenchOp.SET_CHANNEL, 165)
    assert seen == [["bench_intent"]]
    kinds = [x["kind"] for x in b.lines()]
    assert kinds[0] == "bench_intent" and kinds[-1] == "bench_result"
    assert kinds.count("bench_step") >= 8
    intent = b.lines()[0]
    assert intent["key"] == KEY_CHANNEL and intent["value"] == 165
    assert intent["armed"] == "DISARMED" and intent["override"] is False


def test_no_secret_in_log_or_snapshot(make: Make, tmp_path: Path) -> None:
    b = make()
    b.fake.backup_text = b.fake.wfb_text
    snaps = [b.run(BenchOp.SET_CHANNEL, 165), b.run(BenchOp.RESTORE), b.run(BenchOp.READ)]
    b.fake.connection = Connection.HOST_KEY
    snaps.append(b.run(BenchOp.READ))
    text = b.log.path.read_text()
    for snap in snaps:
        shown = repr(snap)
        for secret in (*SECRET_TEXTS, str(tmp_path)):
            assert secret not in text
            assert secret not in shown


# ----- display ---------------------------------------------------------------------------


def test_display_files_stale_and_single_read(make: Make, cfg: Config) -> None:
    b = make()
    b.service.set_active(True)
    snap = b.service.tick(DISARMED, LINK)
    assert b.fake.ops == [ReadFiles()]
    assert snap.files is not None and snap.files.channel == 132
    expected = read_view(b.fake.run(ReadFiles()).stdout, cfg.air_unit, clock=b.clock)
    assert snap.files == expected
    assert dict(snap.files.wfb) == {KEY_CHANNEL: "132", KEY_POWER: "58"}
    assert snap.files_age_s == 0.0 and snap.files_stale is False
    b.clock.advance(cfg.controls.stale_after_s)
    assert b.service.tick(DISARMED, LINK).files_stale is False
    b.clock.advance(0.1)
    assert b.service.tick(DISARMED, LINK).files_stale is True
    b.service.set_active(True)
    for _ in range(3):
        b.clock.advance(10)
        b.service.tick(DISARMED, LINK)
    assert b.fake.ops == [ReadFiles(), ReadFiles()]  # the second one is this test's own read


# ----- threaded --------------------------------------------------------------------------


class Slow:
    def __init__(self, fake: FakeAirUnit) -> None:
        self.fake = fake

    def run(self, op: RemoteOp) -> RemoteResult:
        time.sleep(0.15)
        return self.fake.run(op)


def test_threaded_tick_does_not_block(make: Make) -> None:
    fake = FakeAirUnit(clock=FakeClock())
    b = make(fake=fake, transport=Slow(fake), threaded=True)
    b.service.request(BenchOp.READ, None, DISARMED)
    start = time.perf_counter()
    snap = b.service.tick(DISARMED, LINK)
    assert time.perf_counter() - start < 0.05
    assert snap.busy is BenchOp.READ
    b.service.close()
    snap = b.service.tick(DISARMED, LINK)
    assert last(snap)[0] is BenchOutcome.CONFIRMED and snap.busy is None


# ----- review fixes: stale links, stale gates, and the stored gate -----------------------


def test_link_from_before_the_restart_never_confirms(make: Make, cfg: Config) -> None:
    b = make()
    before = link(t_mono=b.clock.monotonic())  # receiving on 5825 MHz, taken before Apply
    snap = b.run(BenchOp.SET_CHANNEL, 165, lk=before, settle=False)
    assert snap.busy is BenchOp.SET_CHANNEL  # one tick is not enough with threaded=False
    assert b.service.tick(DISARMED, before).busy is BenchOp.SET_CHANNEL
    # A link stamped exactly at the start of the ground step is not later: it does not count.
    same = link(t_mono=b.clock.monotonic())
    assert b.service.tick(DISARMED, same).busy is BenchOp.SET_CHANNEL
    b.clock.advance(cfg.air_unit.link_wait_s)
    snap = b.service.tick(DISARMED, before)
    assert last(snap)[0] is BenchOutcome.FILE_ONLY


def test_already_set_needs_a_link_after_the_step_began(make: Make) -> None:
    clock = FakeClock()
    b = make(clock=clock, fake=FakeAirUnit(clock=clock, channel=165))
    snap = b.run(BenchOp.SET_CHANNEL, 165, lk=link(t_mono=clock.monotonic()), settle=False)
    assert snap.busy is BenchOp.SET_CHANNEL
    snap = b.settle(LINK)
    assert last(snap) == (BenchOutcome.CONFIRMED, "already set, nothing changed")


def test_old_gate_blocks_the_worker(make: Make, cfg: Config) -> None:
    clock = FakeClock()
    fake = FakeAirUnit(clock=clock)
    hooked = Hooked(fake, ReadFiles, lambda: clock.advance(cfg.controls.stale_after_s + 0.1))
    b = make(clock=clock, fake=fake, transport=hooked)
    snap = b.run(BenchOp.SET_CHANNEL, 165, settle=False)
    outcome, detail = last(snap)
    assert outcome is BenchOutcome.FAILED
    assert "not current" in detail and "the file was not changed" in detail
    assert fake.ops == [ReadFiles()]


def test_request_keeps_a_stored_blocked_gate(make: Make) -> None:
    b = make()
    b.service.tick(ARMED, LINK)
    b.service.set_props_off(True)
    b.service.request(BenchOp.READ, None, DISARMED)  # an older view than the tick's
    assert last(b.service.tick(ARMED, LINK)) == (BenchOutcome.REFUSED, "vehicle is ARMED")
    # The refused request did not store ALLOWED: the next request is refused as well.
    b.service.request(BenchOp.READ, None, DISARMED)
    assert last(b.service.tick(ARMED, LINK)) == (BenchOutcome.REFUSED, "vehicle is ARMED")
    assert b.fake.ops == []
    # A newer DISARMED view from tick lets the request through.
    b.service.tick(DISARMED, LINK)
    b.service.request(BenchOp.READ, None, DISARMED)
    assert last(b.service.tick(DISARMED, LINK))[0] is BenchOutcome.CONFIRMED


def test_close_closes_the_action_log(make: Make) -> None:
    b = make()
    closes: list[bool] = []
    real_close = b.log.close

    def counting_close() -> None:
        closes.append(True)
        real_close()

    b.log.close = counting_close  # type: ignore[method-assign]
    assert last(b.run(BenchOp.READ))[0] is BenchOutcome.CONFIRMED
    b.service.close()
    assert closes == [True]
