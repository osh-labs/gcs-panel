"""The one path that the CLI and the GUI share: commands and events in, snapshots out."""

from __future__ import annotations

import platform
import queue
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from gcspanel.clock import Clock, SystemClock
from gcspanel.config import Config, data_dir
from gcspanel.monitor import LinkMonitor, LinkSnapshot
from gcspanel.recorder import SessionRecorder
from gcspanel.system.checks import CheckResult, LinkFacts, run_checks
from gcspanel.system.readers import Readers, SystemReaders
from gcspanel.wfb.client import StatsClient

MANUAL_CHECKS: tuple[str, ...] = ("antennas",)


@dataclass(frozen=True)
class CheckView:
    result: CheckResult
    age_s: float
    stale: bool


@dataclass(frozen=True)
class EngineSnapshot:
    """`preflight` is empty until the first run is complete."""

    link: LinkSnapshot
    preflight: tuple[CheckView, ...]
    preflight_active: bool
    manual: Mapping[str, bool]
    host: str  # display only; never logged
    telemetry: object | None = None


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


Command = Mark | SetNote | SetWindow | SetPreflightActive | SetManual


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
    ) -> None:
        self._cfg = cfg
        self._clock = clock
        self._client = client
        self._readers = readers
        self._monitor = LinkMonitor(cfg, clock=clock, recorder=recorder)
        self._host = platform.node()
        self._data_path = str(data_dir(cfg))
        self._commands: queue.SimpleQueue[Command] = queue.SimpleQueue()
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
        self._commands.put(command)

    def step(self, timeout_s: float = 0.1) -> EngineSnapshot:
        """Apply commands, wait at most `timeout_s` for data, and return the state.

        A connection attempt may take up to `wfb.connect_timeout_s` instead.
        """
        self._apply_commands()
        for event in self._client.poll(timeout_s):
            self._monitor.handle(event)
        link = self._monitor.tick()
        self._collect_preflight()
        self._start_preflight(link)
        return EngineSnapshot(
            link=link,
            preflight=tuple(self._check_view(result, link.t_mono) for result in self._results),
            preflight_active=self._active,
            manual=MappingProxyType(dict(self._manual)),
            host=self._host,
        )

    def close(self) -> None:
        """Apply the remaining commands, then end the connection and the session log.

        Does not wait for a preflight run in progress. Its thread cannot keep the process alive.
        """
        if self._closed:
            return
        self._apply_commands()
        self._closed = True
        self._client.close()
        self._monitor.close()

    def _apply_commands(self) -> None:
        while True:
            try:
                command = self._commands.get_nowait()
            except queue.Empty:
                return
            self._apply(command)

    def _apply(self, command: Command) -> None:
        match command:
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


def build_engine(cfg: Config, *, clock: Clock | None = None, record: bool = True) -> Engine:
    """An engine for the configured service and this computer.

    Raises `OSError` when the data directory or the session file cannot be created.
    """
    clock = SystemClock() if clock is None else clock
    directory = data_dir(cfg)
    directory.mkdir(parents=True, exist_ok=True)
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
        recorder=SessionRecorder(directory, clock=clock) if record else None,
        readers=SystemReaders(timeout_s=cfg.preflight.command_timeout_s),
    )
