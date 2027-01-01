"""The one path that the CLI and the GUI share: commands and events in, snapshots out."""

from __future__ import annotations

import platform
import queue
import threading
from collections.abc import Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType

from gcspanel.clock import Clock, SystemClock
from gcspanel.config import Config, data_dir
from gcspanel.control.actionlog import ActionLog
from gcspanel.control.client import HelperClient
from gcspanel.control.launch import AppLauncher
from gcspanel.control.service import GroundControls
from gcspanel.control.types import Action, ControlsSnapshot, Outcome
from gcspanel.mavlink.armed import ArmedTracker, LastKnownStore
from gcspanel.mavlink.decoder import MavDecoder
from gcspanel.mavlink.inspector import Inspector
from gcspanel.mavlink.listener import MavListener
from gcspanel.mavlink.types import ArmedState, ArmedView, MavMessage, TelemetrySnapshot
from gcspanel.monitor import LinkMonitor, LinkSnapshot
from gcspanel.recorder import SessionRecorder
from gcspanel.sim.demo import demo_parts
from gcspanel.system.checks import CheckResult, LinkFacts, run_checks
from gcspanel.system.readers import Readers, SystemReaders
from gcspanel.wfb.client import StatsClient

MANUAL_CHECKS: tuple[str, ...] = ("antennas",)

# Outcomes after which an action is over; each one gets one `control` event in the session log.
_FINAL = frozenset({Outcome.CONFIRMED, Outcome.NOT_CONFIRMED, Outcome.FAILED, Outcome.REFUSED})
_REFRESH_S = 1.0  # at most one launcher port read per second


@dataclass(frozen=True)
class CheckView:
    result: CheckResult
    age_s: float
    stale: bool


@dataclass(frozen=True)
class EngineSnapshot:
    """`preflight` is empty until the first run is complete.

    `telemetry` is `None` when it is disabled in the configuration. `controls` is `None` when
    the engine has no ground controls service.
    """

    link: LinkSnapshot
    preflight: tuple[CheckView, ...]
    preflight_active: bool
    manual: Mapping[str, bool]
    host: str  # display only; never logged
    telemetry: TelemetrySnapshot | None = None
    controls: ControlsSnapshot | None = None


@dataclass(frozen=True)
class Mark:
    pass


@dataclass(frozen=True)
class SetNote:
    number: int
    note: str


@dataclass(frozen=True)
class SetWindow:
    minutes: int


@dataclass(frozen=True)
class SetPreflightActive:
    active: bool


@dataclass(frozen=True)
class SetManual:
    check_id: str
    value: bool


@dataclass(frozen=True)
class RunControl:
    action: Action
    index: int | None = None
    override: bool = False


@dataclass(frozen=True)
class SetControlsActive:
    active: bool


@dataclass(frozen=True)
class LaunchApp:
    name: str


Command = (
    Mark
    | SetNote
    | SetWindow
    | SetPreflightActive
    | SetManual
    | RunControl
    | SetControlsActive
    | LaunchApp
)


class _Telemetry:
    """Received MAVLink: decoded, counted, and logged. It has no send path."""

    def __init__(
        self,
        cfg: Config,
        *,
        listener: MavListener,
        store: LastKnownStore | None,
        monitor: LinkMonitor,
    ) -> None:
        self._cfg = cfg.mavlink
        self._listener = listener
        self._monitor = monitor
        self._decoder = MavDecoder()
        self._inspector = Inspector(cfg.mavlink)
        self._tracker = ArmedTracker(cfg.mavlink, store=store)
        self._logged_state = ArmedState.UNKNOWN
        self._datagrams = 0

    def receive(self) -> None:
        for datagram in self._listener.poll():
            self._datagrams += 1
            for msg in self._decoder.feed(
                datagram.data, t_mono=datagram.t_mono, t_utc=datagram.t_utc
            ):
                self._handle(msg)

    def snapshot(self, t_mono: float, t_utc: float) -> TelemetrySnapshot:
        armed = self._log_armed_change(t_mono, t_utc)
        self._monitor.record(lambda rec: rec.flush_if_due())
        return TelemetrySnapshot(
            armed=armed,
            inspector=self._inspector.snapshot(t_mono, bad_bytes=self._decoder.bad_bytes),
            listener_ok=self._listener.ok,
            listener_detail=self._listener.detail,
            datagrams=self._datagrams,
        )

    def close(self) -> None:
        self._listener.close()

    def _handle(self, msg: MavMessage) -> None:
        self._inspector.add(msg)
        if self._cfg.log_traffic:
            keep = self._cfg.log_position
            self._monitor.record(lambda rec: rec.write_mavlink(msg.t_utc, msg, keep_position=keep))
        if msg.name == "HEARTBEAT":
            # A timeout that this heartbeat ends must still reach the log.
            self._log_armed_change(msg.t_mono, msg.t_utc)
            if self._tracker.on_message(msg):
                self._log_armed_change(msg.t_mono, msg.t_utc)

    def _log_armed_change(self, t_mono: float, t_utc: float) -> ArmedView:
        view = self._tracker.view(t_mono, t_utc)
        if view.state is not self._logged_state:
            self._logged_state = view.state
            state, last_known = view.state.value, view.last_known.state.value
            self._monitor.record(lambda rec: rec.write_armed(t_utc, state, last_known))
            self._monitor.record(lambda rec: rec.write_event(t_utc, "armed_change", state=state))
        return view


class Engine:
    """Call `step` in a loop, and `close` at the end, from one thread. `post` is thread-safe."""

    def __init__(
        self,
        cfg: Config,
        *,
        clock: Clock,
        client: StatsClient,
        recorder: SessionRecorder | None,
        readers: Readers,
        listener: MavListener | None = None,
        armed_store: LastKnownStore | None = None,
        controls: GroundControls | None = None,
        apps: AppLauncher | None = None,
    ) -> None:
        """The engine closes `client`, `recorder`, `listener`, and `controls`.

        No listener: no telemetry. No `controls`: no ground controls, and `apps` is not used.
        """
        self._cfg = cfg
        self._clock = clock
        self._client = client
        self._readers = readers
        self._monitor = LinkMonitor(cfg, clock=clock, recorder=recorder)
        self._telemetry: _Telemetry | None = None
        if cfg.mavlink.enabled and listener is not None:
            self._telemetry = _Telemetry(
                cfg, listener=listener, store=armed_store, monitor=self._monitor
            )
        self._host = platform.node()
        self._data_path = str(data_dir(cfg))
        # Each command with the monotonic time of its post.
        self._commands: queue.SimpleQueue[tuple[Command, float]] = queue.SimpleQueue()
        self._controls = controls
        self._apps = apps
        self._controls_active = False
        self._last_refresh: float | None = None
        # RunControl commands of this step, held until this step's armed view exists.
        self._held: list[tuple[RunControl, float]] = []
        self._reported: int | None = None  # the number of the last action with a `control` event
        self._manual = dict.fromkeys(MANUAL_CHECKS, False)
        self._active = False
        self._results: tuple[CheckResult, ...] = ()
        # Holds one item per finished run, None for a run that failed.
        self._finished: queue.SimpleQueue[tuple[CheckResult, ...] | None] = queue.SimpleQueue()
        self._in_flight = False
        self._last_start: float | None = None
        self._closed = False

    def post(self, command: Command) -> None:
        """Queue a command for the next `step`. One with an unknown id or value has no effect."""
        self._commands.put((command, self._clock.monotonic()))

    def step(self, timeout_s: float = 0.1) -> EngineSnapshot:
        """Apply commands, wait at most `timeout_s` for data, and return the state.

        A connection attempt may take up to `wfb.connect_timeout_s` instead.

        The order is a safety rule: a `RunControl` is held until the telemetry of this step has
        been received, and is then requested with the armed view of this step.
        """
        self._apply_commands()
        for event in self._client.poll(timeout_s):
            self._monitor.handle(event)
        if self._telemetry is not None:
            self._telemetry.receive()
        link = self._monitor.tick()
        self._collect_preflight()
        self._start_preflight(link)
        telemetry = None
        if self._telemetry is not None:
            telemetry = self._telemetry.snapshot(link.t_mono, link.t_utc)
        return EngineSnapshot(
            link=link,
            preflight=tuple(self._check_view(result, link.t_mono) for result in self._results),
            preflight_active=self._active,
            manual=MappingProxyType(dict(self._manual)),
            host=self._host,
            telemetry=telemetry,
            controls=self._step_controls(None if telemetry is None else telemetry.armed),
        )

    def close(self) -> None:
        """Apply the remaining commands, then end the connection and the session log.

        Queued and held `RunControl` and `LaunchApp` commands are discarded: no helper and no
        application starts during shutdown. Does not wait for a preflight run in progress. Its
        thread cannot keep the process alive.
        """
        if self._closed:
            return
        self._closed = True
        self._apply_commands()
        self._held.clear()
        if self._controls is not None:
            self._controls.close()
        self._client.close()
        if self._telemetry is not None:
            self._telemetry.close()
        self._monitor.close()

    def _apply_commands(self) -> None:
        while True:
            try:
                command, posted = self._commands.get_nowait()
            except queue.Empty:
                return
            self._apply(command, posted)

    def _apply(self, command: Command, posted: float) -> None:
        match command:
            case RunControl() if not self._closed and self._controls is not None:
                self._held.append((command, posted))
            case SetControlsActive(active) if self._controls is not None:
                self._controls.set_active(active)
                if active and not self._controls_active:
                    self._last_refresh = None  # read the ports at once
                self._controls_active = active
            case LaunchApp(name) if not self._closed and self._apps is not None:
                started, _reason = self._apps.start(name)
                self._monitor.record(
                    lambda rec: rec.write_event(
                        self._clock.utc(), "launch", name=name, started=started
                    )
                )
            case Mark():
                self._monitor.mark()
            case SetNote(number, note):
                self._monitor.set_note(number, note)
            case SetWindow(minutes):
                self._monitor.set_window(minutes)
            case SetPreflightActive(active):
                self._active = active
            case SetManual(check_id, value):
                if self._manual.get(check_id, value) != value:
                    self._manual[check_id] = value
                    self._monitor.record(
                        lambda rec: rec.write_check(self._clock.utc(), check_id, value)
                    )

    def _step_controls(self, armed: ArmedView | None) -> ControlsSnapshot | None:
        controls = self._controls
        if controls is None:
            return None
        held, self._held = self._held, []
        now = self._clock.monotonic()
        for command, posted in held:
            controls.request(
                command.action, command.index, command.override, armed, age_s=now - posted
            )
        snapshot = controls.tick(armed)
        last = snapshot.last
        if last is not None and last.outcome in _FINAL and last.number != self._reported:
            self._reported = last.number
            t_utc = self._clock.utc()
            number, action, outcome = last.number, last.action.value, last.outcome.value
            self._monitor.record(
                lambda rec: rec.write_event(
                    t_utc, "control", number=number, action=action, outcome=outcome
                )
            )
        if self._apps is None:
            return snapshot
        if self._controls_active and (
            self._last_refresh is None or now - self._last_refresh >= _REFRESH_S
        ):
            self._last_refresh = now
            self._apps.refresh()
        return replace(snapshot, launchers=self._apps.views())

    def _collect_preflight(self) -> None:
        try:
            results = self._finished.get_nowait()
        except queue.Empty:
            return
        self._in_flight = False
        if results is not None:
            self._results = results

    def _start_preflight(self, link: LinkSnapshot) -> None:
        if self._closed or not self._active or self._in_flight:
            return
        now = self._clock.monotonic()
        interval = self._cfg.preflight.rerun_interval_s
        if self._last_start is not None and now - self._last_start < interval:
            return
        self._last_start = now
        self._in_flight = True
        facts = LinkFacts(
            last_record_age_s=link.last_record_age_s,
            # The version is known only while the service that reported it is connected.
            wfb_version=link.wfb_version if link.connected else None,
        )
        threading.Thread(
            target=self._run_preflight, args=(facts,), name="preflight", daemon=True
        ).start()

    def _run_preflight(self, facts: LinkFacts) -> None:
        results: tuple[CheckResult, ...] | None = None
        try:
            results = run_checks(
                self._cfg, self._readers, self._clock, link=facts, data_path=self._data_path
            )
        finally:
            # Also after an error, or no run would ever start again. The old results turn stale.
            self._finished.put(results)

    def _check_view(self, result: CheckResult, now: float) -> CheckView:
        # A result can be newer than the snapshot, because it comes from another thread.
        age = max(0.0, now - result.ran_mono)
        return CheckView(result, age, age > self._cfg.preflight.stale_after_s)


def build_engine(
    cfg: Config, *, clock: Clock | None = None, record: bool = True, demo: bool = False
) -> Engine:
    """An engine for the configured service and this computer.

    With `demo`, the ground controls run against a simulated ground system (O15): no helper
    process and no application can start. The engine's own readers stay real.

    Raises `OSError` when the data directory or the session file cannot be created.
    """
    clock = SystemClock() if clock is None else clock
    directory = data_dir(cfg)
    directory.mkdir(parents=True, exist_ok=True)
    # First, because it can raise, and the listener holds a port.
    recorder = SessionRecorder(directory, clock=clock) if record else None
    listener = armed_store = None
    if cfg.mavlink.enabled:
        listener = MavListener(cfg.mavlink.listen_host, cfg.mavlink.listen_port, clock=clock)
        armed_store = LastKnownStore(directory / "state" / "armed.json")
    readers = SystemReaders(timeout_s=cfg.preflight.command_timeout_s)
    log = ActionLog(directory, clock=clock)
    apps: AppLauncher | None = None
    if demo:
        parts = demo_parts(cfg, clock=clock)
        controls = GroundControls(
            parts.cfg, clock=clock, readers=parts.readers, client=parts.client, log=log, demo=True
        )
    else:
        client = HelperClient(cfg.controls.launch, timeout_s=cfg.controls.helper_timeout_s)
        controls = GroundControls(cfg, clock=clock, readers=readers, client=client, log=log)
        apps = AppLauncher(cfg.launch, clock=clock, readers=readers)
    return Engine(
        cfg,
        clock=clock,
        client=StatsClient(
            cfg.wfb.host,
            cfg.wfb.port,
            clock=clock,
            max_line_bytes=cfg.wfb.max_line_bytes,
            reconnect_max_s=cfg.wfb.reconnect_max_s,
            connect_timeout_s=cfg.wfb.connect_timeout_s,
        ),
        recorder=recorder,
        readers=readers,
        listener=listener,
        armed_store=armed_store,
        controls=controls,
        apps=apps,
    )
