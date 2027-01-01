"""Command-line entry point: `monitor`, `preflight`, `sim`, and `export`.

Results go to standard output, and notices and errors to standard error. Exit codes: 0 for success,
1 when a preflight check is FAIL, 2 when a command cannot run.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import threading
from collections import Counter
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

from gcspanel import __version__
from gcspanel.clock import Clock, SystemClock
from gcspanel.config import Config, data_dir, load_config
from gcspanel.engine import CheckView, Engine, SetPreflightActive, build_engine
from gcspanel.mavlink.types import ArmedState, TelemetrySnapshot
from gcspanel.monitor import LinkSnapshot
from gcspanel.recorder import export_csv, list_sessions
from gcspanel.sim import mavlink_sender
from gcspanel.sim.mavlink_sender import MAV_SCENARIOS, MavSender, mav_scenario
from gcspanel.sim.scenarios import SCENARIOS, scenario
from gcspanel.sim.wfb_server import HOST, SimServer
from gcspanel.system.checks import CHECK_IDS, Status
from gcspanel.wfb.model import RxState

_LINE_INTERVAL_S = 1.0
_NO_VALUE = "-"
# In these states the snapshot still holds the last values, which are no longer true.
_NOT_CURRENT = (RxState.DISCONNECTED.value, RxState.STALE.value)


class _CommandError(Exception):
    """The command cannot run. The text is for the user."""


def main(
    argv: Sequence[str] | None = None,
    *,
    clock: Clock | None = None,
    stdout: TextIO | None = None,
) -> int:
    clock = SystemClock() if clock is None else clock
    out = sys.stdout if stdout is None else stdout
    try:
        args = _parser().parse_args(argv)
    except SystemExit as err:  # argparse has printed the help or the error
        return err.code if isinstance(err.code, int) else 2

    loaded = load_config(args.config)
    for warning in loaded.warnings:
        _notice(f"configuration: {warning}")
    run: Callable[[argparse.Namespace, Config, Clock, TextIO], int] = args.run
    try:
        return run(args, loaded.config, clock, out)
    except _CommandError as err:
        _notice(str(err))
        return 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gcspanel", description="Monitor a WFB-ng radio link. Changes no system state."
    )
    parser.add_argument("--version", action="version", version=f"gcspanel {__version__}")
    parser.add_argument("--config", type=Path, metavar="PATH", help="extra configuration file")
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    monitor = commands.add_parser("monitor", help="print the link state once per second")
    monitor.add_argument("--duration", type=_positive, metavar="S", help="stop after S seconds")
    monitor.add_argument("--no-record", action="store_true", help="do not write a session log")
    monitor.set_defaults(run=_monitor)

    preflight = commands.add_parser("preflight", help="run the preflight checks once")
    preflight.add_argument("--json", action="store_true", help="print one JSON object")
    preflight.set_defaults(run=_preflight)

    sim = commands.add_parser("sim", help="run a simulator")
    simulators = sim.add_subparsers(required=True, metavar="SIMULATOR")
    wfb = simulators.add_parser("wfb", help="serve simulated WFB-ng statistics on loopback")
    wfb.add_argument("--scenario", choices=SCENARIOS, default="clean")
    wfb.add_argument("--port", type=_port, metavar="N", help="0 picks a free port")
    wfb.add_argument("--key-set", choices=("26.11", "25.01"), default="26.11")
    wfb.add_argument("--speed", type=_positive, default=1.0, metavar="X", help="time factor")
    wfb.set_defaults(run=_sim_wfb)
    mavlink = simulators.add_parser("mavlink", help="send simulated MAVLink to a loopback port")
    mavlink.add_argument("--scenario", choices=MAV_SCENARIOS, default="disarmed")
    mavlink.add_argument("--port", type=_port, metavar="N", help="UDP port to send to")
    mavlink.add_argument("--speed", type=_positive, default=1.0, metavar="X", help="time factor")
    mavlink.set_defaults(run=_sim_mavlink)

    export = commands.add_parser("export", help="write a session log as CSV")
    source = export.add_mutually_exclusive_group()
    source.add_argument("--session", type=Path, metavar="PATH", help="session log to export")
    source.add_argument("--latest", action="store_true", help="newest session log (the default)")
    export.add_argument(
        "--out", type=Path, metavar="PATH", help="CSV file; default: beside the session log"
    )
    export.set_defaults(run=_export)
    return parser


def _positive(text: str) -> float:
    value = float(text)
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError("must be above zero")
    return value


def _port(text: str) -> int:
    value = int(text)
    if not 0 <= value <= 65535:
        raise argparse.ArgumentTypeError("must be from 0 to 65535")
    return value


def _notice(text: str) -> None:
    print(f"gcspanel: {text}", file=sys.stderr, flush=True)


def _reason(err: OSError) -> str:
    return err.strerror or type(err).__name__


def _engine(cfg: Config, clock: Clock, *, record: bool) -> Engine:
    try:
        return build_engine(cfg, clock=clock, record=record)
    except OSError as err:
        raise _CommandError(f"cannot write to the data directory: {_reason(err)}") from err


# monitor


def _monitor(args: argparse.Namespace, cfg: Config, clock: Clock, out: TextIO) -> int:
    recording = not args.no_record
    engine = _engine(cfg, clock, record=recording)
    try:
        start = clock.monotonic()
        next_line = start + _LINE_INTERVAL_S
        while True:
            snapshot = engine.step()
            link = snapshot.link
            if recording and not link.recording:
                recording = False
                _notice("the session log cannot be written; monitoring goes on without it")
            now = clock.monotonic()
            if now >= next_line:
                line = _link_line(link)
                if snapshot.telemetry is not None:
                    line = f"{line} | {_armed_text(snapshot.telemetry)}"
                try:
                    print(line, file=out, flush=True)
                except BrokenPipeError:  # the reader, for example `head`, has ended
                    # Otherwise Python sends the unsent text again at exit, and that fails too.
                    with suppress(BrokenPipeError):
                        out.close()
                    return 0
                # After a delay, skip the missed lines.
                next_line = max(next_line + _LINE_INTERVAL_S, now)
            if args.duration is not None and now - start >= args.duration:
                return 0
    except KeyboardInterrupt:
        return 0
    finally:
        engine.close()


def _link_line(link: LinkSnapshot) -> str:
    view = link.primary
    state = RxState.UNKNOWN.value if view is None else view.state
    current = view is not None and state not in _NOT_CURRENT
    metrics = view.metrics if view is not None and current else None
    best = view.best.entry if view is not None and view.best is not None and current else None

    bitrate = None if metrics is None else metrics.out_bitrate_bps
    fields = [
        f"{datetime.fromtimestamp(link.t_utc, UTC):%Y-%m-%dT%H:%M:%SZ}",
        f"{_plain(link.primary_id)}: {state}",
        f"loss before FEC {_percent(None if metrics is None else metrics.loss_before_fec)}",
        f"after FEC {_percent(None if metrics is None else metrics.loss_after_fec)}",
        f"recovered {_number(None if metrics is None else metrics.fec_recovered)}",
        f"bitrate {_NO_VALUE if bitrate is None else f'{bitrate / 1e6:.2f} Mbit/s'}",
        f"RSSI {_number(None if best is None else best.rssi_avg, ' dBm')}",
        f"SNR {_number(None if best is None else best.snr_avg, ' dB')}",
    ]
    if metrics is not None and metrics.interval_assumed:
        fields.append("interval assumed")
    fields += [
        f"{_plain(stream.stream_id)}: {stream.state}"
        for stream in link.streams
        if stream.stream_id != link.primary_id
    ]
    return " | ".join(fields)


def _armed_text(telemetry: TelemetrySnapshot) -> str:
    armed = telemetry.armed
    notes = []
    if armed.state is ArmedState.UNKNOWN:
        if armed.last_known.state is not ArmedState.UNKNOWN:
            notes.append(f"last known {armed.last_known.state.value}")
        if not telemetry.listener_ok:
            notes.append(telemetry.listener_detail)
    return f"armed state: {armed.state.value}" + (f" ({'; '.join(notes)})" if notes else "")


def _percent(fraction: float | None) -> str:
    return _NO_VALUE if fraction is None else f"{fraction * 100:.2f} %"


def _number(value: int | None, unit: str = "") -> str:
    return _NO_VALUE if value is None else f"{value}{unit}"


def _plain(text: str) -> str:
    """Text from outside, without control characters that a terminal would act on."""
    return "".join(char if " " <= char <= "~" else "?" for char in text)


# preflight


def _preflight(args: argparse.Namespace, cfg: Config, clock: Clock, out: TextIO) -> int:
    # No check uses telemetry, and a running panel needs the port.
    cfg = replace(cfg, mavlink=replace(cfg.mavlink, enabled=False))
    engine = _engine(cfg, clock, record=False)
    try:
        views = _run_checks_once(engine, cfg, clock)
    except KeyboardInterrupt:
        raise _CommandError("interrupted before the checks were complete") from None
    finally:
        engine.close()

    counts = Counter(view.result.status for view in views)
    if args.json:
        report = {
            "checks": [
                {
                    "id": view.result.check_id,
                    "label": view.result.label,
                    "status": view.result.status.value,
                    "value": view.result.value,
                    "detail": view.result.detail,
                    "utc": view.result.ran_utc,
                    "stale": view.stale,
                }
                for view in views
            ],
            "summary": {status.value: counts[status] for status in Status},
        }
        print(json.dumps(report, indent=2), file=out)
    else:
        for view in views:
            result = view.result
            detail = f" ({_plain(result.detail)})" if result.detail else ""
            stale = " [stale]" if view.stale else ""
            print(
                f"{result.status.value:<8}{result.label}: {_plain(result.value)}{detail}{stale}",
                file=out,
            )
        summary = ", ".join(f"{counts[status]} {status.value}" for status in Status)
        print(f"{counts[Status.PASS]} of {len(views)} checks passed: {summary}", file=out)
    return 1 if counts[Status.FAIL] else 0


def _run_checks_once(engine: Engine, cfg: Config, clock: Clock) -> tuple[CheckView, ...]:
    # Two checks need the statistics feed, so it gets a limited time to deliver first.
    link_deadline = clock.monotonic() + cfg.wfb.stale_after_s
    while clock.monotonic() < link_deadline:
        link = engine.step().link
        if link.last_record_age_s is not None and link.wfb_version is not None:
            break

    engine.post(SetPreflightActive(True))
    # No check starts more than two commands.
    limit_s = 5.0 + 2 * len(CHECK_IDS) * cfg.preflight.command_timeout_s
    deadline = clock.monotonic() + limit_s
    while clock.monotonic() < deadline:
        views = engine.step().preflight
        if views:
            return views
    raise _CommandError("the preflight checks did not complete")


# sim


def _sim_wfb(args: argparse.Namespace, cfg: Config, clock: Clock, out: TextIO) -> int:
    port = cfg.sim.wfb_port if args.port is None else args.port
    steps = scenario(args.scenario, key_set=args.key_set, start_utc=clock.utc())
    failed = threading.Event()
    failures: list[str] = []

    def thread_failed(hook: threading.ExceptHookArgs) -> None:
        # The player listens again after a simulated restart, and only it sees that fail.
        err = hook.exc_value
        failures.append(_reason(err) if isinstance(err, OSError) else hook.exc_type.__name__)
        failed.set()

    previous_hook = threading.excepthook
    threading.excepthook = thread_failed
    try:
        try:
            server = SimServer(port, steps, key_set=args.key_set, speed=args.speed)
            server.start()
        except ValueError as err:
            raise _CommandError(str(err)) from err
        except OSError as err:
            raise _CommandError(f"cannot listen on {HOST}:{port}: {_reason(err)}") from err
        try:
            print(
                f"simulated WFB-ng statistics, scenario {args.scenario}, on {HOST}:{server.port}",
                file=out,
                flush=True,
            )
            failed.wait()
        except KeyboardInterrupt:
            return 0
        finally:
            server.stop()
        raise _CommandError(f"the simulator stopped: {failures[0]}")
    finally:
        threading.excepthook = previous_hook


def _sim_mavlink(args: argparse.Namespace, cfg: Config, clock: Clock, out: TextIO) -> int:
    port = cfg.sim.mavlink_port if args.port is None else args.port
    steps = mav_scenario(
        args.scenario,
        vehicle=(cfg.mavlink.vehicle_sysid, cfg.mavlink.vehicle_compid),
        radio=(cfg.mavlink.radio_sysid, cfg.mavlink.radio_compid),
    )
    target = f"{mavlink_sender.HOST}:{port}"
    try:
        sender = MavSender(port, steps, speed=args.speed)
        print(
            f"simulated MAVLink, scenario {args.scenario}, to {target}",
            file=out,
            flush=True,
        )
        sender.run()
    except KeyboardInterrupt:
        pass
    except ValueError as err:
        raise _CommandError(str(err)) from err
    except OSError as err:
        raise _CommandError(f"cannot send to {target}: {_reason(err)}") from err
    return 0


# export


def _export(args: argparse.Namespace, cfg: Config, clock: Clock, out: TextIO) -> int:
    session: Path | None = args.session
    if session is None:
        sessions = list_sessions(data_dir(cfg))
        if not sessions:
            raise _CommandError("there is no session log to export")
        session = sessions[0].path
    try:
        target: Path = session.with_suffix(".csv") if args.out is None else args.out
        result = export_csv(session, target, default_interval_ms=cfg.wfb.default_log_interval_ms)
    except OSError as err:
        where = f"{err.filename}: " if err.filename else ""
        raise _CommandError(f"cannot export: {where}{_reason(err)}") from err
    except ValueError as err:
        raise _CommandError(f"cannot export: {err}") from err
    print(result.out_path, file=out)
    print(
        f"{result.rows} rows, {result.markers} markers, {result.skipped_lines} lines skipped",
        file=out,
    )
    return 0
