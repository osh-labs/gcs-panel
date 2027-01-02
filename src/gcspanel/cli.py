"""Command-line entry point: `monitor`, `preflight`, `thermal`, `sim`, and `export`.

`thermal log` records one thermal run and prints its samples, `thermal runs` lists the saved runs,
and `thermal stats` prints their statistics. `sim temperature` serves a simulated temperature page.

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
from gcspanel.engine import (
    CheckView,
    Engine,
    EngineSnapshot,
    SetPreflightActive,
    StartRun,
    StopRun,
    build_engine,
)
from gcspanel.mavlink.types import ArmedState, TelemetrySnapshot
from gcspanel.monitor import LinkSnapshot
from gcspanel.recorder import export_csv, list_sessions
from gcspanel.sim import mavlink_sender, temperature_page
from gcspanel.sim.mavlink_sender import MAV_SCENARIOS, MavSender, mav_scenario
from gcspanel.sim.scenarios import SCENARIOS, scenario
from gcspanel.sim.temperature_page import TemperaturePageServer, ramp
from gcspanel.sim.wfb_server import HOST, SimServer
from gcspanel.system.checks import CHECK_IDS, Status
from gcspanel.thermal.runlog import list_runs, load_run
from gcspanel.thermal.stats import run_stats
from gcspanel.thermal.types import Run, RunStats, ThermalSample, ThermalSnapshot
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

    thermal = commands.add_parser("thermal", help="record and read thermal runs")
    thermal_commands = thermal.add_subparsers(required=True, metavar="ACTION")
    log = thermal_commands.add_parser("log", help="record a run and print one line per sample")
    log.add_argument("--label", default="", metavar="TEXT", help="label of the run")
    log.add_argument("--duration", type=_positive, metavar="S", help="stop after S seconds")
    log.set_defaults(run=_thermal_log)
    runs = thermal_commands.add_parser("runs", help="list the saved runs")
    runs.set_defaults(run=_thermal_runs)
    stats = thermal_commands.add_parser("stats", help="print the statistics of saved runs")
    stats.add_argument("names", nargs="*", metavar="NAME", help="file name of a run")
    stats.add_argument("--latest", action="store_true", help="newest run (the default)")
    stats.set_defaults(run=_thermal_stats)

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
    temperature = simulators.add_parser(
        "temperature", help="serve a simulated temperature page on loopback"
    )
    temperature.add_argument(
        "--port", type=_port, default=0, metavar="N", help="0 picks a free port"
    )
    temperature.set_defaults(run=_sim_temperature)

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
    cfg = _without_thermal(cfg)  # it shows no thermal value, so it makes no request to the page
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
    # No check uses the temperature page either.
    cfg = _without_thermal(replace(cfg, mavlink=replace(cfg.mavlink, enabled=False)))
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


def _without_thermal(cfg: Config) -> Config:
    return replace(cfg, thermal=replace(cfg.thermal, enabled=False))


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
        air=(cfg.thermal.air_sysid, cfg.thermal.air_compid),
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


def _sim_temperature(args: argparse.Namespace, cfg: Config, clock: Clock, out: TextIO) -> int:
    start = clock.monotonic()
    server = TemperaturePageServer(args.port, lambda: ramp(clock.monotonic() - start))
    try:
        server.start()
    except OSError as err:
        target = f"{temperature_page.HOST}:{args.port}"
        raise _CommandError(f"cannot listen on {target}: {_reason(err)}") from err
    try:
        print(f"simulated temperature page, ramp, on {server.url}", file=out, flush=True)
        print(f'set thermal.page_url = "{server.url}" to read it', file=out, flush=True)
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


# thermal


def _thermal_log(args: argparse.Namespace, cfg: Config, clock: Clock, out: TextIO) -> int:
    if not cfg.thermal.enabled:
        raise _CommandError("thermal.enabled is false in the configuration")
    if not cfg.mavlink.enabled:
        _notice("MAVLink is disabled in the configuration; the run has no telemetry values")
    engine = _engine(cfg, clock, record=True)
    try:
        return _record_run(engine, args, cfg, clock, out)
    finally:
        engine.close()


def _record_run(
    engine: Engine, args: argparse.Namespace, cfg: Config, clock: Clock, out: TextIO
) -> int:
    snapshot = engine.step()
    telemetry = snapshot.telemetry
    if telemetry is not None and not telemetry.listener_ok:
        raise _CommandError(
            f"the MAVLink listener cannot use UDP port {cfg.mavlink.listen_port}"
            f" ({_plain(telemetry.listener_detail)}); is another panel running?"
        )
    engine.post(StartRun(args.label))
    start = clock.monotonic()
    seen_seq: int | None = None
    started = False
    try:
        while True:
            snapshot = engine.step()
            thermal = _thermal_of(snapshot)
            if thermal.run.active:
                started = True
            if thermal.sample is not None and thermal.plot.data_seq != seen_seq:
                seen_seq = thermal.plot.data_seq
                if started:
                    print(_sample_line(thermal.sample), file=out, flush=True)
            if thermal.run.error or (started and not thermal.run.active):
                break  # an error, or the run reached its greatest length
            if args.duration is not None and clock.monotonic() - start >= args.duration:
                engine.post(StopRun())
                snapshot = engine.step()
                break
    except KeyboardInterrupt:
        engine.post(StopRun())
        snapshot = engine.step()
    view = _thermal_of(snapshot).run
    if view.error:
        raise _CommandError(f"the run failed: {_plain(view.error)}")
    print(f"run file: {_plain(view.file or _NO_VALUE)}", file=out)
    print(f"rows: {view.rows}", file=out)
    if view.stats is not None:
        for line in _stats_lines(view.stats):
            print(line, file=out)
    return 0


def _thermal_of(snapshot: EngineSnapshot) -> ThermalSnapshot:
    thermal = snapshot.thermal
    if thermal is None:
        raise _CommandError("thermal.enabled is false in the configuration")
    return thermal


def _sample_line(sample: ThermalSample) -> str:
    source = f" ({sample.air_temp_src})" if sample.air_temp_src else ""
    fields = [
        f"{datetime.fromtimestamp(sample.t_utc, UTC):%Y-%m-%dT%H:%M:%SZ}",
        f"since power-on {_fixed(sample.since_up_s, 1, ' s')}",
        f"air {_fixed(sample.air_temp_c, 2, ' C')}{source}",
        f"radio {_fixed(sample.radio_temp_c, 2, ' C')}",
        f"heartbeat age {_fixed(sample.fc_hb_age_s, 1, ' s')}",
        f"loss after FEC {_fixed(sample.loss_after_pct, 2, ' %')}",
        f"5 V {_fixed(sample.fc_vcc_v, 3, ' V')}",
    ]
    if sample.dropout is True:
        fields.append("DROPOUT")
    return " | ".join(fields)


def _fixed(value: float | None, decimals: int, unit: str = "") -> str:
    return _NO_VALUE if value is None else f"{value:.{decimals}f}{unit}"


def _stats_lines(stats: RunStats) -> list[str]:
    return [
        f"samples: {stats.samples}, duration {_fixed(stats.duration_s, 1, ' s')}",
        f"peak air temperature: {_fixed(stats.peak_temp_c, 2, ' C')}"
        f" at {_fixed(stats.peak_at_s, 1, ' s')}",
        f"first dropout: at {_fixed(stats.first_dropout_at_s, 1, ' s')},"
        f" air temperature {_fixed(stats.temp_at_first_dropout_c, 2, ' C')}",
        f"dropouts: {stats.dropout_count}, total {stats.dropout_total_s:.1f} s",
        f"lowest 5 V: {_fixed(stats.min_vcc_v, 3, ' V')}",
        f"flight controller restarts: {stats.fc_reboots}",
    ]


def _run_dir(cfg: Config) -> Path:
    return data_dir(cfg) / "thermal"


def _load(path: Path) -> Run:
    try:
        return load_run(path)
    except OSError as err:
        raise _CommandError(f"cannot read the run {path.name}: {_reason(err)}") from err


def _thermal_runs(args: argparse.Namespace, cfg: Config, clock: Clock, out: TextIO) -> int:
    for found in list_runs(_run_dir(cfg)):
        run = _load(found.path)
        stats = run_stats(run.samples, cfg.thermal)
        started = (
            _NO_VALUE
            if found.started_utc is None
            else f"{datetime.fromtimestamp(found.started_utc, UTC):%Y-%m-%dT%H:%M:%SZ}"
        )
        print(
            f"{_plain(found.name)} | {_plain(found.label)} | {started}"
            f" | {_fixed(stats.duration_s, 1, ' s')} | peak {_fixed(stats.peak_temp_c, 2, ' C')}",
            file=out,
        )
    return 0


def _thermal_stats(args: argparse.Namespace, cfg: Config, clock: Clock, out: TextIO) -> int:
    directory = _run_dir(cfg)
    names: list[str] = list(args.names)
    paths: list[Path] = []
    for name in names:
        if not name or name in (".", "..") or "/" in name or "\\" in name:
            raise _CommandError(f"not a plain file name: {_plain(name)}")
        path = directory / name
        if not path.is_file():
            raise _CommandError(f"there is no run {_plain(name)}")
        paths.append(path)
    if args.latest or not names:
        runs = list_runs(directory)
        if not runs:
            raise _CommandError("there is no thermal run")
        paths.insert(0, runs[0].path)
    for index, path in enumerate(paths):
        run = _load(path)
        if index:
            print("", file=out)
        print(f"{_plain(run.file.name)}: {_plain(run.file.label)}", file=out)
        for line in _stats_lines(run_stats(run.samples, cfg.thermal)):
            print(f"  {line}", file=out)
        if run.skipped_lines:
            print(f"  lines skipped: {run.skipped_lines}", file=out)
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
