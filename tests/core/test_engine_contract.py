"""The engine interface that the CLI, the GUI, and the telemetry slices build on."""

from __future__ import annotations

import json
import time
from collections import deque
from collections.abc import Mapping
from dataclasses import fields, replace
from pathlib import Path

import pytest

from gcspanel.airunit.service import BenchService
from gcspanel.airunit.types import BenchOp, BenchOutcome, BenchSnapshot
from gcspanel.clock import FakeClock
from gcspanel.config import load_config
from gcspanel.control.actionlog import ActionLog
from gcspanel.control.client import HelperClient
from gcspanel.control.service import GroundControls
from gcspanel.control.types import Action, ControlsSnapshot
from gcspanel.engine import (
    CheckView,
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
from gcspanel.mavlink.listener import MavListener
from gcspanel.mavlink.types import ArmedState, TelemetrySnapshot
from gcspanel.monitor import LinkSnapshot, Marker, PlotData, StreamView
from gcspanel.sim.scenarios import settings_line
from gcspanel.system.checks import CHECK_IDS, CheckResult
from gcspanel.system.readers import CommandResult
from gcspanel.thermal.types import SERIES, RunView, ThermalSnapshot
from gcspanel.wfb.client import ClientEvent, Connected, Line, StatsClient
from gcspanel.wfb.history import WindowStats

ANTENNA = {"freq": 5825, "mcs": 1, "bw": 20, "pkt_recv": 9, "rssi_avg": -50, "snr_avg": 30}
RECORD = {
    "type": "rx",
    "id": "video rx",
    "timestamp": 1_800_000_000.0,
    "packets": {
        "all": [9, 9],
        "out": [8, 8],
        "lost": [0, 0],
        "out_bytes": [800, 800],
        "frags": [12, 12],
        "frags_lost": [0, 0],
        "fec_rec": [0, 0],
    },
    "rx_ant_stats": [{"ant": 0, **ANTENNA}, {"ant": 0x101, **ANTENNA}],
    "session": {"fec_type": "VDM_RS", "fec_k": 8, "fec_n": 12},
}


class ScriptedClient(StatsClient):
    def __init__(self, clock: FakeClock) -> None:
        super().__init__("127.0.0.1", 18103, clock=clock)
        self.script: deque[list[ClientEvent]] = deque()

    def poll(self, timeout_s: float = 0.1) -> list[ClientEvent]:
        return self.script.popleft() if self.script else []


class NoReaders:
    """A system where nothing can be read."""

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

    def kernel_release(self) -> str | None:
        return None


@pytest.fixture
def client(fake_clock: FakeClock) -> ScriptedClient:
    client = ScriptedClient(fake_clock)
    mono, utc = fake_clock.monotonic(), fake_clock.utc()
    client.script.append(
        [
            Connected(mono, utc),
            Line(mono, utc, settings_line().strip()),
            Line(mono, utc, json.dumps(RECORD).encode()),
        ]
    )
    return client


@pytest.fixture
def engine(tmp_path: Path, fake_clock: FakeClock, client: ScriptedClient) -> Engine:
    cfg = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path).config
    return Engine(cfg, clock=fake_clock, client=client, recorder=None, readers=NoReaders())


def test_snapshot_fields_and_types(engine: Engine, fake_clock: FakeClock) -> None:
    snapshot = engine.step()
    assert [f.name for f in fields(EngineSnapshot)] == [
        "link",
        "preflight",
        "preflight_active",
        "manual",
        "host",
        "telemetry",
        "controls",
        "bench",
        "thermal",
    ]
    assert snapshot.telemetry is None
    assert snapshot.controls is None
    assert snapshot.bench is None
    assert snapshot.preflight == () and snapshot.preflight_active is False
    assert isinstance(snapshot.manual, Mapping) and dict(snapshot.manual) == {
        "antennas": False,
        "props_off": False,
    }
    assert isinstance(snapshot.host, str)

    link = snapshot.link
    assert isinstance(link, LinkSnapshot)
    values = {f.name: getattr(link, f.name) for f in fields(LinkSnapshot)}
    primary, plots = values.pop("primary"), values.pop("plots")
    assert values == {
        "seq": 1,
        "t_mono": fake_clock.monotonic(),
        "t_utc": fake_clock.utc(),
        "connected": True,
        "primary_id": "video rx",
        "streams": (primary,),
        "wfb_version": "26.11",
        "channel": 165,
        "region": "US",
        "freq_mhz": 5825,
        "bw_mhz": 20,
        "mcs": 1,
        "channel_mismatch": False,
        "interval_s": 1.0,
        "interval_assumed": False,
        "last_record_age_s": 0.0,
        "markers": (),
        "recording": False,
        "rec_elapsed_s": None,
        "rec_file": None,
        "parse_errors": 0,
    }

    assert isinstance(primary, StreamView)
    assert (primary.stream_id, primary.kind, primary.state) == ("video rx", "rx", "OK")
    assert type(primary.state) is str
    assert primary.rx is not None and primary.tx is None and primary.metrics is not None
    assert len(primary.antennas) == 2 and primary.best in primary.antennas

    assert isinstance(plots, PlotData)
    assert plots.window_s == 300.0
    names = {"loss_before", "loss_after", "fec_rec", "bitrate", "best_rssi", "best_snr"}
    names |= {"rssi:0:0", "snr:0:0", "rssi:1:1", "snr:1:1"}
    assert set(plots.series) == set(plots.stats) == names
    assert plots.series["best_rssi"] == ((0.0,), (-50,))
    assert isinstance(plots.stats["best_rssi"], WindowStats)
    assert plots.markers == ()


def test_the_base_series_exist_before_the_first_record(
    engine: Engine, client: ScriptedClient
) -> None:
    client.script.clear()
    plots = engine.step().link.plots
    assert plots.series["loss_after"] == ((), ())
    assert plots.stats["loss_after"].count == 0


def test_mark_and_note(engine: Engine, fake_clock: FakeClock) -> None:
    engine.post(Mark())
    snapshot = engine.step()
    marker = Marker(1, fake_clock.monotonic(), fake_clock.utc(), None)
    assert snapshot.link.markers == (marker,)
    assert snapshot.link.plots.markers == ((0.0, 1),)
    engine.post(SetNote(1, "freeze"))
    assert engine.step().link.markers[0].note == "freeze"


def test_set_window(engine: Engine) -> None:
    before = engine.step().link.plots
    engine.post(SetWindow(1))
    after = engine.step().link.plots
    assert (after.window_s, after.data_seq) == (60.0, before.data_seq + 1)


def test_set_manual(engine: Engine) -> None:
    before = engine.step()
    engine.post(SetManual("antennas", True))
    engine.post(SetManual("not a check", True))
    engine.post(SetManual("props_off", True))  # no bench service: stays false
    assert dict(engine.step().manual) == {"antennas": True, "props_off": False}
    assert dict(before.manual) == {"antennas": False, "props_off": False}  # never changes


def test_set_preflight_active(engine: Engine) -> None:
    engine.post(SetPreflightActive(True))
    snapshot = engine.step()
    assert snapshot.preflight_active
    deadline = time.monotonic() + 5
    while not snapshot.preflight and time.monotonic() < deadline:
        time.sleep(0.001)
        snapshot = engine.step()
    assert all(isinstance(view, CheckView) for view in snapshot.preflight)
    assert all(isinstance(view.result, CheckResult) for view in snapshot.preflight)
    assert tuple(view.result.check_id for view in snapshot.preflight) == CHECK_IDS
    assert {(view.age_s, view.stale) for view in snapshot.preflight} == {(0.0, False)}
    engine.post(SetPreflightActive(False))
    assert not engine.step().preflight_active


@pytest.mark.parametrize("enabled", [True, False])
def test_telemetry(
    tmp_path: Path, fake_clock: FakeClock, client: ScriptedClient, enabled: bool
) -> None:
    cfg = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path).config
    cfg = replace(cfg, mavlink=replace(cfg.mavlink, enabled=enabled))
    engine = Engine(
        cfg,
        clock=fake_clock,
        client=client,
        recorder=None,
        readers=NoReaders(),
        listener=MavListener("127.0.0.1", 0, clock=fake_clock),
    )
    telemetry = engine.step().telemetry
    engine.close()
    if not enabled:
        assert telemetry is None
        return
    assert isinstance(telemetry, TelemetrySnapshot)
    assert telemetry.armed.state is ArmedState.UNKNOWN
    assert telemetry.armed.last_known.state is ArmedState.UNKNOWN
    assert telemetry.inspector.rows == () and telemetry.inspector.log == ()
    assert (telemetry.listener_ok, telemetry.datagrams) == (True, 0)


def test_controls(tmp_path: Path, fake_clock: FakeClock, client: ScriptedClient) -> None:
    cfg = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path).config

    def launcher(argv: tuple[str, ...], timeout_s: float) -> tuple[int, str] | None:
        raise AssertionError("a locked control must not start the helper")

    controls = GroundControls(
        cfg,
        clock=fake_clock,
        readers=NoReaders(),
        client=HelperClient("pkexec", launcher=launcher),
        log=ActionLog(tmp_path / "data", clock=fake_clock),
        threaded=False,
    )
    engine = Engine(
        cfg,
        clock=fake_clock,
        client=client,
        recorder=None,
        readers=NoReaders(),
        controls=controls,
    )
    engine.post(SetControlsActive(True))
    engine.post(RunControl(Action.LINK_RESTART))
    engine.post(LaunchApp("qgc"))
    snapshot = engine.step().controls
    engine.close()
    assert isinstance(snapshot, ControlsSnapshot)
    assert snapshot.locked and not snapshot.demo
    assert set(snapshot.permits) == {action.value for action in Action}
    assert snapshot.launchers == ()
    assert RunControl(Action.SET_POWER, 1) == RunControl(Action.SET_POWER, index=1, override=False)


def test_bench(tmp_path: Path, fake_clock: FakeClock, client: ScriptedClient) -> None:
    cfg = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path).config
    bench = BenchService(
        cfg,
        clock=fake_clock,
        transport=None,
        log=ActionLog(tmp_path / "data", clock=fake_clock),
        threaded=False,
    )
    engine = Engine(
        cfg, clock=fake_clock, client=client, recorder=None, readers=NoReaders(), bench=bench
    )
    first = engine.step()
    engine.post(SetBenchActive(True))
    engine.post(SetManual("props_off", True))
    engine.post(RunBench(BenchOp.READ))
    snapshot = engine.step()
    engine.close()
    assert isinstance(first.bench, BenchSnapshot)
    assert dict(first.manual) == {"antennas": False, "props_off": False}
    assert isinstance(snapshot.bench, BenchSnapshot)
    assert snapshot.bench.locked and not snapshot.bench.configured
    # Without telemetry the gate blocks, so the check returns to false.
    assert dict(snapshot.manual)["props_off"] is snapshot.bench.props_off is False
    last = snapshot.bench.last
    assert last is not None and last.outcome is BenchOutcome.REFUSED
    assert RunBench(BenchOp.SET_CHANNEL, 165) == RunBench(BenchOp.SET_CHANNEL, value=165)


@pytest.mark.parametrize("enabled", [True, False])
def test_thermal(
    tmp_path: Path, fake_clock: FakeClock, client: ScriptedClient, enabled: bool
) -> None:
    cfg = load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path).config
    cfg = replace(cfg, thermal=replace(cfg.thermal, enabled=enabled))
    engine = Engine(
        cfg,
        clock=fake_clock,
        client=client,
        recorder=None,
        readers=NoReaders(),
        run_dir=tmp_path / "runs",
    )
    first = engine.step().thermal
    engine.post(StartRun("bench run"))
    fake_clock.advance(1.0)
    started = engine.step().thermal
    engine.post(StopRun())
    fake_clock.advance(1.0)
    stopped = engine.step().thermal
    engine.close()
    if not enabled:
        assert first is started is stopped is None
        assert not (tmp_path / "runs").exists()
        return
    assert isinstance(first, ThermalSnapshot)
    assert set(first.plot.series) == set(SERIES)
    assert isinstance(first.run, RunView) and not first.run.active
    assert started is not None and started.run.active
    assert stopped is not None and not stopped.run.active
    assert StartRun() == StartRun(label="") and StopRun() == StopRun()
