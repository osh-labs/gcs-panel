"""The bench service: lock, bench gate, log, and read-back for every air unit operation (Ref F.4).

This is the one place that applies these rules to an air unit operation (F-402, F-404, F-406,
F-408). A request passes eight gates in order, and a changing operation has its `bench_intent`
line on disk before the first remote step. One worker thread runs the remote steps and reports
through a queue, so `tick` never blocks. The gate is checked again while an operation runs.

Text returned or logged here never holds an address, a host name, a path, or file contents. Log
lines carry the key name and numbers only. Tested against the simulator only.
"""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from gcspanel.airunit.conf import read_view
from gcspanel.airunit.ops import KEY_CHANNEL, KEY_POWER, check_op
from gcspanel.airunit.types import (
    AirFiles,
    Apply,
    Backup,
    BenchOp,
    BenchOutcome,
    BenchResult,
    BenchSnapshot,
    Connection,
    JobStep,
    ReadFiles,
    RemoteOp,
    RemoteResult,
    Restore,
    SetKey,
    Transport,
)
from gcspanel.clock import Clock
from gcspanel.config import Config, is_locked, validation_status
from gcspanel.control.actionlog import ActionLog
from gcspanel.control.interlock import last_known_text
from gcspanel.control.types import Decision, Permit
from gcspanel.mavlink.types import ArmedState, ArmedView
from gcspanel.monitor import LinkSnapshot
from gcspanel.wfb.model import channel_to_freq_mhz

RECEIVING_STATES = frozenset({"OK", "FEC ACTIVE", "LOSS"})

_SET_STEPS = (
    "read",
    "backup",
    "write",
    "check file",
    "restart",
    "wait",
    "check file again",
    "ground link",
)
_RESTORE_STEPS = (
    "read",
    "restore",
    "check file",
    "restart",
    "wait",
    "check file again",
    "ground link",
)
_STEPS: dict[BenchOp, tuple[str, ...]] = {
    BenchOp.READ: ("read",),
    BenchOp.SET_POWER: _SET_STEPS,
    BenchOp.SET_CHANNEL: _SET_STEPS,
    BenchOp.RESTORE: _RESTORE_STEPS,
}
_KEYS = {BenchOp.SET_CHANNEL: KEY_CHANNEL, BenchOp.SET_POWER: KEY_POWER}

type StepState = Literal["pending", "running", "done", "failed", "skipped"]


def bench_gate(armed: ArmedView | None) -> Decision:
    """The bench gate (O12), first match wins. Never OVERRIDE ONLY: the bench has no override."""
    if armed is None:
        return Decision(Permit.BLOCKED, "telemetry is off; enable telemetry to use the bench page")
    if armed.state is ArmedState.ARMED:
        return Decision(Permit.BLOCKED, "vehicle is ARMED")
    if armed.state is ArmedState.DISARMED:
        return Decision(Permit.ALLOWED, "vehicle is DISARMED")
    last = armed.last_known
    if last.state is ArmedState.ARMED:
        trust = "; the stored state cannot be trusted" if last.store_error else ""
        return Decision(
            Permit.BLOCKED,
            f"last known state is ARMED ({last_known_text(armed)}){trust}; "
            "a DISARMED heartbeat unblocks the bench page",
        )
    return Decision(Permit.ALLOWED, f"no heartbeat ({last_known_text(armed)})")


@dataclass
class _Job:
    number: int
    op: BenchOp
    value: int | None
    started_utc: float
    rssi_before: int | None
    steps: list[JobStep] = field(default_factory=list)
    file_value: int | None = None
    ground_start: float | None = None  # monotonic time the ground link step began
    apply_mono: float | None = None  # monotonic time Apply was sent; None when not sent
    ground_detail: str = ""


class _Stop(Exception):
    """Ends the worker with an outcome."""

    def __init__(self, outcome: BenchOutcome, detail: str) -> None:
        super().__init__(detail)
        self.outcome = outcome
        self.detail = detail


def _best_rssi(link: LinkSnapshot | None) -> int | None:
    if link is None or link.primary is None or link.primary.best is None:
        return None
    return link.primary.best.entry.rssi_avg


def _dbm(value: int | None) -> str:
    return "no value" if value is None else f"{value} dBm"


class BenchService:
    def __init__(
        self,
        cfg: Config,
        *,
        clock: Clock,
        transport: Transport | None,
        log: ActionLog,
        sleep: Callable[[float], None] = time.sleep,
        demo: bool = False,
        threaded: bool = True,
    ) -> None:
        self._cfg = cfg
        self._air = cfg.air_unit
        self._clock = clock
        self._transport = transport
        self._log = log
        self._sleep = sleep
        self._demo = demo
        self._threaded = threaded
        self._events: queue.Queue[tuple[object, ...]] = queue.Queue()
        self._gate_lock = threading.Lock()
        self._log_lock = threading.Lock()
        # The newest gate from `tick`, with the monotonic time it was computed. `None` until a
        # tick or a request has computed one. The worker treats an old gate as BLOCKED.
        self._gate: Decision | None = None
        self._gate_mono = 0.0
        self._props_off = False
        self._active = False
        self._want_read = False
        self._number = 0
        self._job: _Job | None = None
        self._pending: _Job | None = None  # threaded=False: the job that the next tick runs
        self._running_inline = False
        self._worker: threading.Thread | None = None
        self._last: BenchResult | None = None
        self._files: AirFiles | None = None
        self._connection = (
            Connection.NOT_CONFIGURED if transport is None else Connection.UNREACHABLE
        )
        self._connection_mono: float | None = None
        self._link: LinkSnapshot | None = None
        self._closed = threading.Event()

    # ----- inputs -------------------------------------------------------------------------

    def set_active(self, active: bool) -> None:
        """Becoming active asks for one READ at the next tick. There is no polling (O14)."""
        if active and not self._active:
            self._want_read = True
        if not active:
            self._want_read = False
        self._active = active

    def set_props_off(self, value: bool) -> None:
        self._props_off = value

    def request(
        self, op: BenchOp, value: int | None, armed: ArmedView | None, *, age_s: float = 0.0
    ) -> None:
        self._number += 1
        number = self._number
        reason = self._refusal(op, value, armed, age_s)
        if reason is None and op is not BenchOp.READ:
            wrote = self._write("bench_intent", **self._fields(number, op, value, armed))
            if not wrote:
                reason = "the action log cannot be written"
        if reason is not None:
            self._write("refused", **self._fields(number, op, value, armed), reason=reason)
            now = self._clock.utc()
            self._last = BenchResult(
                number, op, value, BenchOutcome.REFUSED, reason, (), now, now, None, ""
            )
            return
        with self._gate_lock:
            if self._gate is None:
                # No tick has stored a gate yet. This request's gate passed; it never
                # replaces a gate from tick, so it cannot turn a stored BLOCKED into ALLOWED.
                self._gate, self._gate_mono = bench_gate(armed), self._clock.monotonic()
        self._start(number, op, value)

    def tick(self, armed: ArmedView | None, link: LinkSnapshot) -> BenchSnapshot:
        """Update the gate, collect worker reports, and build the snapshot. Never blocks
        with `threaded=True`. With `threaded=False` a pending job runs here (tests only).
        """
        gate = bench_gate(armed)
        with self._gate_lock:
            self._gate, self._gate_mono = gate, self._clock.monotonic()
        if gate.permit is not Permit.ALLOWED:
            self._props_off = False
        self._link = link
        if self._want_read:
            self._want_read = False
            if self._gates_2_to_5(armed) is None:
                self._number += 1
                self._start(self._number, BenchOp.READ, None)
        if self._pending is not None and not self._running_inline:
            job, self._pending = self._pending, None
            self._running_inline = True
            try:
                self._work(job)
            finally:
                self._running_inline = False
        self._drain()
        self._ground(link)
        return self._snapshot(gate)

    def close(self) -> None:
        self._closed.set()
        worker = self._worker
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=1.0)
        self._log.close()

    # ----- gates --------------------------------------------------------------------------

    def _gates_2_to_5(self, armed: ArmedView | None) -> str | None:
        if is_locked(self._cfg, "air_unit") and not self._demo:
            return "the air unit operations are locked until hardware validation (stage 4)"
        if self._transport is None:
            return "air unit is not configured"
        gate = bench_gate(armed)
        with self._gate_lock:
            stored = self._gate
        if gate.permit is Permit.ALLOWED and stored is not None:
            if stored.permit is not Permit.ALLOWED:
                gate = stored  # the newest view from tick is BLOCKED
        if gate.permit is not Permit.ALLOWED:
            self._props_off = False
            return gate.reason
        if self._job is not None or self._pending is not None:
            return "an air unit operation is running"
        return None

    def _refusal(
        self, op: BenchOp, value: int | None, armed: ArmedView | None, age_s: float
    ) -> str | None:
        if age_s > self._cfg.controls.command_max_age_s:
            return "command expired"
        reason = self._gates_2_to_5(armed)
        if reason is not None:
            return reason
        if op is not BenchOp.READ and not self._props_off:
            return "confirm that the propellers are off"
        key = _KEYS.get(op)
        if key is not None:
            if value is None:
                return "a value is needed"
            return check_op(SetKey(key, value), self._air)
        return None

    # ----- job control --------------------------------------------------------------------

    def _start(self, number: int, op: BenchOp, value: int | None) -> None:
        job = _Job(number, op, value, self._clock.utc(), _best_rssi(self._link))
        job.steps = [JobStep(name, "pending", "") for name in _STEPS[op]]
        self._job = job
        self._last = self._result(job, BenchOutcome.RUNNING, "", None)
        if self._threaded:
            self._worker = threading.Thread(
                target=self._work, args=(job,), name="gcspanel-bench", daemon=True
            )
            self._worker.start()
        else:
            self._pending = job

    def _drain(self) -> None:
        job = self._job
        while True:
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                break
            kind = event[0]
            if kind == "files":
                files = event[1]
                assert isinstance(files, AirFiles)
                self._files = files
            elif kind == "conn":
                conn, mono = event[1], event[2]
                assert isinstance(conn, Connection) and isinstance(mono, int | float)
                self._connection, self._connection_mono = conn, float(mono)
            elif job is None:
                continue
            elif kind == "step":
                index, state, detail = event[1], event[2], event[3]
                assert isinstance(index, int) and isinstance(detail, str)
                job.steps[index] = JobStep(job.steps[index].name, state, detail)  # type: ignore[arg-type]
            elif kind == "file_value":
                fv = event[1]
                job.file_value = fv if isinstance(fv, int) else None
            elif kind == "ground":
                # The step event before this one marked the ground link step as running.
                start, applied = event[1], event[2]
                assert isinstance(start, int | float)
                job.ground_start = float(start)
                job.apply_mono = float(applied) if isinstance(applied, int | float) else None
            elif kind == "end":
                outcome, detail = event[1], event[2]
                assert isinstance(outcome, BenchOutcome) and isinstance(detail, str)
                self._finish(job, outcome, detail)
                job = None
        if job is not None and self._job is job:
            self._last = self._result(job, BenchOutcome.RUNNING, "", None)

    def _finish(self, job: _Job, outcome: BenchOutcome, detail: str) -> None:
        job.steps = [
            JobStep(s.name, "skipped", s.detail) if s.state == "pending" else s for s in job.steps
        ]
        finished = self._clock.utc()
        result = self._result(job, outcome, detail, finished)
        if job.op is not BenchOp.READ:
            self._write(
                "bench_result",
                number=job.number,
                action=job.op.value,
                key=_KEYS.get(job.op),
                value=job.value,
                outcome=outcome.value,
                detail=detail,
                file_value=job.file_value,
                demo=self._demo,
            )
        self._last = result
        self._job = None

    def _result(
        self, job: _Job, outcome: BenchOutcome, detail: str, finished: float | None
    ) -> BenchResult:
        return BenchResult(
            job.number,
            job.op,
            job.value,
            outcome,
            detail,
            tuple(job.steps),
            job.started_utc,
            finished,
            job.file_value,
            job.ground_detail,
        )

    # ----- ground link (in tick) ----------------------------------------------------------

    def _ground(self, link: LinkSnapshot) -> None:
        job = self._job
        if job is None or job.ground_start is None:
            return
        index = len(job.steps) - 1
        primary = link.primary
        # Only a link observed after the ground step began, and so after Apply, counts. A
        # snapshot taken before the restart says nothing about the new setting. Equal times
        # do not count as later.
        after = link.t_mono > job.ground_start and (
            job.apply_mono is None or link.t_mono > job.apply_mono
        )
        receiving = after and primary is not None and primary.state in RECEIVING_STATES
        waited = self._clock.monotonic() - job.ground_start
        prefix = job.steps[index].detail
        if receiving:
            freq = link.freq_mhz
            if job.op is BenchOp.SET_CHANNEL:
                want = channel_to_freq_mhz(job.value) if job.value is not None else None
                if want is not None and freq == want:
                    note = f"the ground link receives on {want} MHz, the requested channel"
                    outcome = BenchOutcome.CONFIRMED
                else:
                    seen = "an unknown frequency" if freq is None else f"{freq} MHz"
                    wanted = "the requested frequency" if want is None else f"{want} MHz"
                    note = f"the ground link receives on {seen}, not on {wanted}"
                    outcome = BenchOutcome.NOT_CONFIRMED
            elif job.op is BenchOp.SET_POWER:
                note = (
                    f"the ground link receives; best RSSI before {_dbm(job.rssi_before)}, "
                    f"after {_dbm(_best_rssi(link))}; RSSI is information and not proof "
                    "of the power index"
                )
                outcome = BenchOutcome.CONFIRMED
            else:
                note = "the ground link receives"
                outcome = BenchOutcome.CONFIRMED
        elif waited >= self._air.link_wait_s:
            note = f"the ground link did not receive within {self._air.link_wait_s:g} s"
            outcome = BenchOutcome.FILE_ONLY
        else:
            return
        job.ground_detail = note
        step_state: StepState = "done" if outcome is BenchOutcome.CONFIRMED else "failed"
        job.steps[index] = JobStep("ground link", step_state, note)
        self._log_step(job, index, step_state, note)
        self._finish(job, outcome, prefix or note)

    # ----- worker -------------------------------------------------------------------------

    def _work(self, job: _Job) -> None:
        try:
            self._steps(job)
        except _Stop as stop:
            self._events.put(("end", stop.outcome, stop.detail))
        except Exception:  # noqa: BLE001 - the worker must always report an end
            self._events.put(("end", BenchOutcome.FAILED, "internal error in the bench service"))

    def _emit(self, job: _Job, index: int, state: StepState, detail: str = "") -> None:
        self._events.put(("step", index, state, detail))
        if job.op is not BenchOp.READ and state != "running":
            self._log_step(job, index, state, detail)

    def _log_step(self, job: _Job, index: int, state: str, detail: str) -> None:
        if job.op is BenchOp.READ:
            return
        self._write(
            "bench_step",
            number=job.number,
            action=job.op.value,
            step=_STEPS[job.op][index],
            state=state,
            detail=detail,
        )

    def _fail(self, job: _Job, index: int, detail: str, outcome: BenchOutcome) -> _Stop:
        self._emit(job, index, "failed", detail)
        return _Stop(outcome, detail)

    def _run(self, op: RemoteOp) -> RemoteResult:
        assert self._transport is not None
        result = self._transport.run(op)
        if not isinstance(op, Apply):
            self._events.put(("conn", result.connection, self._clock.monotonic()))
        return result

    def _read(self) -> tuple[Connection, AirFiles | None]:
        result = self._run(ReadFiles())
        if result.connection is not Connection.CONNECTED:
            return result.connection, None
        files = read_view(result.stdout, self._air, clock=self._clock)
        if files is not None:
            self._events.put(("files", files))
        return result.connection, files

    def _check_gate(self, job: _Job, index: int, changed: bool) -> None:
        with self._gate_lock:
            gate, gate_mono = self._gate, self._gate_mono
        if gate is None:
            gate = Decision(Permit.BLOCKED, "the vehicle state is not known")
        elif self._clock.monotonic() - gate_mono > self._cfg.controls.stale_after_s:
            gate = Decision(Permit.BLOCKED, "the vehicle state is not current")
        if gate.permit is not Permit.ALLOWED:
            state = "the file was already changed" if changed else "the file was not changed"
            raise self._fail(job, index, f"{gate.reason}; {state}", BenchOutcome.FAILED)

    def _values(self, job: _Job, files: AirFiles) -> tuple[int | None, ...]:
        if job.op is BenchOp.SET_CHANNEL:
            return (files.channel,)
        if job.op is BenchOp.SET_POWER:
            return (files.power_index,)
        return (files.channel, files.power_index)

    def _steps(self, job: _Job) -> None:
        op = job.op
        # 1 read
        self._emit(job, 0, "running")
        conn, files = self._read()
        if files is None:
            what = (
                f"the air unit did not answer ({conn.value})"
                if conn is not Connection.CONNECTED
                else "the air unit files could not be read completely"
            )
            raise self._fail(job, 0, what, BenchOutcome.FAILED)
        if op is BenchOp.READ:
            self._emit(job, 0, "done")
            raise _Stop(BenchOutcome.CONFIRMED, "the files were read")
        key = _KEYS.get(op)
        want: tuple[int | None, ...]
        if key is not None:
            current = files.channel if key == KEY_CHANNEL else files.power_index
            if current is None:
                raise self._fail(job, 0, "key not found in the file", BenchOutcome.FAILED)
            want = (job.value,)
            self._emit(job, 0, "done", f"{key} is {current}")
            if current == job.value:
                self._events.put(("file_value", current))
                for index in range(1, len(job.steps) - 1):
                    self._emit(job, index, "skipped", "already set")
                self._ground_next(job, "already set, nothing changed", None)
                return
        else:
            reason = self._restore_reason(files)
            if reason is not None:
                raise self._fail(job, 0, reason, BenchOutcome.FAILED)
            want = (files.backup_channel, files.backup_power_index)
            self._emit(job, 0, "done", f"backup {KEY_CHANNEL} {want[0]}, {KEY_POWER} {want[1]}")
        index = 1
        # 2 backup and 3 write, or 2 restore
        self._check_gate(job, index, changed=False)
        if key is not None:
            self._emit(job, index, "running")
            if not self._ok(self._run(Backup())):
                raise self._fail(job, index, "the backup failed", BenchOutcome.FAILED)
            self._emit(job, index, "done")
            index += 1
            self._check_gate(job, index, changed=False)
            self._emit(job, index, "running")
            assert job.value is not None
            if not self._ok(self._run(SetKey(key, job.value))):
                raise self._fail(job, index, "the write failed", BenchOutcome.FAILED)
            self._emit(job, index, "done", f"{key}={job.value}")
        else:
            self._emit(job, index, "running")
            if not self._ok(self._run(Restore())):
                raise self._fail(job, index, "the restore failed", BenchOutcome.FAILED)
            self._emit(job, index, "done")
        index += 1
        # check file
        self._emit(job, index, "running")
        _conn, after = self._read()
        if after is None or self._values(job, after) != want:
            detail = (
                "the file could not be read back" if after is None else "the file did not change"
            )
            raise self._fail(job, index, detail, BenchOutcome.FAILED)
        self._events.put(("file_value", self._values(job, after)[0] if key else None))
        self._emit(job, index, "done")
        index += 1
        # restart
        self._check_gate(job, index, changed=True)
        self._emit(job, index, "running")
        sent = self._clock.monotonic()
        applied = self._run(Apply())
        self._emit(job, index, "done", f"exit status {applied.exit_status}")
        index += 1
        # wait
        self._emit(job, index, "running")
        final = self._wait(job, index, sent)
        self._emit(job, index, "done")
        index += 1
        # check file again
        if self._values(job, final) != want:
            raise self._fail(
                job, index, "the file changed after the restart", BenchOutcome.NOT_CONFIRMED
            )
        self._events.put(("file_value", self._values(job, final)[0] if key else None))
        self._emit(job, index, "done")
        self._ground_next(job, "", sent)

    def _ground_next(self, job: _Job, detail: str, applied: float | None) -> None:
        index = len(job.steps) - 1
        self._events.put(("step", index, "running", detail))
        self._events.put(("ground", self._clock.monotonic(), applied))

    def _wait(self, job: _Job, index: int, sent: float) -> AirFiles:
        answered = False
        while True:
            if self._closed.is_set():
                raise self._fail(job, index, "the panel closed", BenchOutcome.NO_READBACK)
            self._sleep(self._air.poll_interval_s)
            _conn, files = self._read()
            elapsed = self._clock.monotonic() - sent
            if files is not None:
                answered = True
                if files.uptime_s is not None and files.uptime_s < elapsed:
                    return files
            if elapsed >= self._air.reboot_timeout_s:
                if answered:
                    raise self._fail(
                        job, index, "the air unit did not restart", BenchOutcome.NOT_CONFIRMED
                    )
                raise self._fail(
                    job,
                    index,
                    f"no read within {self._air.reboot_timeout_s:g} s after the restart",
                    BenchOutcome.NO_READBACK,
                )

    def _restore_reason(self, files: AirFiles) -> str | None:
        if not files.has_backup:
            return "no backup on the air unit"
        channel, power = files.backup_channel, files.backup_power_index
        if channel is None or power is None:
            return "the backup does not hold both values"
        for key, value in ((KEY_CHANNEL, channel), (KEY_POWER, power)):
            reason = check_op(SetKey(key, value), self._air)
            if reason is not None:
                return f"the backup {key} {value} is refused: {reason}"
        return None

    @staticmethod
    def _ok(result: RemoteResult) -> bool:
        return result.connection is Connection.CONNECTED and result.exit_status == 0

    # ----- output -------------------------------------------------------------------------

    def _write(self, kind: str, **fields: object) -> bool:
        with self._log_lock:
            return self._log.write(kind, **fields)

    def _fields(
        self, number: int, op: BenchOp, value: int | None, armed: ArmedView | None
    ) -> dict[str, object]:
        return {
            "number": number,
            "action": op.value,
            "key": _KEYS.get(op),
            "value": value,
            "override": False,
            "armed": None if armed is None else armed.state.value,
            "last_known": None if armed is None else armed.last_known.state.value,
            "last_known_age_s": None if armed is None else armed.last_known_age_s,
            "demo": self._demo,
        }

    def _snapshot(self, gate: Decision) -> BenchSnapshot:
        now = self._clock.monotonic()
        locked = is_locked(self._cfg, "air_unit")
        status = {s.group: s for s in validation_status(self._cfg)}["air_unit"]
        files_age = None if self._files is None else max(0.0, now - self._files.read_mono)
        conn_age = None if self._connection_mono is None else max(0.0, now - self._connection_mono)
        return BenchSnapshot(
            locked=locked and not self._demo,
            lock_text=status.text,
            demo=self._demo,
            configured=self._transport is not None,
            gate=gate,
            props_off=self._props_off,
            connection=self._connection,
            connection_age_s=conn_age,
            files=self._files,
            files_age_s=files_age,
            files_stale=files_age is not None and files_age > self._cfg.controls.stale_after_s,
            busy=None if self._job is None else self._job.op,
            last=self._last,
            channel_allowlist=self._air.channel_allowlist,
            power_allowlist=self._air.power_allowlist,
            log_ok=self._log.ok,
        )
