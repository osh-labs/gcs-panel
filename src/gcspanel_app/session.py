"""Runs the engine off the GUI thread and passes its snapshots to the GUI."""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal, Slot

from gcspanel.airunit.types import BenchOp
from gcspanel.config import Config, data_dir
from gcspanel.control.types import Action
from gcspanel.engine import (
    Command,
    Engine,
    EngineSnapshot,
    LaunchApp,
    Mark,
    RunBench,
    RunControl,
    SetBenchActive,
    SetControlsActive,
    SetManual,
    SetNote,
    SetPreflightActive,
    SetWindow,
    StartRun,
    StopRun,
)
from gcspanel.recorder import ExportResult, SessionFile, export_csv, list_sessions

_STOP_S = 1.8  # `stop` must return within 2 s
_LIST_INTERVAL_S = 5.0
_BENCH_CHANGES = (BenchOp.SET_POWER, BenchOp.SET_CHANNEL)


class Session(QObject):
    """The only GUI object that uses the core. Call its methods from the GUI thread.

    With `threaded=True`, one worker thread runs the engine and a second one does the file work, so
    that a long export does not hold up live data. With `threaded=False`, `pump` does both.

    Snapshots are passed on unchanged. A page judges from the state and the age of a stream whether
    the last known values in it are stale.
    """

    snapshot = Signal(object)  # EngineSnapshot
    exportFinished = Signal(object)  # ExportResult or an error string
    failed = Signal(str)  # the engine stopped on an unexpected error; no snapshot will follow

    # From the workers to the GUI thread. The public signals are emitted there, because a plain
    # function connected to a signal runs in the thread that emits it.
    _snapshotReady = Signal()
    _exportReady = Signal(object)
    _engineFailed = Signal(str)

    def __init__(self, engine: Engine, cfg: Config, *, threaded: bool = True) -> None:
        super().__init__()
        self._engine = engine
        self._threaded = threaded
        self._data_dir = data_dir(cfg)
        self._default_interval_ms = cfg.wfb.default_log_interval_ms
        self._stopping = threading.Event()
        self._engine_thread: threading.Thread | None = None
        self._file_thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._pending: EngineSnapshot | None = None  # not delivered yet; guarded by the lock
        self._rec_file: str | None = None  # kept when the recording ends early
        self._sessions: tuple[SessionFile, ...] = ()
        # One item per request, with None for the current session. "stop" ends the file worker.
        self._exports: queue.SimpleQueue[Path | None | str] = queue.SimpleQueue()
        self._snapshotReady.connect(self._deliver_snapshot, Qt.ConnectionType.QueuedConnection)
        self._exportReady.connect(self._deliver_export, Qt.ConnectionType.QueuedConnection)
        self._engineFailed.connect(self._deliver_failure, Qt.ConnectionType.QueuedConnection)

    def start(self) -> None:
        """Start the workers. Does nothing with `threaded=False`, or when called again."""
        if not self._threaded or self._engine_thread is not None or self._stopping.is_set():
            return
        # Daemon threads: one that outlasts `stop` cannot keep the process alive.
        self._engine_thread = threading.Thread(target=self._run_engine, name="engine", daemon=True)
        self._file_thread = threading.Thread(target=self._run_files, name="files", daemon=True)
        self._engine_thread.start()
        self._file_thread.start()

    def stop(self) -> None:
        """End the workers and close the engine. No signal is emitted afterwards."""
        if self._stopping.is_set():
            return
        self._stopping.set()
        self._exports.put("stop")
        if self._engine_thread is None:
            self._engine.close()
        deadline = time.monotonic() + _STOP_S
        for thread in (self._engine_thread, self._file_thread):
            if thread is not None:
                thread.join(max(0.0, deadline - time.monotonic()))

    def pump(self) -> None:
        """Do one engine step and the requested exports, and emit the results."""
        if self._threaded:
            raise RuntimeError("pump is only for threaded=False")
        if self._stopping.is_set():
            return
        self.snapshot.emit(self._step())
        while not self._exports.empty():
            request = self._exports.get()
            if not isinstance(request, str):
                self.exportFinished.emit(self._export(request))

    def mark(self) -> None:
        self._post(Mark())

    def set_note(self, number: int, note: str) -> None:
        self._post(SetNote(number, note))

    def set_window(self, minutes: int) -> None:
        self._post(SetWindow(minutes))

    def set_preflight_active(self, active: bool) -> None:
        self._post(SetPreflightActive(active))

    def set_manual(self, check_id: str, value: bool) -> None:
        self._post(SetManual(check_id, value))

    def run_control(self, action: str, index: int, override: bool) -> None:
        """Request a ground control. `index` -1 means none. An unknown action text is ignored."""
        try:
            chosen = Action(action)
        except ValueError:
            return
        self._post(RunControl(chosen, None if index < 0 else index, override))

    def set_controls_active(self, active: bool) -> None:
        self._post(SetControlsActive(active))

    def launch_app(self, name: str) -> None:
        self._post(LaunchApp(name))

    def bench_read(self) -> None:
        self._post(RunBench(BenchOp.READ))

    def bench_change(self, op: str, value: int) -> None:
        """Request a change of one writable key. Any other operation text is ignored."""
        try:
            chosen = BenchOp(op)
        except ValueError:
            return
        if chosen not in _BENCH_CHANGES:
            return
        self._post(RunBench(chosen, value))

    def bench_restore(self) -> None:
        self._post(RunBench(BenchOp.RESTORE))

    def set_bench_active(self, active: bool) -> None:
        self._post(SetBenchActive(active))

    def start_run(self) -> None:
        self._post(StartRun())

    def stop_run(self) -> None:
        self._post(StopRun())

    def request_export(self, session: Path | None) -> None:
        """Export a session file, or the current session for `None`, to `exports/` as CSV."""
        self._exports.put(session)

    def sessions(self) -> tuple[SessionFile, ...]:
        """Session files, newest first, the current one included.

        With `threaded=True` this is the list that the file worker read last. It reads the list
        every few seconds, but not during an export.
        """
        return self._sessions if self._threaded else list_sessions(self._data_dir)

    def _post(self, command: Command) -> None:
        self._engine.post(command)

    def _step(self) -> EngineSnapshot:
        snapshot = self._engine.step()
        if snapshot.link.rec_file is not None:
            self._rec_file = snapshot.link.rec_file
        return snapshot

    def _run_engine(self) -> None:
        try:
            while not self._stopping.is_set():
                snapshot = self._step()
                with self._lock:
                    notified = self._pending is not None
                    self._pending = snapshot
                if not notified:
                    self._snapshotReady.emit()
        except Exception as error:
            if not self._stopping.is_set():
                self._engineFailed.emit(type(error).__name__)
            raise  # prints the traceback
        finally:
            self._engine.close()

    def _run_files(self) -> None:
        while not self._stopping.is_set():
            self._sessions = list_sessions(self._data_dir)
            try:
                request = self._exports.get(timeout=_LIST_INTERVAL_S)
            except queue.Empty:
                continue
            if self._stopping.is_set() or isinstance(request, str):
                return
            result = self._export(request)
            if not self._stopping.is_set():
                self._exportReady.emit(result)

    def _export(self, session: Path | None) -> ExportResult | str:
        if session is None:
            if self._rec_file is None:
                return "Export failed: this session is not recorded"
            session = self._data_dir / "sessions" / self._rec_file
        out = self._data_dir / "exports" / f"{session.stem}.csv"
        # An export that is cut short must not look like a complete one.
        partial = out.with_name(f"{out.name}.part")
        try:
            result = export_csv(session, partial, default_interval_ms=self._default_interval_ms)
            partial.replace(out)
        except Exception as error:  # the caller waits for an answer, whatever went wrong
            # The text of an OSError would include the full path.
            reason = error.strerror if isinstance(error, OSError) else str(error)
            return f"Export failed: {reason or type(error).__name__}"
        return replace(result, out_path=out)

    @Slot()
    def _deliver_snapshot(self) -> None:
        with self._lock:
            snapshot, self._pending = self._pending, None
        if snapshot is not None and not self._stopping.is_set():
            self.snapshot.emit(snapshot)

    @Slot(object)
    def _deliver_export(self, result: ExportResult | str) -> None:
        if not self._stopping.is_set():
            self.exportFinished.emit(result)

    @Slot(str)
    def _deliver_failure(self, reason: str) -> None:
        if not self._stopping.is_set():
            self.failed.emit(reason)
