"""The CPU probe against a fake /proc tree. Needs neither Qt nor a running panel."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from tools.cpu_probe import Reading, Stat, compute, main, parse_stat

HZ = 100
PID = 4242


def stat_record(pid: int, name: str, utime: int, stime: int) -> bytes:
    # Fields 3 to 13, then utime and stime, then a few more.
    middle = " ".join(["S", "1", "1", "1", "0", "-1", "0", "0", "0", "0", "0"])
    return f"{pid} ({name}) {middle} {utime} {stime} 0 0 20 0 3 0".encode()


def write_process(
    root: Path,
    pid: int,
    argv: list[str],
    threads: dict[int, tuple[str, int]],
    total: int,
    environ: bytes = b"",
) -> None:
    base = root / str(pid)
    (base / "task").mkdir(parents=True, exist_ok=True)
    (base / "cmdline").write_bytes(b"\0".join(arg.encode() for arg in argv) + b"\0")
    (base / "environ").write_bytes(environ)
    (base / "stat").write_bytes(stat_record(pid, "gcspanel-gui", total, 0))
    for tid, (name, ticks) in threads.items():
        (base / "task" / str(tid)).mkdir(exist_ok=True)
        (base / "task" / str(tid) / "stat").write_bytes(stat_record(tid, name, ticks, 0))


PANEL_ARGV = ["/opt/venv/bin/python", "/opt/venv/bin/gcspanel-gui", "--windowed"]


def run(
    root: Path,
    change: Callable[[], None],
    argv: list[str] | None = None,
    seconds: float = 10.0,
) -> int:
    times = iter([0.0, seconds])

    def sleep(_s: float) -> None:
        change()

    return main(
        [*(argv or []), "--seconds", str(seconds)],
        root=root,
        sleep=sleep,
        clock=lambda: next(times),
        hz=HZ,
    )


def test_two_threads_give_the_expected_percentages(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = b"HOME=/nowhere\0QT_QPA_PLATFORM=xcb\0XDG_SESSION_TYPE=x11\0"
    write_process(
        tmp_path, PID, PANEL_ARGV, {PID: ("gcspanel-gui", 100), 4243: ("QThread", 50)}, 150, env
    )
    # 10 s at 100 ticks per second: 1000 ticks are one core.
    after = {PID: ("gcspanel-gui", 130), 4243: ("QThread", 60)}
    assert run(tmp_path, lambda: write_process(tmp_path, PID, PANEL_ARGV, after, 190, env)) == 0
    out = capsys.readouterr().out.splitlines()
    assert "Measured: 10.0 s" in out
    assert "Total: 4.0 % of one core" in out
    rows = [line.split() for line in out if line.startswith("  ")]
    assert rows == [["gcspanel-gui", "3.0"], ["QThread", "1.0"]]
    assert "QT_QPA_PLATFORM: xcb" in out
    assert "QT_SCALE_FACTOR: not set" in out
    assert "XDG_SESSION_TYPE: x11" in out
    assert out[-2] == "N-5: PASS (limit 5.0 % of one core)"
    assert "machine that ran the probe" in out[-1]


def test_a_name_with_a_space_and_a_parenthesis_is_parsed() -> None:
    stat = parse_stat(stat_record(7, "odd ) name (x", 12, 30))
    assert stat == Stat("odd ) name (x", 42)


def test_a_thread_that_ends_between_the_readings_is_left_out() -> None:
    first = Reading(Stat("p", 0), {"1": Stat("main", 0), "2": Stat("gone", 0)})
    second = Reading(Stat("p", 30), {"1": Stat("main", 10), "3": Stat("new", 5)})
    usage = compute(first, second, elapsed_s=1.0, hz=HZ)
    assert usage.threads == [("main", 10.0)]
    assert usage.total_pct == 30.0


def test_no_panel_process_is_exit_code_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_process(tmp_path, 10, ["/usr/bin/bash"], {10: ("bash", 0)}, 0)
    # A launcher names the panel but is not the panel.
    write_process(tmp_path, 11, ["uv", "run", "gcspanel-gui"], {11: ("uv", 0)}, 0)
    assert run(tmp_path, lambda: None) == 2
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1


def test_two_panel_processes_are_exit_code_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_process(tmp_path, 10, PANEL_ARGV, {10: ("gcspanel-gui", 0)}, 0)
    write_process(tmp_path, 11, ["python", "-m", "gcspanel_app.app"], {11: ("python", 0)}, 0)
    assert run(tmp_path, lambda: None) == 2
    assert len(capsys.readouterr().err.strip().splitlines()) == 1


def test_a_process_that_ends_is_exit_code_2(tmp_path: Path) -> None:
    write_process(tmp_path, PID, PANEL_ARGV, {PID: ("gcspanel-gui", 0)}, 0)

    def end() -> None:
        (tmp_path / str(PID) / "stat").unlink()

    assert run(tmp_path, end) == 2


def test_a_bad_argument_is_exit_code_2(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["--seconds", "0"], root=tmp_path, hz=HZ)
    assert raised.value.code == 2


def test_the_output_holds_no_path_and_no_process_id(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = b"QT_QPA_PLATFORM=/some/where/plugin\0USER=someone\0"
    write_process(tmp_path, PID, PANEL_ARGV, {PID: ("gcspanel-gui", 0)}, 0, env)
    run(tmp_path, lambda: None)
    out = capsys.readouterr().out
    assert "/" not in out
    assert str(PID) not in out
    assert "someone" not in out
    assert str(tmp_path) not in out


def test_an_unreadable_environment_says_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_process(tmp_path, PID, PANEL_ARGV, {PID: ("gcspanel-gui", 0)}, 0)
    (tmp_path / str(PID) / "environ").unlink()
    run(tmp_path, lambda: None)
    assert "QT_SCALE_FACTOR: not readable" in capsys.readouterr().out


@pytest.mark.parametrize(("ticks", "code", "verdict"), [(49, 0, "PASS"), (50, 1, "FAIL")])
def test_pass_and_fail_at_the_limit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], ticks: int, code: int, verdict: str
) -> None:
    write_process(tmp_path, PID, PANEL_ARGV, {PID: ("gcspanel-gui", 0)}, 0)

    def spend() -> None:
        write_process(tmp_path, PID, PANEL_ARGV, {PID: ("gcspanel-gui", ticks)}, ticks)

    # 10 s at 100 ticks per second: 50 ticks are 5.0 %, the limit.
    assert run(tmp_path, spend, argv=["--pid", str(PID)]) == code
    assert f"N-5: {verdict}" in capsys.readouterr().out


def test_help_prints_and_exits_0(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--help"], root=tmp_path, hz=HZ)
    assert exit_info.value.code == 0
    assert "% of one core" in capsys.readouterr().out
