from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from gcspanel.clock import FakeClock
from gcspanel.config import LaunchConfig, load_config
from gcspanel.control import launch
from gcspanel.control.launch import (
    NOT_CONFIGURED,
    NOT_STARTED,
    NOT_VALID,
    PORT_IN_USE,
    PORT_UNKNOWN,
    SETTLING,
    AppLauncher,
    bound_ports,
    is_app_command,
)
from gcspanel.control.types import LauncherView
from gcspanel.system.readers import CommandResult

HEADER4 = (
    "   sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt"
    "   uid  timeout inode ref pointer drops\n"
)
HEADER6 = (
    "  sl  local_address                         remote_address                        st"
    " tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode ref pointer drops\n"
)
# 127.0.0.1 and ::1 in the kernel's byte order. 0x15E0 is 5600, 0x38D6 is 14550.
V4_LINE = (
    "  {n}: 0100007F:{port} 00000000:0000 07 00000000:00000000 00:00000000 00000000"
    "  1000        0 4242 2 0000000000000000 0\n"
)
V6_LINE = (
    "  {n}: 00000000000000000000000001000000:{port} 00000000000000000000000000000000:0000 07"
    " 00000000:00000000 00:00000000 00000000  1000        0 4343 2 0000000000000000 0\n"
)

QGC = ("/opt/apps/QGroundControl.AppImage",)
VIEWER = ("/usr/bin/gst-launch-1.0", "udpsrc", "port=5600", "!", "fakesink")


def v4(*ports: str) -> str:
    return HEADER4 + "".join(V4_LINE.format(n=i, port=p) for i, p in enumerate(ports))


def v6(*ports: str) -> str:
    return HEADER6 + "".join(V6_LINE.format(n=i, port=p) for i, p in enumerate(ports))


class TableReaders:
    def __init__(self, udp: str | None = None, udp6: str | None = None) -> None:
        self.files: dict[str, str | None] = {
            "/proc/net/udp": v4() if udp is None else udp,
            "/proc/net/udp6": v6() if udp6 is None else udp6,
        }

    def run(self, argv: tuple[str, ...]) -> CommandResult | None:
        raise AssertionError("the launcher runs no command")

    def read_text(self, path: str) -> str | None:
        return self.files.get(path)

    def list_dir(self, path: str) -> tuple[str, ...] | None:
        return None

    def read_link(self, path: str) -> str | None:
        return None

    def disk_free_mb(self, path: str) -> float | None:
        return None

    def kernel_release(self) -> str | None:
        return None


class RecordingSpawn:
    def __init__(self, result: bool = True) -> None:
        self.result = result
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, argv: tuple[str, ...]) -> bool:
        self.calls.append(argv)
        return self.result


def config(
    qgc: tuple[str, ...] = QGC, viewer: tuple[str, ...] = VIEWER, settle_s: float = 5.0
) -> LaunchConfig:
    return LaunchConfig(qgc_command=qgc, viewer_command=viewer, video_port=5600, settle_s=settle_s)


def make(
    cfg: LaunchConfig | None = None,
    readers: TableReaders | None = None,
    spawn: RecordingSpawn | None = None,
    clock: FakeClock | None = None,
) -> tuple[AppLauncher, RecordingSpawn, FakeClock]:
    spawn = RecordingSpawn() if spawn is None else spawn
    clock = FakeClock() if clock is None else clock
    launcher = AppLauncher(
        config() if cfg is None else cfg,
        clock=clock,
        readers=TableReaders() if readers is None else readers,
        spawn=spawn,
    )
    return launcher, spawn, clock


def test_tracked_defaults_give_no_views(tmp_path: Path) -> None:
    cfg = load_config(env={"XDG_CONFIG_HOME": str(tmp_path)}, cwd=tmp_path).config.launch
    launcher, spawn, _ = make(cfg)
    launcher.refresh()
    assert launcher.views() == ()
    assert launcher.start("qgc") == (False, NOT_CONFIGURED)
    assert launcher.start("viewer") == (False, NOT_CONFIGURED)
    assert spawn.calls == []


def test_configured_command_gives_a_view() -> None:
    launcher, _, _ = make(config(viewer=()))
    launcher.refresh()
    assert launcher.views() == (LauncherView("qgc", "QGroundControl", True, ""),)


def test_both_configured_give_two_available_views() -> None:
    launcher, _, _ = make()
    launcher.refresh()
    assert [(v.name, v.available) for v in launcher.views()] == [("qgc", True), ("viewer", True)]


@pytest.mark.parametrize(
    "readers",
    [TableReaders(udp=v4("15E0")), TableReaders(udp6=v6("15E0")), TableReaders(v4("38D6", "15E0"))],
    ids=["ipv4", "ipv6", "among-others"],
)
def test_bound_video_port_makes_both_unavailable(readers: TableReaders) -> None:
    launcher, spawn, _ = make(readers=readers)
    launcher.refresh()
    assert [(v.available, v.reason) for v in launcher.views()] == [(False, PORT_IN_USE)] * 2
    assert launcher.start("qgc") == (False, PORT_IN_USE)
    assert launcher.start("viewer") == (False, PORT_IN_USE)
    assert spawn.calls == []


def test_another_bound_port_does_not_block() -> None:
    launcher, spawn, _ = make(readers=TableReaders(v4("38D6"), v6("38D6")))
    launcher.refresh()
    assert all(v.available for v in launcher.views())
    assert launcher.start("viewer") == (True, "started")
    assert spawn.calls == [VIEWER]


@pytest.mark.parametrize(
    "files",
    [
        {"/proc/net/udp": None},
        {"/proc/net/udp6": None},
        {"/proc/net/udp": "not a table\n"},
        {"/proc/net/udp": HEADER4 + "  0: garbage\n"},
        {"/proc/net/udp6": HEADER6 + "  0: 0000:ZZZZ 0000:0000 07\n"},
    ],
    ids=["udp-missing", "udp6-missing", "no-header", "bad-line", "bad-port"],
)
def test_unreadable_table_gives_port_state_unknown(files: dict[str, str | None]) -> None:
    readers = TableReaders()
    readers.files.update(files)
    launcher, spawn, _ = make(readers=readers)
    launcher.refresh()
    assert [(v.available, v.reason) for v in launcher.views()] == [(False, PORT_UNKNOWN)] * 2
    assert launcher.start("qgc") == (False, PORT_UNKNOWN)
    assert spawn.calls == []


def test_views_before_refresh_are_unknown() -> None:
    launcher, _, _ = make()
    assert {v.reason for v in launcher.views()} == {PORT_UNKNOWN}


def test_start_reads_the_port_again() -> None:
    readers = TableReaders()
    launcher, spawn, _ = make(readers=readers)
    launcher.refresh()
    readers.files["/proc/net/udp"] = v4("15E0")
    assert launcher.start("qgc") == (False, PORT_IN_USE)
    assert spawn.calls == []


def test_start_passes_the_configured_argv_unchanged() -> None:
    launcher, spawn, _ = make()
    assert launcher.start("qgc") == (True, "started")
    assert spawn.calls == [QGC]


def test_start_within_settle_time_is_refused() -> None:
    launcher, spawn, clock = make(config(settle_s=5.0))
    assert launcher.start("qgc")[0]
    clock.advance(4.9)
    assert launcher.start("viewer") == (False, SETTLING)
    assert launcher.start("qgc") == (False, SETTLING)
    assert {v.reason for v in launcher.views()} == {SETTLING}
    clock.advance(0.2)
    assert launcher.start("viewer") == (True, "started")
    assert spawn.calls == [QGC, VIEWER]


def test_unknown_name_is_refused() -> None:
    launcher, spawn, _ = make()
    assert launcher.start("shell") == (False, NOT_CONFIGURED)
    assert spawn.calls == []


def test_relative_path_is_refused() -> None:
    launcher, spawn, _ = make(config(qgc=("QGroundControl",)))
    launcher.refresh()
    assert launcher.views()[0] == LauncherView("qgc", "QGroundControl", False, NOT_VALID)
    assert launcher.start("qgc") == (False, NOT_VALID)
    assert spawn.calls == []


def test_empty_command_is_refused() -> None:
    launcher, spawn, _ = make(config(qgc=()))
    assert launcher.start("qgc") == (False, NOT_CONFIGURED)
    assert [v.name for v in launcher.views()] == ["viewer"]
    assert spawn.calls == []


def test_spawn_that_fails_gives_reason_and_no_settle() -> None:
    spawn = RecordingSpawn(result=False)
    launcher, _, _ = make(spawn=spawn)
    assert launcher.start("qgc") == (False, NOT_STARTED)
    spawn.result = True
    assert launcher.start("qgc") == (True, "started")


def test_reasons_hold_no_path() -> None:
    for reason in (NOT_CONFIGURED, NOT_STARTED, NOT_VALID, PORT_IN_USE, PORT_UNKNOWN, SETTLING):
        assert "/" not in reason


@pytest.mark.parametrize(
    ("argv", "ok"),
    [
        (("/usr/bin/app",), True),
        (("/usr/bin/app", "--flag", "value"), True),
        ((), False),
        (("app",), False),
        (("./app",), False),
        (("",), False),
        (("/usr/bin/app", "a\x00b"), False),
    ],
)
def test_is_app_command(argv: tuple[str, ...], ok: bool) -> None:
    assert is_app_command(argv) is ok


def test_bound_ports_parses_both_formats() -> None:
    assert bound_ports(v4("15E0", "38D6")) == frozenset({5600, 14550})
    assert bound_ports(v6("15E0")) == frozenset({5600})
    assert bound_ports(v4()) == frozenset()
    assert bound_ports("") is None


class RecordingPopen:
    calls: list[tuple[Any, dict[str, Any]]] = []
    fail: BaseException | None = None

    def __init__(self, args: Any, **kwargs: Any) -> None:
        if RecordingPopen.fail is not None:
            raise RecordingPopen.fail
        RecordingPopen.calls.append((args, kwargs))


@pytest.fixture
def popen(monkeypatch: pytest.MonkeyPatch) -> type[RecordingPopen]:
    RecordingPopen.calls = []
    RecordingPopen.fail = None
    monkeypatch.setattr(subprocess, "Popen", RecordingPopen)
    return RecordingPopen


def test_default_spawn_is_detached_without_shell_or_streams(popen: type[RecordingPopen]) -> None:
    launcher = AppLauncher(config(), clock=FakeClock(), readers=TableReaders())
    assert launcher.start("viewer") == (True, "started")
    [(args, kwargs)] = popen.calls
    assert args == list(VIEWER)
    assert kwargs.get("shell", False) is False
    assert kwargs["start_new_session"] is True
    for stream in ("stdin", "stdout", "stderr"):
        assert kwargs[stream] is subprocess.DEVNULL


def test_default_spawn_reports_a_failed_start(popen: type[RecordingPopen]) -> None:
    popen.fail = FileNotFoundError("missing")
    assert launch._default_spawn(QGC) is False
    launcher = AppLauncher(config(), clock=FakeClock(), readers=TableReaders())
    assert launcher.start("qgc") == (False, NOT_STARTED)
