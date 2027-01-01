"""Soak test: run the real panel against the simulator and measure memory growth (PRD N-4).

Usage: uv run python tools/soak.py --minutes 60 --warmup 10 --out PATH
    [--scenario clean] [--mavlink]

The window runs offscreen in this process, with its threaded session, at real rate. The simulator
runs in a child process, so its memory and CPU time are not measured. Exit codes: 0 for PASS, 1 for
FAIL, 2 when the run is not valid as a measurement.

Telemetry is off by default. `--mavlink` turns it on and starts a second simulator, which sends the
`disarmed` MAVLink scenario to a free loopback port.

Like the panel, this tool refuses to run as root. In a container where only root is available, start
it as an unprivileged user; `docs/validation/README.md` has the command.

The log is meant to be published. It must not hold a host name, a user name, or a path.
"""

from __future__ import annotations

import argparse
import importlib
import math
import os
import platform
import re
import select
import signal
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from importlib import metadata
from pathlib import Path
from typing import Any, TextIO

from gcspanel.config import load_config
from gcspanel.engine import EngineSnapshot, build_engine
from gcspanel.sim.mavlink_sender import REFUSED_UDP_PORTS
from gcspanel.sim.scenarios import SCENARIOS

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("gcspanel", "PySide6-Essentials", "pyqtgraph", "numpy", "pymavlink")

LIMIT_MB_PER_HOUR = 1.0
N4_MINUTES = 60.0
N4_WARMUP = 10.0

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_ERROR = 2

_NO_DATA_LIMIT_S = 30.0  # longer than any pause in a scenario
_SIM_START_S = 20.0
_SIMULATOR = "import sys; from gcspanel.cli import main; sys.exit(main(sys.argv[1:]))"


class SoakError(Exception):
    """The run is not valid as a measurement. The text goes to the log, so it holds no path."""


@dataclass(frozen=True)
class Sample:
    elapsed_s: float
    rss_kb: int  # units of 1024 bytes, as in /proc
    cpu_s: float


@dataclass(frozen=True)
class Summary:
    samples: int  # after the warm-up
    slope_mb_per_hour: float
    cpu_percent: float

    @property
    def passed(self) -> bool:
        return self.slope_mb_per_hour < LIMIT_MB_PER_HOUR


def summarize(samples: Sequence[Sample], warmup_s: float) -> Summary:
    """Fit a least-squares line to the resident memory after the warm-up."""
    used = [sample for sample in samples if sample.elapsed_s >= warmup_s]
    if len(used) < 2 or used[-1].elapsed_s <= used[0].elapsed_s:
        raise SoakError("fewer than two samples after the warm-up")
    mean_t = math.fsum(sample.elapsed_s for sample in used) / len(used)
    mean_rss = math.fsum(sample.rss_kb for sample in used) / len(used)
    covariance = math.fsum((s.elapsed_s - mean_t) * (s.rss_kb - mean_rss) for s in used)
    variance = math.fsum((s.elapsed_s - mean_t) ** 2 for s in used)
    kb_per_s = covariance / variance
    span = used[-1].elapsed_s - used[0].elapsed_s
    return Summary(
        samples=len(used),
        slope_mb_per_hour=kb_per_s * 3600 * 1024 / 1e6,
        cpu_percent=(used[-1].cpu_s - used[0].cpu_s) / span * 100,
    )


def exit_code(summary: Summary) -> int:
    return EXIT_PASS if summary.passed else EXIT_FAIL


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse(argv)
    if os.geteuid() == 0:
        print(
            "soak: refusing to run as root, like the panel; see docs/validation/README.md",
            file=sys.stderr,
        )
        return EXIT_ERROR
    try:
        log = args.out.open("w", encoding="utf-8")
    except OSError as error:
        print(f"soak: cannot write the log: {error.strerror}", file=sys.stderr)
        return EXIT_ERROR
    with log:
        try:
            _write_header(log, args)
            summary = summarize(_run(log, args), args.warmup * 60)
        except SoakError as error:
            reason = str(error)
        except Exception as error:  # a crash must not end with the exit code of FAIL
            traceback.print_exc()
            reason = f"unexpected {type(error).__name__}"
        else:
            _write_summary(log, args, summary)
            return exit_code(summary)
        _line(log, "")
        _line(log, "# summary")
        _line(log, f"RESULT: ERROR ({reason})")
        print(f"soak: {reason}", file=sys.stderr)
        return EXIT_ERROR


def _parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="soak.py", description="Measure memory growth (N-4)")
    parser.add_argument("--minutes", type=_positive, default=N4_MINUTES)
    parser.add_argument("--warmup", type=_positive, default=N4_WARMUP, metavar="MINUTES")
    parser.add_argument("--interval", type=_positive, default=10.0, metavar="SECONDS")
    parser.add_argument("--scenario", choices=SCENARIOS, default="clean")
    parser.add_argument(
        "--mavlink", action="store_true", help="also run telemetry, from simulated MAVLink"
    )
    parser.add_argument("--out", type=Path, required=True, metavar="PATH", help="log file")
    args = parser.parse_args(argv)
    if args.warmup >= args.minutes:
        parser.error("--warmup must be shorter than --minutes")
    return args


def _positive(text: str) -> float:
    value = float(text)
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError("must be above zero")
    return value


# log


def _line(log: TextIO, text: str) -> None:
    print(text, file=log, flush=True)


def _write_header(log: TextIO, args: argparse.Namespace) -> None:
    _line(log, "# gcspanel soak, tested against simulator")
    # --out is left out, because it is a path.
    _line(
        log,
        f"arguments: --minutes {args.minutes:g} --warmup {args.warmup:g}"
        f" --interval {args.interval:g} --scenario {args.scenario}"
        f"{' --mavlink' if args.mavlink else ''}",
    )
    _line(log, f"python: {platform.python_version()}")
    for name in PACKAGES:
        _line(log, f"{name}: {_version(name)}")
    _line(log, f"git_sha: {_git_sha()}")
    _line(log, "")
    _line(log, "# samples")
    _line(log, "elapsed_s,rss_kb,cpu_s")


def _write_summary(log: TextIO, args: argparse.Namespace, summary: Summary) -> None:
    _line(log, "")
    _line(log, "# summary")
    _line(log, f"samples_after_warmup: {summary.samples}")
    _line(log, f"slope_mb_per_hour: {summary.slope_mb_per_hour:.3f}")
    _line(
        log,
        f"cpu_percent_of_one_core: {summary.cpu_percent:.2f}"
        " (build container, not the target machine)",
    )
    if args.minutes < N4_MINUTES or args.warmup < N4_WARMUP:
        _line(log, "note: shorter than the run that N-4 asks for; not evidence for it")
    _line(log, f"RESULT: {'PASS' if summary.passed else 'FAIL'}")


def _version(package: str) -> str:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return "not installed"


def _git_sha() -> str:
    """The commit, with `-dirty` when tracked files differ from it."""
    # The checkout may belong to another user than the unprivileged one that runs the soak.
    command = ["git", "-c", f"safe.directory={ROOT}", "describe", "--always", "--dirty"]
    command += ["--abbrev=40", "--exclude=*"]
    try:
        done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return done.stdout.strip() if done.returncode == 0 else "unknown"


# run


def _run(log: TextIO, args: argparse.Namespace) -> list[Sample]:
    with tempfile.TemporaryDirectory(prefix="gcspanel-soak-") as name:
        scratch = Path(name)
        with _simulator(scratch, "wfb", "--scenario", args.scenario, "--port", "0") as wfb:
            port = _simulator_port(wfb)
            if not args.mavlink:
                return _run_panel(log, args, scratch, [wfb], port, None)
            mavlink_port = _free_udp_port()
            options = ("--scenario", "disarmed", "--port", str(mavlink_port))
            with _simulator(scratch, "mavlink", *options) as mavlink:
                return _run_panel(log, args, scratch, [wfb, mavlink], port, mavlink_port)


@contextmanager
def _simulator(scratch: Path, *arguments: str) -> Iterator[subprocess.Popen[str]]:
    # The scratch directory as home and working directory keeps local configuration files out.
    simulator = subprocess.Popen(
        [sys.executable, "-c", _SIMULATOR, "sim", *arguments],
        stdout=subprocess.PIPE,
        text=True,
        cwd=scratch,
        env={"HOME": str(scratch), "PATH": os.environ.get("PATH", "")},
    )
    try:
        yield simulator
    finally:
        simulator.terminate()
        try:
            simulator.wait(10)
        except subprocess.TimeoutExpired:
            simulator.kill()
            simulator.wait()


def _free_udp_port() -> int:
    """A port for the panel to listen on. If another program takes it first, the run is an error."""
    while True:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port: int = sock.getsockname()[1]
        if port not in REFUSED_UDP_PORTS:
            return port


def _simulator_port(simulator: subprocess.Popen[str]) -> int:
    assert simulator.stdout is not None
    ready, _, _ = select.select([simulator.stdout], [], [], _SIM_START_S)
    match = re.search(r":(\d+)$", simulator.stdout.readline().strip()) if ready else None
    if match is None:
        raise SoakError("the simulator did not start")
    return int(match[1])


def _rss_kb() -> int:
    pages = int(Path("/proc/self/statm").read_text(encoding="ascii").split()[1])
    return pages * os.sysconf("SC_PAGE_SIZE") // 1024


def _run_panel(
    log: TextIO,
    args: argparse.Namespace,
    scratch: Path,
    simulators: Sequence[subprocess.Popen[str]],
    port: int,
    mavlink_port: int | None,
) -> list[Sample]:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"  # before Qt is imported
    # Imported by name, so that mypy also passes in the core environment, which has no PySide6.
    qt_core: Any = importlib.import_module("PySide6.QtCore")
    qt_widgets: Any = importlib.import_module("PySide6.QtWidgets")
    panel: Any = importlib.import_module("gcspanel_app.app")
    session_module: Any = importlib.import_module("gcspanel_app.session")
    theme: Any = importlib.import_module("gcspanel_app.theme")

    loaded = load_config(env={"HOME": str(scratch)}, cwd=scratch)
    config = replace(
        loaded.config,
        wfb=replace(loaded.config.wfb, port=port),
        paths=replace(loaded.config.paths, data_dir=str(scratch / "data")),
        mavlink=replace(
            loaded.config.mavlink,
            enabled=mavlink_port is not None,
            listen_port=mavlink_port or loaded.config.mavlink.listen_port,
        ),
    )
    app = qt_widgets.QApplication(["soak"])
    theme.apply_theme(app)
    session = session_module.Session(build_engine(config), config)

    samples: list[Sample] = []
    problems: list[str] = []
    start = last_data = last_heartbeat = time.monotonic()

    def fail(reason: str) -> None:
        problems.append(reason)
        app.quit()

    def on_snapshot(snap: EngineSnapshot) -> None:
        nonlocal last_data, last_heartbeat
        age = snap.link.last_record_age_s
        if age is not None:
            last_data = max(last_data, time.monotonic() - age)
        heartbeat_age = None if snap.telemetry is None else snap.telemetry.armed.heartbeat_age_s
        if heartbeat_age is not None:
            last_heartbeat = max(last_heartbeat, time.monotonic() - heartbeat_age)
        if not snap.link.recording:
            fail("the session log is not being written")

    def on_sample() -> None:
        now = time.monotonic()
        sample = Sample(now - start, _rss_kb(), time.process_time())
        samples.append(sample)
        _line(log, f"{sample.elapsed_s:.1f},{sample.rss_kb},{sample.cpu_s:.2f}")
        # A panel without data uses little memory, so a pass would mean nothing.
        if any(simulator.poll() is not None for simulator in simulators):
            fail("a simulator stopped")
        elif now - last_data > _NO_DATA_LIMIT_S:
            fail("the panel received no data")
        elif mavlink_port is not None and now - last_heartbeat > _NO_DATA_LIMIT_S:
            fail("the panel received no MAVLink heartbeat")
        elif sample.elapsed_s + args.interval / 2 >= args.minutes * 60:
            app.quit()

    # A Python signal handler runs when Qt next calls into Python, here at most one snapshot later.
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, lambda _number, _frame: fail("interrupted"))
    timer = qt_core.QTimer()
    timer.setTimerType(qt_core.Qt.TimerType.PreciseTimer)
    timer.timeout.connect(on_sample)
    try:
        window = panel.build_window(replace(loaded, config=config), session)
        session.snapshot.connect(on_snapshot)
        session.failed.connect(lambda reason: fail(f"the engine stopped: {reason}"))
        session.start()
        window.show()
        on_sample()
        timer.start(round(args.interval * 1000))
        app.exec()
        timer.stop()
    finally:
        session.stop()
    if last_data == start:
        fail("the panel received no data")
    if mavlink_port is not None and last_heartbeat == start:
        fail("the panel received no MAVLink heartbeat")
    if problems:
        raise SoakError(problems[0])
    return samples


if __name__ == "__main__":
    sys.exit(main())
