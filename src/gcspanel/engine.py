"""The one path that the CLI and the GUI share: commands and events in, snapshots out."""

from __future__ import annotations

import platform
import queue
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType

from gcspanel.airunit.service import BenchService
from gcspanel.airunit.transport import SshTransport
from gcspanel.airunit.types import BenchOp, BenchOutcome, BenchSnapshot, Transport
from gcspanel.clock import Clock, SystemClock
from gcspanel.config import Config, air_unit_configured, data_dir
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
from gcspanel.thermal.page import TemperaturePage
from gcspanel.thermal.service import ThermalService
from gcspanel.thermal.types import ThermalSnapshot
from gcspanel.wfb.client import StatsClient

MANUAL_CHECKS: tuple[str, ...] = ("antennas", "props_off")
PROPS_OFF = "props_off"  # follows the bench service, which resets it when its gate blocks

# Outcomes after which an action is over; each one gets one `control` event in the session log.
_FINAL = frozenset({Outcome.CONFIRMED, Outcome.NOT_CONFIRMED, Outcome.FAILED, Outcome.REFUSED})
# Bench outcomes after which an operation is over; each one gets one `bench` event.
_BENCH_FINAL = frozenset(set(BenchOutcome) - {BenchOutcome.RUNNING})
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
    the engine has no ground controls service, and `bench` when it has no bench service.
    `thermal` is `None` when `thermal.enabled` is false.
    """

    link: LinkSnapshot
    preflight: tuple[CheckView, ...]
    preflight_active: bool
    manual: Mapping[str, bool]
    host: str  # display only; never logged
    telemetry: TelemetrySnapshot | None = None
    controls: ControlsSnapshot | None = None
    bench: BenchSnapshot | None = None
    thermal: ThermalSnapshot | None = None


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


@dataclass(frozen=True)
class RunBench:
    op: BenchOp
    value: int | None = None


@dataclass(frozen=True)
class SetBenchActive:
    active: bool


@dataclass(frozen=True)
class StartRun:
    label: str = ""


@dataclass(frozen=True)
class StopRun:
    pass


Command = (
    Mark
    | SetNote
    | SetWindow
    | SetPreflightActive
    | SetManual
    | RunControl
    | SetControlsActive
    | LaunchApp
    | RunBench
    | SetBenchActive
    | StartRun
    | StopRun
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
        on_message: Callable[[MavMessage], None] | None = None,
    ) -> None:
        """`on_message`, when given, sees every decoded message after it has been handled."""
        self._cfg = cfg.mavlink
        self._on_message = on_message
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
        if self._on_message is not None:
            self._on_message(msg)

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
        bench: BenchService | None = None,
        run_dir: Path | None = None,
        temperature_page: TemperaturePage | None = None,
    ) -> None:
        """The engine closes `client`, `recorder`, `listener`, `controls`, `bench`, and
        `temperature_page`.

        No listener: no telemetry. No `controls`: no ground controls, and `apps` is not used.
        No `bench`: no air unit operations, and the `props_off` check stays false.
        With `thermal.enabled`, a thermal service runs on link, page, and telemetry data; without
        `run_dir` it starts no run.
        """
        try:
            self._cfg = cfg
            self._clock = clock
            self._client = client
            self._readers = readers
            self._monitor = LinkMonitor(cfg, clock=clock, recorder=recorder)
            self._thermal: ThermalService | None = None
            if cfg.thermal.enabled:
                self._thermal = ThermalService(
                    cfg, run_dir=run_dir, page=temperature_page, record=self._monitor.record
                )
            elif temperature_page is not None:
                temperature_page.close()  # no service polls it
            # StartRun and StopRun commands of this step, in order, held until its LinkSnapshot
            # exists.
            self._held_runs: list[StartRun | StopRun] = []
            self._telemetry: _Telemetry | None = None
            if cfg.mavlink.enabled and listener is not None:
                self._telemetry = _Telemetry(
                    cfg,
                    listener=listener,
                    store=armed_store,
                    monitor=self._monitor,
                    on_message=None if self._thermal is None else self._thermal_message,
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
            # The number of the last action with a `control` event.
            self._reported: int | None = None
            self._bench = bench
            # RunBench commands of this step, held like RunControl.
            self._held_bench: list[tuple[RunBench, float]] = []
            self._bench_reported: int | None = None  # the last operation with a `bench` event
            self._manual = dict.fromkeys(MANUAL_CHECKS, False)
            self._active = False
            self._results: tuple[CheckResult, ...] = ()
            # Holds one item per finished run, None for a run that failed.
            self._finished: queue.SimpleQueue[tuple[CheckResult, ...] | None] = queue.SimpleQueue()
            self._in_flight = False
            self._last_start: float | None = None
            self._closed = False
        except BaseException:
            # The engine owns the page from the start: a failed construction must not leave it open.
            if temperature_page is not None:
                temperature_page.close()
            raise

    def post(self, command: Command) -> None:
        """Queue a command for the next `step`. One with an unknown id or value has no effect."""
        self._commands.put((command, self._clock.monotonic()))

    def step(self, timeout_s: float = 0.1) -> EngineSnapshot:
        """Apply commands, wait at most `timeout_s` for data, and return the state.

        A connection attempt may take up to `wfb.connect_timeout_s` instead.

        The order is a safety rule: a `RunControl` or `RunBench` is held until the telemetry of
        this step has been received, and is then requested with the armed view of this step.
        The thermal service runs last, after the controls and the bench.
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
        armed = None if telemetry is None else telemetry.armed
        controls = self._step_controls(armed)
        bench = self._step_bench(armed, link)
        thermal = self._step_thermal(link, armed)
        return EngineSnapshot(
            link=link,
            preflight=tuple(self._check_view(result, link.t_mono) for result in self._results),
            preflight_active=self._active,
            manual=MappingProxyType(dict(self._manual)),
            host=self._host,
            telemetry=telemetry,
            controls=controls,
            bench=bench,
            thermal=thermal,
        )

    def close(self) -> None:
        """Apply the remaining commands, then end the connection and the session log.

        Queued and held `RunControl`, `RunBench`, `LaunchApp`, `StartRun`, and `StopRun` commands
        are discarded: no helper, no remote operation, no application, and no run starts during
        shutdown. An active run is stopped, and its stop written to the session log. Does not
        wait for a preflight run in progress. Its thread cannot keep the process alive.
        """
        if self._closed:
            return
        self._closed = True
        self._apply_commands()
        self._held.clear()
        self._held_bench.clear()
        self._held_runs.clear()
        if self._controls is not None:
            self._controls.close()
        if self._bench is not None:
            self._bench.close()
        self._client.close()
        if self._telemetry is not None:
            self._telemetry.close()
        if self._thermal is not None:
            # Before the monitor: the stop of a run goes to the session log.
            self._guard_thermal(self._thermal.close)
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
            case RunBench() if not self._closed and self._bench is not None:
                self._held_bench.append((command, posted))
            case StartRun() | StopRun() if not self._closed and self._thermal is not None:
                self._held_runs.append(command)
            case SetBenchActive(active) if self._bench is not None:
                self._bench.set_active(active)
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
                if check_id == PROPS_OFF:
                    if self._bench is None:
                        return  # without a bench service the check stays false
                    self._bench.set_props_off(value)
                self._set_manual(check_id, value)

    def _set_manual(self, check_id: str, value: bool) -> None:
        if self._manual.get(check_id, value) != value:
            self._manual[check_id] = value
            self._monitor.record(lambda rec: rec.write_check(self._clock.utc(), check_id, value))

    def _step_thermal(self, link: LinkSnapshot, armed: ArmedView | None) -> ThermalSnapshot | None:
        thermal = self._thermal
        if thermal is None:
            return None
        held, self._held_runs = self._held_runs, []

        def run() -> ThermalSnapshot:
            for command in held:
                if isinstance(command, StartRun):
                    thermal.start_run(command.label, link.t_mono, link.t_utc, link)
                else:
                    thermal.stop_run(link.t_utc)
            return thermal.step(link.t_mono, link.t_utc, link, armed)

        return self._guard_thermal(run)

    def _thermal_message(self, msg: MavMessage) -> None:
        thermal = self._thermal
        if thermal is not None:
            self._guard_thermal(lambda: thermal.on_message(msg))

    def _guard_thermal[T](self, call: Callable[[], T]) -> T | None:
        """Run a thermal call so that a fault in it cannot stop the link, telemetry, or controls.

        On the first fault the service is dropped: the fault goes to the session log, an active
        run is closed where possible, and later snapshots have no thermal part.
        """
        try:
            return call()
        except Exception as exc:
            thermal, self._thermal = self._thermal, None
            self._held_runs.clear()
            error = type(exc).__name__
            self._monitor.record(
                lambda rec: rec.write_event(self._clock.utc(), "thermal_error", error=error)
            )
            if thermal is not None:
                try:
                    thermal.close()
                except Exception:
                    pass  # the service is already dropped; closing is best effort
            return None

    def _step_bench(self, armed: ArmedView | None, link: LinkSnapshot) -> BenchSnapshot | None:
        bench = self._bench
        if bench is None:
            return None
        held, self._held_bench = self._held_bench, []
        now = self._clock.monotonic()
        for command, posted in held:
            bench.request(command.op, command.value, armed, age_s=now - posted)
        snapshot = bench.tick(armed, link)
        # The service resets the check when its gate blocks; the engine shows what it holds.
        self._set_manual(PROPS_OFF, snapshot.props_off)
        last = snapshot.last
        if (
            last is not None
            and last.outcome in _BENCH_FINAL
            and last.number != self._bench_reported
        ):
            self._bench_reported = last.number
            t_utc = self._clock.utc()
            number, op, outcome = last.number, last.op.value, last.outcome.value
            self._monitor.record(
                lambda rec: rec.write_event(
                    t_utc, "bench", number=number, action=op, outcome=outcome
                )
            )
        return snapshot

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

    With `demo`, the ground controls run against a simulated ground system and the bench
    against a simulated air unit (O15): no helper process, no remote command, and no
    application can start. The engine's own readers stay real. Without `demo`, an `SshTransport`
    exists only when the air unit is configured.

    Runs of the thermal page go to `<data_dir>/thermal`, and only when recording. The temperature
    page is read only when `thermal.page_url` is set and never in demo mode, because a demo must
    not reach the air unit.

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
    # The bench has its own handle on the same append-only file: each service writes from its
    # own worker thread, and one line is one write.
    bench_log = ActionLog(directory, clock=clock)
    apps: AppLauncher | None = None
    if demo:
        parts = demo_parts(cfg, clock=clock)
        controls = GroundControls(
            parts.cfg, clock=clock, readers=parts.readers, client=parts.client, log=log, demo=True
        )
        bench = BenchService(
            parts.cfg, clock=clock, transport=parts.transport, log=bench_log, demo=True
        )
    else:
        client = HelperClient(cfg.controls.launch, timeout_s=cfg.controls.helper_timeout_s)
        controls = GroundControls(cfg, clock=clock, readers=readers, client=client, log=log)
        apps = AppLauncher(cfg.launch, clock=clock, readers=readers)
        transport: Transport | None = None
        if air_unit_configured(cfg):
            transport = SshTransport(cfg.air_unit)
        bench = BenchService(cfg, clock=clock, transport=transport, log=bench_log)
    page: TemperaturePage | None = None
    if cfg.thermal.enabled and cfg.thermal.page_url and not demo:
        page = TemperaturePage(
            cfg.thermal.page_url,
            clock=clock,
            interval_s=cfg.thermal.page_interval_s,
            timeout_s=cfg.thermal.page_timeout_s,
        )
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
        bench=bench,
        run_dir=directory / "thermal" if record else None,
        temperature_page=page,
    )
