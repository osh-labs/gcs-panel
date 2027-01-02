"""Read the panel's CPU use from /proc, the same way each time (N-5).

Usage: python tools/cpu_probe.py [--pid PID] [--seconds 60] [--limit 5.0]

Without `--pid` the probe finds the panel: the one process whose command line runs `gcspanel-gui`
or `-m gcspanel_app.app`. It reads the process and thread CPU times at the start and after the
given time, and prints the use in % of one core. It changes nothing and needs no root access.

The output is meant to be published after a look: it names no host, user, path, or process id.

Exit codes: 0 under the limit, 1 at or over it, 2 when it cannot measure.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

PROC = Path("/proc")
ENV_KEYS = ("QT_QPA_PLATFORM", "QT_SCALE_FACTOR", "XDG_SESSION_TYPE")
MAX_THREAD_ROWS = 8
PANEL_SCRIPT = "gcspanel-gui"
PANEL_MODULE = "gcspanel_app.app"
# Fields of /proc/<pid>/stat after the name: state is field 3, utime 14, stime 15.
_UTIME = 14 - 3
_STIME = 15 - 3


class ProbeError(Exception):
    """The probe cannot measure; the message is one line for standard error."""


@dataclass(frozen=True)
class Stat:
    name: str
    ticks: int  # user and system time, in clock ticks


@dataclass(frozen=True)
class Reading:
    total: Stat
    threads: dict[str, Stat]  # by thread id


@dataclass(frozen=True)
class Usage:
    seconds: float
    total_pct: float
    threads: list[tuple[str, float]]  # by name, largest first


def parse_stat(data: bytes) -> Stat:
    """Parse one `stat` record. The name may hold spaces and parentheses: split at the last `)`."""
    start = data.find(b"(")
    end = data.rfind(b")")
    if start < 0 or end < start:
        raise ValueError("no name in stat record")
    fields = data[end + 1 :].split()
    if len(fields) <= _STIME:
        raise ValueError("stat record too short")
    name = data[start + 1 : end].decode("utf-8", errors="replace")
    return Stat(name, int(fields[_UTIME]) + int(fields[_STIME]))


def parse_cmdline(data: bytes) -> list[str]:
    return [part.decode("utf-8", errors="replace") for part in data.split(b"\0") if part]


def parse_environ(data: bytes, keys: Sequence[str] = ENV_KEYS) -> dict[str, str]:
    """Return the listed keys only; nothing else of the environment is kept."""
    found: dict[str, str] = {}
    for entry in data.split(b"\0"):
        key, sep, value = entry.partition(b"=")
        name = key.decode("utf-8", errors="replace")
        if sep and name in keys:
            found[name] = value.decode("utf-8", errors="replace")
    return found


def is_panel(argv: Sequence[str]) -> bool:
    """True for the panel itself, not for a launcher such as `uv run gcspanel-gui`."""
    if any(os.path.basename(arg) == PANEL_SCRIPT for arg in argv[:2]):
        return True
    return any(a == "-m" and b == PANEL_MODULE for a, b in zip(argv, argv[1:], strict=False))


def find_panel(root: Path = PROC) -> int:
    found: list[int] = []
    for entry in root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            argv = parse_cmdline((entry / "cmdline").read_bytes())
        except OSError:
            continue
        if is_panel(argv):
            found.append(int(entry.name))
    if not found:
        raise ProbeError("no panel process found; start the panel or give --pid")
    if len(found) > 1:
        raise ProbeError("more than one panel process found; give --pid")
    return found[0]


def read(root: Path, pid: int) -> Reading:
    base = root / str(pid)
    try:
        total = parse_stat((base / "stat").read_bytes())
        tids = [entry.name for entry in (base / "task").iterdir() if entry.name.isdigit()]
    except (OSError, ValueError) as error:
        raise ProbeError("the process cannot be read; it may have ended") from error
    threads: dict[str, Stat] = {}
    for tid in tids:
        try:
            threads[tid] = parse_stat((base / "task" / tid / "stat").read_bytes())
        except (OSError, ValueError):
            continue  # the thread ended while the tree was read
    return Reading(total, threads)


def read_environment(root: Path, pid: int) -> dict[str, str]:
    try:
        found = parse_environ((root / str(pid) / "environ").read_bytes())
    except OSError:
        return dict.fromkeys(ENV_KEYS, "not readable")
    shown: dict[str, str] = {}
    for key in ENV_KEYS:
        value = found.get(key)
        if value is None:
            shown[key] = "not set"
        elif "/" in value or "\\" in value:
            shown[key] = "set (not shown: holds a path)"
        else:
            shown[key] = value
    return shown


def compute(first: Reading, second: Reading, elapsed_s: float, hz: int) -> Usage:
    """CPU use between two readings. A thread missing from either reading is left out."""
    if elapsed_s <= 0 or hz <= 0:
        raise ValueError("elapsed time and clock ticks must be positive")
    scale = 100.0 / (elapsed_s * hz)
    by_name: dict[str, int] = {}
    for tid, stat in second.threads.items():
        before = first.threads.get(tid)
        if before is None:
            continue
        by_name[stat.name] = by_name.get(stat.name, 0) + max(0, stat.ticks - before.ticks)
    rows = sorted(((name, ticks * scale) for name, ticks in by_name.items()), key=_largest)
    total = max(0, second.total.ticks - first.total.ticks) * scale
    return Usage(elapsed_s, total, rows[:MAX_THREAD_ROWS])


def _largest(row: tuple[str, float]) -> tuple[float, str]:
    return (-row[1], row[0])


def report(usage: Usage, env: dict[str, str], limit: float) -> list[str]:
    lines = [
        f"Measured: {usage.seconds:.1f} s",
        f"Total: {usage.total_pct:.1f} % of one core",
        "Threads, % of one core, largest first:",
    ]
    width = max((len(name) for name, _ in usage.threads), default=0)
    lines += [f"  {name:<{width}}  {pct:5.1f}" for name, pct in usage.threads]
    lines += [f"{key}: {env[key]}" for key in ENV_KEYS]
    verdict = "PASS" if usage.total_pct < limit else "FAIL"
    lines.append(f"N-5: {verdict} (limit {limit:.1f} % of one core)")
    lines.append("This figure describes the machine that ran the probe, not any other machine.")
    return lines


def _positive(text: str) -> float:
    value = float(text)
    if not value > 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return value


def main(
    argv: Sequence[str] | None = None,
    *,
    root: Path = PROC,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    hz: int | None = None,
) -> int:
    parser = argparse.ArgumentParser(prog="cpu_probe", description="Read the panel's CPU use")
    parser.add_argument("--pid", type=int, help="the panel's process id; found when not given")
    parser.add_argument("--seconds", type=_positive, default=60.0, help="time to measure")
    parser.add_argument("--limit", type=_positive, default=5.0, help="%% of one core (N-5)")
    args = parser.parse_args(argv)
    ticks = hz if hz is not None else os.sysconf("SC_CLK_TCK")
    try:
        pid = args.pid if args.pid is not None else find_panel(root)
        start = clock()
        first = read(root, pid)
        sleep(args.seconds)
        second = read(root, pid)
        elapsed = clock() - start
        env = read_environment(root, pid)
        usage = compute(first, second, elapsed, ticks)
    except ProbeError as error:
        print(f"cpu_probe: {error}", file=sys.stderr)
        return 2
    for line in report(usage, env, args.limit):
        print(line)
    return 0 if usage.total_pct < args.limit else 1


if __name__ == "__main__":
    sys.exit(main())
