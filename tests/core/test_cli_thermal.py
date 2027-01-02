from __future__ import annotations

import http.client
import io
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
from gcspanel.sim.mavlink_sender import MavSender, mav_scenario
from gcspanel.sim.scenarios import scenario
from gcspanel.sim.temperature_page import TemperaturePageServer, ramp
from gcspanel.sim.wfb_server import SimServer
from gcspanel.system.readers import CommandResult
from gcspanel.thermal.runlog import RunWriter, load_run
from gcspanel.thermal.types import ThermalSample

RUN_CLI = "import sys; from gcspanel.cli import main; sys.exit(main())"
BASE = 1_800_000_000.0
META = {
    "sample_interval_s": "1.0",
    "dropout_after_s": "2.5",
    "value_max_age_s": "3.0",
    "air_source": "1/250",
    "panel_version": "0.0.0",
}


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No configuration or data of the computer that runs the tests."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.chdir(tmp_path)


def free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def write_config(
    tmp_path: Path,
    wfb_port: int,
    *,
    mavlink: str = "enabled = false",
    thermal: str = "",
    extra: str = "",
) -> str:
    path = tmp_path / "test.toml"
    path.write_text(
        f"[wfb]\nport = {wfb_port}\nstale_after_s = 0.2\n"
        f'[paths]\ndata_dir = "{tmp_path / "data"}"\n[mavlink]\n{mavlink}\n'
        f"[thermal]\n{thermal}\n{extra}"
    )
    return str(path)


def run(*argv: str) -> tuple[int, list[str]]:
    out = io.StringIO()
    code = cli.main(argv, stdout=out)
    return code, out.getvalue().splitlines()


@contextmanager
def wfb_sim() -> Iterator[int]:
    server = SimServer(0, scenario("clean"), speed=10.0)
    server.start()
    try:
        yield server.port
    finally:
        server.stop()


class CountingPage:
    def __init__(self) -> None:
        self.requests = 0
        self.server = TemperaturePageServer(0, self.answer)

    def answer(self) -> bytes:
        self.requests += 1
        return ramp(0.0)


@contextmanager
def page_sim() -> Iterator[CountingPage]:
    page = CountingPage()
    page.server.start()
    try:
        yield page
    finally:
        page.server.stop()


@contextmanager
def mavlink_sim(port: int) -> Iterator[None]:
    stop = threading.Event()
    sender = threading.Thread(
        target=MavSender(port, mav_scenario("thermal"), speed=1.0).run, args=(stop,)
    )
    sender.start()
    try:
        yield
    finally:
        stop.set()
        sender.join()


@pytest.fixture
def closed_port() -> Iterator[int]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        yield sock.getsockname()[1]


def sample(t_utc: float, **changes: object) -> ThermalSample:
    values: dict[str, object] = {
        "t_utc": t_utc,
        "run_s": t_utc - BASE,
        "since_up_s": t_utc - BASE + 10.0,
        "t0_source": "fc_boot",
        "air_temp_c": 50.0,
        "air_temp_src": "page",
        "air_temp_page_c": 50.0,
        "air_temp_mav_c": None,
        "radio_temp_c": 43.0,
        "page_age_s": 0.5,
        "fc_hb_age_s": 0.2,
        "fc_hb_count": 1,
        "air_msg_age_s": None,
        "air_msg_count": 0,
        "fc_gap_messages": 0,
        "link_state": "OK",
        "link_age_s": 0.3,
        "rx_packets": 100,
        "loss_before_pct": 1.0,
        "loss_after_pct": 0.0,
        "fec_rec": 1,
        "rssi_dbm": -60.0,
        "snr_db": 20.0,
        "fc_vcc_v": 5.0,
        "fc_vservo_v": 0.0,
        "batt_v": 16.0,
        "fc_imu_temp_c": 35.0,
        "fc_mcu_temp_c": 45.0,
        "fc_mcu_v": 3.3,
        "fc_boot_s": t_utc - BASE + 10.0,
        "armed": "DISARMED",
        "dropout": False,
        "events": (),
    }
    values.update(changes)
    return ThermalSample(**values)  # type: ignore[arg-type]


def write_run(directory: Path, label: str, started: float, temps: list[float]) -> str:
    writer = RunWriter(directory, label, started_utc=started, meta=META)
    for index, temp in enumerate(temps):
        writer.write(
            sample(
                started + index,
                run_s=float(index),
                since_up_s=index + 10.0,
                fc_boot_s=index + 10.0,
                air_temp_c=temp,
            )
        )
    writer.close()
    return writer.name


# -- thermal log --------------------------------------------------------------------------


def test_log_records_a_run_against_the_simulators(tmp_path: Path) -> None:
    udp = free_udp_port()
    with wfb_sim() as wfb, page_sim() as page, mavlink_sim(udp):
        config = write_config(
            tmp_path,
            wfb,
            mavlink=f"listen_port = {udp}",
            thermal=f'page_url = "{page.server.url}"',
        )
        code, lines = run(
            "--config", config, "thermal", "log", "--label", "bench", "--duration", "4"
        )
    assert code == 0, lines
    samples = [line for line in lines if re.match(r"\d{4}-\d\d-\d\dT", line)]
    assert len(samples) >= 3
    assert any("(page)" in line for line in samples)
    assert any("heartbeat age 0." in line for line in samples)
    assert page.requests > 0
    name = next(line for line in lines if line.startswith("run file: ")).removeprefix("run file: ")
    rows = int(next(line for line in lines if line.startswith("rows: ")).removeprefix("rows: "))
    assert rows >= len(samples)
    assert any(re.match(r"peak air temperature: \d+\.\d\d C at ", line) for line in lines)
    run_file = load_run(tmp_path / "data" / "thermal" / name)
    assert run_file.file.label == "bench"
    assert len(run_file.samples) == rows
    assert "run_start" in run_file.samples[0].events
    assert "run_stop" in run_file.samples[-1].events


def test_log_without_mavlink_runs_with_a_notice_and_prints_dashes(
    tmp_path: Path, closed_port: int, capsys: pytest.CaptureFixture[str]
) -> None:
    code, lines = run(
        "--config", write_config(tmp_path, closed_port), "thermal", "log", "--duration", "1.5"
    )
    assert code == 0
    assert "MAVLink is disabled" in capsys.readouterr().err
    first = lines[0]
    assert "since power-on - | air - | radio - | heartbeat age - |" in first
    assert "5 V -" in first
    assert "DROPOUT" not in first
    assert any(line.startswith("rows: ") for line in lines)


def test_log_exits_2_when_the_listener_cannot_bind(
    tmp_path: Path, closed_port: int, capsys: pytest.CaptureFixture[str]
) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        config = write_config(tmp_path, closed_port, mavlink=f"listen_port = {port}")
        code, lines = run("--config", config, "thermal", "log", "--duration", "1")
    assert (code, lines) == (2, [])
    assert f"UDP port {port}" in capsys.readouterr().err
    assert not (tmp_path / "data" / "thermal").exists()


def test_log_exits_2_when_thermal_is_disabled(
    tmp_path: Path, closed_port: int, capsys: pytest.CaptureFixture[str]
) -> None:
    config = write_config(tmp_path, closed_port, thermal="enabled = false")
    assert run("--config", config, "thermal", "log", "--duration", "1") == (2, [])
    assert "thermal.enabled is false" in capsys.readouterr().err


def test_log_exits_2_when_the_run_cannot_start(
    tmp_path: Path, closed_port: int, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "thermal").write_text("a file")
    config = write_config(tmp_path, closed_port)
    code, _ = run("--config", config, "thermal", "log", "--duration", "1")
    assert code == 2
    err = capsys.readouterr().err
    assert "the run failed" in err
    assert str(tmp_path) not in err


# -- thermal runs and stats ---------------------------------------------------------------


@pytest.fixture
def runs_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "data" / "thermal"
    directory.mkdir(parents=True)
    return directory


def test_runs_lists_the_saved_runs(tmp_path: Path, runs_dir: Path, closed_port: int) -> None:
    older = write_run(runs_dir, "first, cold", BASE, [40.0, 45.0])
    newer = write_run(runs_dir, "second", BASE + 3600, [50.0, 61.5, 55.0])
    code, lines = run("--config", write_config(tmp_path, closed_port), "thermal", "runs")
    assert code == 0
    assert lines == [
        f"{newer} | second | 2027-01-15T09:00:00Z | 2.0 s | peak 61.50 C",
        f"{older} | first, cold | 2027-01-15T08:00:00Z | 1.0 s | peak 45.00 C",
    ]


def test_runs_with_no_run_prints_nothing(tmp_path: Path, closed_port: int) -> None:
    assert run("--config", write_config(tmp_path, closed_port), "thermal", "runs") == (0, [])


def test_stats_latest_and_by_name(tmp_path: Path, runs_dir: Path, closed_port: int) -> None:
    older = write_run(runs_dir, "first", BASE, [40.0, 45.0])
    newer = write_run(runs_dir, "second", BASE + 3600, [50.0, 61.5, 55.0])
    config = write_config(tmp_path, closed_port)
    code, lines = run("--config", config, "thermal", "stats", "--latest")
    assert code == 0
    assert lines[0] == f"{newer}: second"
    assert "  samples: 3, duration 2.0 s" in lines
    assert "  peak air temperature: 61.50 C at 11.0 s" in lines
    assert "  first dropout: at -, air temperature -" in lines
    assert "  dropouts: 0, total 0.0 s" in lines
    assert "  lowest 5 V: 5.000 V" in lines
    assert "  flight controller restarts: 0" in lines

    assert run("--config", config, "thermal", "stats")[1] == lines
    code, lines = run("--config", config, "thermal", "stats", older, newer)
    assert code == 0
    assert lines[0] == f"{older}: first"
    assert f"{newer}: second" in lines


@pytest.mark.parametrize("name", ["missing.csv", "../test.toml", "/etc/passwd", ".."])
def test_stats_exits_2_for_a_missing_or_unsafe_name(
    tmp_path: Path, runs_dir: Path, closed_port: int, name: str
) -> None:
    write_run(runs_dir, "first", BASE, [40.0])
    assert run("--config", write_config(tmp_path, closed_port), "thermal", "stats", name) == (
        2,
        [],
    )


def test_stats_exits_2_with_no_run(
    tmp_path: Path, closed_port: int, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run("--config", write_config(tmp_path, closed_port), "thermal", "stats") == (2, [])
    assert "there is no thermal run" in capsys.readouterr().err


# -- no request from preflight and monitor ------------------------------------------------


class FakeReaders:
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


def test_preflight_and_monitor_make_no_page_request(
    tmp_path: Path, closed_port: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("gcspanel.engine.SystemReaders", FakeReaders)
    with page_sim() as page:
        config = write_config(
            tmp_path,
            closed_port,
            thermal=f'page_url = "{page.server.url}"\npage_interval_s = 1',
        )
        code, _ = run("--config", config, "preflight")
        assert code in (0, 1)
        assert run("--config", config, "monitor", "--duration", "2.5", "--no-record")[0] == 0
    assert page.requests == 0


# -- sim temperature ----------------------------------------------------------------------


def test_sim_temperature_serves_until_interrupted() -> None:
    argv = [sys.executable, "-c", RUN_CLI, "sim", "temperature", "--port", "0"]
    with subprocess.Popen(argv, stdout=subprocess.PIPE, text=True) as process:
        try:
            assert process.stdout is not None
            line = process.stdout.readline()
            match = re.search(r"on http://127\.0\.0\.1:(\d+)/$", line.strip())
            assert match is not None, line
            assert "thermal.page_url" in process.stdout.readline()
            connection = http.client.HTTPConnection("127.0.0.1", int(match[1]), timeout=5)
            try:
                connection.request("GET", "/")
                response = connection.getresponse()
                assert response.status == 200
                assert response.read() == b'{"soc":40,"radio":33}'
            finally:
                connection.close()
            process.send_signal(signal.SIGINT)
            assert process.wait(timeout=10) == 0
        finally:
            process.kill()


def test_thermal_help_exits_0() -> None:
    assert run("thermal", "--help")[0] == 0
