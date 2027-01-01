from __future__ import annotations

import io
import json
import re
import signal
import socket
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from gcspanel import cli
from gcspanel.clock import FakeClock
from gcspanel.recorder import CSV_COMMENT, SessionRecorder
from gcspanel.sim.mavlink_sender import MavSender, mav_scenario
from gcspanel.sim.scenarios import scenario
from gcspanel.sim.wfb_server import SimServer
from gcspanel.system.checks import CHECK_IDS
from gcspanel.system.readers import CommandResult

RUN_CLI = "import sys; from gcspanel.cli import main; sys.exit(main())"


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No configuration or data of the computer that runs the tests."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def data(tmp_path: Path) -> Path:
    return tmp_path / "data"


def write_config(
    tmp_path: Path,
    port: int,
    *,
    stale_after_s: float = 3.0,
    mavlink: str = "enabled = false",
    extra: str = "",
) -> str:
    path = tmp_path / "test.toml"
    path.write_text(
        f"[wfb]\nport = {port}\nstale_after_s = {stale_after_s}\n"
        f'[paths]\ndata_dir = "{tmp_path / "data"}"\n[mavlink]\n{mavlink}\n{extra}'
    )
    return str(path)


def run(*argv: str) -> tuple[int, list[str]]:
    out = io.StringIO()
    code = cli.main(argv, stdout=out)
    return code, out.getvalue().splitlines()


@contextmanager
def serving(name: str, *, cycles: int | None = None) -> Iterator[int]:
    server = SimServer(0, scenario(name, cycles=cycles), speed=10.0)
    server.start()
    try:
        yield server.port
    finally:
        server.stop()


@pytest.fixture
def closed_port() -> Iterator[int]:
    """A port that refuses connections, held so that nothing else can take it."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        yield sock.getsockname()[1]


def test_monitor_prints_one_line_per_second_and_records(tmp_path: Path, data: Path) -> None:
    with serving("clean") as port:
        code, lines = run("--config", write_config(tmp_path, port), "monitor", "--duration", "2")
    assert code == 0
    assert len(lines) == 2
    for line in lines:
        assert re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ \| video rx: OK \| ", line)
        assert "loss before FEC 0.00 % | after FEC 0.00 % | recovered 0 |" in line
        assert re.search(r"bitrate \d+\.\d\d Mbit/s \| RSSI -\d+ dBm \| SNR \d+ dB \| ", line)
        assert "mavlink rx: OK" in line
        assert "tunnel tx: " in line
    (session,) = (data / "sessions").iterdir()
    events = [json.loads(line)["data"].get("event") for line in session.read_text().splitlines()]
    assert events[0] == "session_start"
    assert events[-1] == "session_end"


def test_monitor_shows_missing_values_as_a_dash(tmp_path: Path, data: Path) -> None:
    with serving("nosignal") as port:
        config = write_config(tmp_path, port)
        code, lines = run("--config", config, "monitor", "--duration", "1", "--no-record")
    assert code == 0
    (line,) = lines
    assert "video rx: NO SIGNAL | loss before FEC - | after FEC - |" in line
    assert "RSSI - | SNR - |" in line
    assert not (data / "sessions").exists()


NO_VALUES = "loss before FEC - | after FEC - | recovered - | bitrate - | RSSI - | SNR -"


def test_monitor_does_not_print_stale_values(tmp_path: Path) -> None:
    with serving("clean", cycles=2) as port:
        config = write_config(tmp_path, port, stale_after_s=0.3)
        _, (line,) = run("--config", config, "monitor", "--duration", "1")
    assert f"video rx: STALE | {NO_VALUES}" in line
    assert "mavlink rx: STALE" in line


def test_monitor_without_a_service(tmp_path: Path, closed_port: int) -> None:
    config = write_config(tmp_path, closed_port)
    code, (line,) = run("--config", config, "monitor", "--duration", "1")
    assert code == 0
    assert line.endswith(f"video rx: DISCONNECTED | {NO_VALUES}")


def test_monitor_ends_when_the_reader_of_its_output_ends(
    tmp_path: Path, data: Path, closed_port: int
) -> None:
    config = write_config(tmp_path, closed_port)
    argv = [sys.executable, "-c", RUN_CLI, "--config", config, "monitor", "--duration", "30"]
    with subprocess.Popen(
        argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    ) as process:
        try:
            assert process.stdout is not None and process.stderr is not None
            assert "video rx: DISCONNECTED" in process.stdout.readline()
            process.stdout.close()
            assert process.wait(timeout=15) == 0
            assert process.stderr.read() == ""
        finally:
            process.kill()
    (session,) = (data / "sessions").iterdir()
    assert json.loads(session.read_text().splitlines()[-1])["data"]["event"] == "session_end"


def test_unusable_data_directory(
    tmp_path: Path, data: Path, closed_port: int, capsys: pytest.CaptureFixture[str]
) -> None:
    data.write_text("a file")
    code, lines = run("--config", write_config(tmp_path, closed_port), "monitor")
    assert (code, lines) == (2, [])
    assert "cannot write to the data directory" in capsys.readouterr().err


def test_monitor_appends_the_armed_state(tmp_path: Path, closed_port: int) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        config = write_config(tmp_path, closed_port, mavlink=f"listen_port = {port}")
        _, (line,) = run("--config", config, "monitor", "--duration", "1")
    assert f"{NO_VALUES} | armed state: UNKNOWN (UDP port {port}: " in line

    stop = threading.Event()
    sender = threading.Thread(
        target=MavSender(port, mav_scenario("armed"), speed=10.0).run, args=(stop,)
    )
    sender.start()
    try:
        _, (line,) = run("--config", config, "monitor", "--duration", "1")
    finally:
        stop.set()
        sender.join()
    assert line.endswith(f"{NO_VALUES} | armed state: ARMED")

    _, (line,) = run("--config", config, "monitor", "--duration", "1")
    assert line.endswith("armed state: UNKNOWN (last known ARMED)")


class FakeReaders:
    """Only the kernel release can be read."""

    def __init__(self, *, timeout_s: float) -> None:
        pass

    def kernel_release(self) -> str | None:
        return "1.2.3-test"

    def run(self, argv: tuple[str, ...]) -> CommandResult | None:
        return None

    def read_text(self, path: str) -> str | None:
        return None

    def list_dir(self, path: str) -> tuple[str, ...] | None:
        return None

    def read_link(self, path: str) -> str | None:
        return None

    def disk_free_mb(self, path: str) -> float | None:
        return None


def kernel(expected: str) -> str:
    return f'[preflight]\nexpected_kernel = "{expected}"\n'


def test_preflight_uses_the_statistics_feed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("gcspanel.engine.SystemReaders", FakeReaders)
    with serving("clean") as port:
        config = write_config(tmp_path, port, extra=kernel("1.2.3-test"))
        code, lines = run("--config", config, "preflight")
    assert code == 0
    assert len(lines) == len(CHECK_IDS) + 1
    assert lines[0] == "PASS    Kernel: 1.2.3-test"
    assert any(line.startswith("PASS    Statistics feed: ") for line in lines)
    assert any(line.startswith("PASS    WFB-ng version: ") for line in lines)
    assert any(line.startswith("UNKNOWN Battery: ") for line in lines)
    assert lines[-1] == "3 of 12 checks passed: 3 PASS, 0 WARN, 0 FAIL, 9 UNKNOWN"


def test_preflight_fails_and_prints_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, closed_port: int
) -> None:
    monkeypatch.setattr("gcspanel.engine.SystemReaders", FakeReaders)
    config = write_config(tmp_path, closed_port, stale_after_s=0.2, extra=kernel("9.9.9"))
    code, lines = run("--config", config, "preflight", "--json")
    assert code == 1
    report = json.loads("\n".join(lines))
    assert [check["id"] for check in report["checks"]] == list(CHECK_IDS)
    assert report["checks"][0]["status"] == "FAIL"
    assert report["summary"] == {"PASS": 0, "WARN": 0, "FAIL": 1, "UNKNOWN": 11}


def test_sim_refuses_the_port_of_the_real_service(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def no_bind(self: SimServer) -> None:
        raise AssertionError("the simulator tried to listen")

    monkeypatch.setattr(SimServer, "start", no_bind)
    assert run("sim", "wfb", "--port", "8103") == (2, [])
    assert "port 8103 is reserved for the real WFB-ng" in capsys.readouterr().err


def test_sim_reports_a_port_in_use(capsys: pytest.CaptureFixture[str]) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        port = sock.getsockname()[1]
        assert run("sim", "wfb", "--port", str(port)) == (2, [])
    assert f"cannot listen on 127.0.0.1:{port}: " in capsys.readouterr().err


def test_sim_ends_when_it_cannot_listen_again(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def failing_play(self: SimServer) -> None:
        raise OSError(98, "Address already in use")

    monkeypatch.setattr(SimServer, "_play", failing_play)
    code, _ = run("sim", "wfb", "--port", "0")
    assert code == 2
    assert "the simulator stopped: Address already in use" in capsys.readouterr().err


def test_sim_serves_until_interrupted() -> None:
    argv = [sys.executable, "-c", RUN_CLI, "sim", "wfb", "--port", "0", "--scenario", "fec"]
    with subprocess.Popen(argv, stdout=subprocess.PIPE, text=True) as process:
        try:
            assert process.stdout is not None
            line = process.stdout.readline()
            match = re.search(r"scenario fec, on 127\.0\.0\.1:(\d+)$", line.strip())
            assert match is not None, line
            with socket.create_connection(("127.0.0.1", int(match[1])), timeout=5) as sock:
                with sock.makefile("rb") as stream:
                    assert json.loads(stream.readline())["type"] == "settings"
            process.send_signal(signal.SIGINT)
            assert process.wait(timeout=10) == 0
        finally:
            process.kill()


def test_sim_mavlink_refuses_the_port_of_qgroundcontrol(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run("sim", "mavlink", "--port", "14550") == (2, [])
    assert "port 14550 is reserved for QGroundControl" in capsys.readouterr().err


def test_sim_mavlink_sends_until_interrupted() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.settimeout(30)
        port = str(sock.getsockname()[1])
        argv = [sys.executable, "-c", RUN_CLI, "sim", "mavlink", "--port", port]
        with subprocess.Popen(argv, stdout=subprocess.PIPE, text=True) as process:
            try:
                assert sock.recv(65536)[0] == 0xFD
                process.send_signal(signal.SIGINT)
                assert process.wait(timeout=10) == 0
                assert process.stdout is not None
                assert "scenario disarmed" in process.stdout.read()
            finally:
                process.kill()


def test_export_latest(tmp_path: Path, data: Path) -> None:
    clock = FakeClock()
    paths = []
    for number in (1, 2):
        recorder = SessionRecorder(data, clock=clock)
        recorder.write_event(clock.utc(), "session_start")
        recorder.write_marker(clock.utc(), number, "flicker")
        recorder.close()
        paths.append(recorder.path)
        clock.advance(60)

    config = write_config(tmp_path, 18103)
    code, lines = run("--config", config, "export", "--latest")
    target = paths[1].with_suffix(".csv")
    assert code == 0
    assert lines == [str(target), "2 rows, 1 markers, 0 lines skipped"]
    assert target.read_text().startswith(CSV_COMMENT)

    chosen = tmp_path / "exports" / "chosen.csv"
    code, lines = run(
        "--config", config, "export", "--session", str(paths[0]), "--out", str(chosen)
    )
    assert (code, lines[0]) == (0, str(chosen))
    assert chosen.exists()


def test_export_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = write_config(tmp_path, 18103)
    assert run("--config", config, "export", "--latest") == (2, [])
    assert "there is no session log" in capsys.readouterr().err

    assert run("export", "--session", str(tmp_path / "missing.jsonl")) == (2, [])
    assert "No such file" in capsys.readouterr().err

    assert run("export", "--session", ".") == (2, [])
    assert "cannot export: " in capsys.readouterr().err

    session = tmp_path / "session.jsonl"
    session.write_text("{}\n")
    assert run("export", "--session", str(session), "--out", str(session)) == (2, [])
    assert "overwrite the session file" in capsys.readouterr().err
    assert session.read_text() == "{}\n"


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["unknown"],
        ["sim"],
        ["sim", "wfb", "--scenario", "unknown"],
        ["sim", "wfb", "--port", "65536"],
        ["sim", "wfb", "--speed", "0"],
        ["sim", "mavlink", "--scenario", "unknown"],
        ["sim", "mavlink", "--port", "0"],
        ["monitor", "--duration", "nan"],
        ["export", "--latest", "--session", "x"],
    ],
)
def test_wrong_arguments_exit_2(argv: list[str]) -> None:
    assert run(*argv) == (2, [])


def test_configuration_warnings_are_shown(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = write_config(tmp_path, 18103, extra="[unknown]\nkey = 1\n")
    run("--config", config, "export")
    assert "configuration: " in capsys.readouterr().err


def test_imports_without_qt() -> None:
    probe = "import sys; sys.modules['PySide6'] = None; import gcspanel.cli"
    subprocess.run([sys.executable, "-c", probe], check=True, timeout=60)
