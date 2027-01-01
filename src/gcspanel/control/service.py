"""Ground controls: the one place that applies the lock, the interlock, the log, and the read-back.

`GroundControls.request` applies the gates of Ref E.4 in order, and the first that fails refuses
the action: not expired, not locked, not busy, a valid index, the interlock, and the `intent`
line written to the action log. Only then does a worker call the root helper.

After an `ok` reply the service reads the ground state back, at once and then at each read-back
interval, until the state shows the requested result (CONFIRMED) or the confirm timeout passes
(NOT CONFIRMED). The displayed ground state is always this unprivileged read-back, never the
helper's reply and never the request (rule 4).

With `threaded=False` the helper call and the reads run inside `tick`, one step per tick: this is
for tests only. Otherwise each runs on a daemon thread and hands its result back through a queue,
so `tick` never blocks.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace

from gcspanel.clock import Clock
from gcspanel.config import Config, is_locked, validation_status
from gcspanel.control.actionlog import ActionLog
from gcspanel.control.client import HelperClient, HelperReply
from gcspanel.control.interlock import decide
from gcspanel.control.readback import expectation_met, read_ground_state
from gcspanel.control.types import (
    Action,
    ActionResult,
    ControlsSnapshot,
    Decision,
    GroundState,
    GroundView,
    Outcome,
    Permit,
)
from gcspanel.mavlink.types import ArmedView
from gcspanel.system.readers import Readers

GROUP = "ground_controls"

EXPIRED = "command expired"
LOCKED = "locked until stage 3 validation"
BUSY = "another action is running"
BAD_PRESET = "power index is not a preset"
NO_INDEX = "this action takes no index"
LOG_FAILED = "action log cannot be written"
CLOSED = "controls are closing"

_DETAIL = {
    Outcome.RUNNING: "helper running",
    Outcome.CHECKING: "reading the result back",
    Outcome.CONFIRMED: "read-back shows the change",
    Outcome.NOT_CONFIRMED: "read-back does not show the change in time",
}


@dataclass(frozen=True)
class _Reply:
    """What the helper worker hands back: the state before, the reply, and for a failed reply
    the state read after it."""

    before: GroundState | None
    reply: HelperReply
    after: GroundState | None


@dataclass
class _Run:
    """The action that is running or being checked."""

    result: ActionResult
    context: dict[str, object]
    started_mono: float
    deadline_mono: float | None = None
    last_read: GroundState | None = None
    # Only a read dispatched after this sequence number may confirm: it started after the reply.
    check_after_seq: int | None = None


class GroundControls:
    def __init__(
        self,
        cfg: Config,
        *,
        clock: Clock,
        readers: Readers,
        client: HelperClient,
        log: ActionLog,
        demo: bool = False,
        threaded: bool = True,
    ) -> None:
        self._cfg = cfg
        self._clock = clock
        self._readers = readers
        self._client = client
        self._log = log
        self._demo = demo
        self._threaded = threaded
        self._active = False
        self._closed = False
        self._number = 0
        self._run: _Run | None = None
        self._last: ActionResult | None = None
        self._ground: GroundState | None = None
        self._pending_call: tuple[Action, int | None] | None = None
        self._call_inflight = False
        self._read_inflight = False
        self._next_read_mono: float | None = None
        self._read_seq = 0
        self._replies: queue.Queue[_Reply] = queue.Queue()
        self._reads: queue.Queue[tuple[int, GroundState]] = queue.Queue()

    # Public interface

    def set_active(self, active: bool) -> None:
        """Read-back runs only while active or while an action is being checked."""
        if active and not self._active:
            self._next_read_mono = self._clock.monotonic()
        self._active = active

    def request(
        self,
        action: Action,
        index: int | None,
        override: bool,
        armed: ArmedView | None,
        *,
        age_s: float = 0.0,
    ) -> None:
        """Apply the gates in order. A refusal is logged when the log can be written."""
        action = Action(action)
        self._number += 1
        number = self._number
        context = _context(number, action, index, armed, self._demo)
        controls = self._cfg.controls

        reason: str | None = None
        decision: Decision | None = None
        if self._closed:
            reason = CLOSED
        elif not age_s <= controls.command_max_age_s:  # also refuses a NaN age
            reason = EXPIRED
        elif is_locked(self._cfg, GROUP) and not self._demo:
            reason = LOCKED
        elif self._run is not None:
            reason = BUSY
        elif (reason := _index_problem(action, index, controls.power_presets)) is None:
            decision = decide(action, armed)
            if decision.permit is Permit.BLOCKED:
                reason = decision.reason
            elif decision.permit is Permit.OVERRIDE and not override:
                reason = f"{decision.reason}; the override was not used"
        if reason is not None or decision is None:
            self._refuse(number, action, index, bool(override), context, reason or LOCKED)
            return

        used_override = decision.permit is Permit.OVERRIDE
        context["override"] = used_override
        if not self._log.write("intent", **context, reason=decision.reason):
            self._refuse(number, action, index, used_override, context, LOG_FAILED)
            return

        now_utc = self._clock.utc()
        result = ActionResult(
            number=number,
            action=action,
            index=index,
            override=used_override,
            outcome=Outcome.RUNNING,
            detail=_DETAIL[Outcome.RUNNING],
            started_utc=now_utc,
            finished_utc=None,
            helper_code=None,
            before=None,
            after=None,
        )
        self._run = _Run(result=result, context=context, started_mono=self._clock.monotonic())
        self._last = result
        self._pending_call = (action, index)
        if self._threaded:
            self._start_call()

    def tick(self, armed: ArmedView | None) -> ControlsSnapshot:
        """Collect finished work, start due work, and build the snapshot. Never blocks."""
        self._collect()
        if self._run is not None and self._run.result.outcome is Outcome.CHECKING:
            self._check_timeout()
        if not self._closed:
            if self._pending_call is not None:
                self._start_call()
            self._start_read_if_due()
        return self._snapshot(armed)

    def close(self) -> None:
        """No new action starts. A helper that already runs is left to finish on its own."""
        self._closed = True
        self._pending_call = None
        self._log.close()

    # Gates and log lines

    def _refuse(
        self,
        number: int,
        action: Action,
        index: int | None,
        override: bool,
        context: dict[str, object],
        reason: str,
    ) -> None:
        now_utc = self._clock.utc()
        fields = {**context, "override": override}
        self._log.write("refused", **fields, outcome=Outcome.REFUSED.value, detail=reason)
        refusal = ActionResult(
            number=number,
            action=action,
            index=index,
            override=override,
            outcome=Outcome.REFUSED,
            detail=reason,
            started_utc=now_utc,
            finished_utc=now_utc,
            helper_code=None,
            before=None,
            after=None,
        )
        # While an action runs, `last` keeps showing that action; the refusal is in the log.
        if self._run is None:
            self._last = refusal

    def _finish(self, run: _Run, outcome: Outcome, steps: object = ()) -> None:
        result = replace(
            run.result,
            outcome=outcome,
            detail=run.result.detail if outcome is Outcome.FAILED else _DETAIL[outcome],
            finished_utc=self._clock.utc(),
        )
        self._log.write(
            "result",
            **run.context,
            outcome=outcome.value,
            detail=result.detail,
            helper_code=result.helper_code,
            steps=steps,
            before=result.before,
            after=result.after,
        )
        self._run = None
        self._last = result

    # Work: the helper call and the reads

    def _start_call(self) -> None:
        if self._pending_call is None or self._call_inflight:
            return
        action, index = self._pending_call
        self._pending_call = None
        self._call_inflight = True
        self._dispatch(lambda: self._replies.put(self._call(action, index)))

    def _call(self, action: Action, index: int | None) -> _Reply:
        before = self._read()
        try:
            reply = self._client.call(action, index)
        except Exception:  # the client never raises; this keeps the worker honest
            reply = HelperReply(ok=False, code="LAUNCH", detail="no valid reply", exit_status=None)
        after = None if reply.ok else self._read()
        return _Reply(before=before, reply=reply, after=after)

    def _start_read_if_due(self) -> None:
        checking = self._run is not None and self._run.result.outcome is Outcome.CHECKING
        if self._read_inflight or not (self._active or checking):
            return
        now = self._clock.monotonic()
        if self._next_read_mono is not None and now < self._next_read_mono:
            return
        self._next_read_mono = now + self._cfg.controls.readback_interval_s
        self._read_inflight = True
        self._read_seq += 1
        seq = self._read_seq
        self._dispatch(lambda: self._reads.put((seq, self._read())))

    def _read(self) -> GroundState:
        try:
            return read_ground_state(self._cfg, self._readers, self._clock)
        except Exception:  # read_ground_state never raises; a defect still gives no values
            t_mono, t_utc = self._clock.monotonic(), self._clock.utc()
            return GroundState(None, None, None, None, None, t_mono, t_utc)

    def _dispatch(self, work: Callable[[], None]) -> None:
        if self._threaded:
            threading.Thread(target=work, name="gcspanel-controls", daemon=True).start()
        else:
            work()

    # Collecting results

    def _collect(self) -> None:
        while True:
            try:
                done = self._replies.get_nowait()
            except queue.Empty:
                break
            self._call_inflight = False
            self._on_reply(done)
        while True:
            try:
                seq, state = self._reads.get_nowait()
            except queue.Empty:
                break
            self._read_inflight = False
            self._on_read(seq, state)

    def _on_reply(self, done: _Reply) -> None:
        run = self._run
        if done.before is not None:
            self._show(done.before)
        if run is None:
            return
        reply = done.reply
        steps = [list(step) for step in reply.steps]
        if not reply.ok:
            if done.after is not None:
                self._show(done.after)
            detail = reply.detail or "helper failed"
            run.result = replace(
                run.result,
                detail=f"{reply.code}: {detail}",
                helper_code=reply.code,
                before=done.before,
                after=done.after,
            )
            self._finish(run, Outcome.FAILED, steps)
            return
        now = self._clock.monotonic()
        run.result = replace(
            run.result,
            outcome=Outcome.CHECKING,
            detail=_DETAIL[Outcome.CHECKING],
            helper_code=reply.code,
            before=done.before,
        )
        run.context["steps"] = steps
        run.deadline_mono = now + self._cfg.controls.confirm_timeout_s
        # A read already in flight may have started before the change; it cannot confirm.
        run.check_after_seq = self._read_seq
        self._last = run.result
        self._next_read_mono = now  # read again at once

    def _show(self, state: GroundState) -> None:
        """Display a read unless a newer one is already shown."""
        if self._ground is None or state.read_mono >= self._ground.read_mono:
            self._ground = state

    def _on_read(self, seq: int, state: GroundState) -> None:
        self._show(state)
        run = self._run
        if run is None or run.result.outcome is not Outcome.CHECKING:
            return
        if run.check_after_seq is None or seq <= run.check_after_seq:
            return  # started before the reply arrived; a fresh read follows at once
        run.last_read = state
        run.result = replace(run.result, after=state)
        if expectation_met(run.result.action, run.result.index, state):
            self._finish_checked(run, Outcome.CONFIRMED)
        else:
            self._check_timeout()

    def _check_timeout(self) -> None:
        run = self._run
        if run is None or run.deadline_mono is None:
            return
        if self._clock.monotonic() >= run.deadline_mono:
            run.result = replace(run.result, after=run.last_read)
            self._finish_checked(run, Outcome.NOT_CONFIRMED)

    def _finish_checked(self, run: _Run, outcome: Outcome) -> None:
        steps = run.context.pop("steps", [])
        self._finish(run, outcome, steps)

    # Snapshot

    def _snapshot(self, armed: ArmedView | None) -> ControlsSnapshot:
        text = next(s.text for s in validation_status(self._cfg) if s.group == GROUP)
        ground: GroundView | None = None
        if self._ground is not None:
            age = max(0.0, self._clock.monotonic() - self._ground.read_mono)
            ground = GroundView(
                state=self._ground, age_s=age, stale=age > self._cfg.controls.stale_after_s
            )
        run = self._run
        return ControlsSnapshot(
            locked=is_locked(self._cfg, GROUP) and not self._demo,
            lock_text=f"demo: simulated ground system; {text}" if self._demo else text,
            demo=self._demo,
            permits={action.value: decide(action, armed) for action in Action},
            ground=ground,
            busy=None if run is None else run.result.action,
            last=run.result if run is not None else self._last,
            power_presets=tuple(self._cfg.controls.power_presets),
            log_ok=self._log.ok,
        )


def _index_problem(action: Action, index: int | None, presets: tuple[int, ...]) -> str | None:
    if action is Action.SET_POWER:
        if isinstance(index, bool) or not isinstance(index, int) or index not in presets:
            return BAD_PRESET
        return None
    return None if index is None else NO_INDEX


def _context(
    number: int, action: Action, index: int | None, armed: ArmedView | None, demo: bool
) -> dict[str, object]:
    """The fields that every action line carries (Ref E.3). `override` is set by the caller."""
    return {
        "number": number,
        "action": action.value,
        "index": index,
        "override": False,
        "armed": None if armed is None else armed.state.value,
        "last_known": None if armed is None else armed.last_known.state.value,
        "last_known_age_s": None if armed is None else armed.last_known_age_s,
        "demo": demo,
    }
