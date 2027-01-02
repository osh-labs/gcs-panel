"""A snapshot that changes no state and no color does no style work (plan gui-cpu, S1).

Qt restyles a widget on every setStyleSheet call, even with the sheet it already has. The pages
are drawn ten times a second, so each call that changes nothing costs CPU on the ground station.
These tests count the calls. Tested against simulator (offscreen).
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import fields, replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from pytestqt.qtbot import QtBot

from gcspanel.clock import FakeClock
from gcspanel.config import LoadedConfig, load_config
from gcspanel.engine import CheckView, Engine, EngineSnapshot
from gcspanel.mavlink.types import (
    ArmedState,
    ArmedView,
    InspectorRow,
    InspectorSnapshot,
    LastKnown,
    RadioStatusView,
    SourceStats,
    TelemetrySnapshot,
)
from gcspanel.monitor import LinkMonitor, StreamView
from gcspanel.system.checks import CHECK_IDS, CheckResult, Status
from gcspanel.system.readers import SystemReaders
from gcspanel.thermal.types import (
    SERIES,
    RunView,
    ThermalPlot,
    ThermalSample,
    ThermalSnapshot,
)
from gcspanel.wfb.client import ClientEvent, StatsClient
from gcspanel.wfb.model import (
    AntennaEntry,
    RxMetrics,
    RxRecord,
    SessionInfo,
    antenna_views,
    best_antenna,
)
from gcspanel_app import theme
from gcspanel_app.app import build_window
from gcspanel_app.pages.preflight import CheckRow, PreflightPage
from gcspanel_app.session import Session
from gcspanel_app.shell import MainWindow

STEP_S = 0.1  # the ages grow by this much between two snapshots, as at 10 Hz


class SilentClient(StatsClient):
    def poll(self, timeout_s: float = 0.1) -> list[ClientEvent]:
        return []


@pytest.fixture
def cfg(tmp_path: Path) -> LoadedConfig:
    return load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path)


@pytest.fixture
def themed(qapp: QApplication) -> Iterator[None]:
    before = qapp.style().objectName(), qapp.palette(), qapp.font(), qapp.styleSheet()
    theme.apply_theme(qapp)
    yield
    qapp.setStyle(before[0])
    qapp.setPalette(before[1])
    qapp.setFont(before[2])
    qapp.setStyleSheet(before[3])


@pytest.fixture
def window(themed: None, qtbot: QtBot, cfg: LoadedConfig) -> Iterator[MainWindow]:
    clock = FakeClock()
    engine = Engine(
        cfg.config,
        clock=clock,
        client=SilentClient("127.0.0.1", 18103, clock=clock),
        recorder=None,
        readers=SystemReaders(timeout_s=1.0),
    )
    session = Session(engine, cfg.config, threaded=False)
    window = build_window(cfg, session)
    qtbot.addWidget(window)
    window.show()
    yield window
    session.stop()


@pytest.fixture
def sheets(monkeypatch: pytest.MonkeyPatch) -> list[QWidget]:
    """The widgets given a style sheet since the fixture was made, one entry per call."""
    calls: list[QWidget] = []
    original = QWidget.setStyleSheet

    def counting(self: QWidget, sheet: str) -> None:
        calls.append(self)
        original(self, sheet)

    monkeypatch.setattr(QWidget, "setStyleSheet", counting)
    return calls


def stream(stream_id: str, state: str, age_s: float) -> StreamView:
    entry = AntennaEntry(0, 5825, 1, 20, 100, -52, -50, -48, 18, 20, 22)
    record = RxRecord(
        stream_id=stream_id,
        timestamp=1.0,
        interval={"all": 100, "out": 90},
        total={},
        antennas=(entry,),
        session=SessionInfo("VDM_RS", 8, 12),
        session_reported=True,
    )
    views = antenna_views(record)
    metrics = RxMetrics(0.05, 0.0, 7, 0, 8_250_000.0, 1.0, False)
    return StreamView(
        stream_id, "rx", state, age_s, record, None, metrics, views, best_antenna(views)
    )


def telemetry(age_s: float) -> TelemetrySnapshot:
    inspector = InspectorSnapshot(
        rows=tuple(
            InspectorRow(1, 1, f"MESSAGE_{n}", n, 5, 4.0, 0.2, {f"field_{i}": i for i in range(5)})
            for n in range(6)
        ),
        sources=(SourceStats(1, 1, "vehicle", 100, 2, 7), SourceStats(3, 68, "radio", 50, 0, 0)),
        log=(),
        radio=RadioStatusView(-52, -60, -95, False, True, 3, 12, 0.5),
        bad_bytes=0,
        dropped_rows=0,
    )
    state = ArmedState.DISARMED
    armed = ArmedView(state, age_s, LastKnown(state, 1_800_000_000.0), age_s)
    return TelemetrySnapshot(armed, inspector, True, "127.0.0.1:14551", 160)


def check(check_id: str, age_s: float, status: Status = Status.PASS) -> CheckView:
    result = CheckResult(check_id, check_id, status, "some value", "some detail", 0.0, 0.0)
    return CheckView(result, age_s, False)


def thermal(age_s: float) -> ThermalSnapshot:
    """A snapshot of the thermal page whose plot data does not change between steps."""
    sample: dict[str, Any] = dict.fromkeys(f.name for f in fields(ThermalSample))
    sample.update(
        t_utc=1_800_000_000.0,
        t0_source="fc_boot",
        since_up_s=125.0,
        air_temp_c=52.0,
        air_temp_src="page",
        radio_temp_c=61.0,
        fc_hb_age_s=0.4,
        fc_hb_count=1,
        air_msg_age_s=0.6,
        air_msg_count=3,
        link_state="CONNECTED",
        loss_after_pct=0.5,
        fc_vcc_v=5.02,
        batt_v=16.2,
        armed="DISARMED",
        dropout=False,
        events=(),
    )
    x = (-3.0, -2.0, -1.0)
    return ThermalSnapshot(
        sample=ThermalSample(**sample),
        sample_age_s=age_s,
        plot=ThermalPlot(600.0, 1, {name: (x, (40.0, None, 41.0)) for name in SERIES}, ()),
        run=RunView(True, "", "run.csv", 60.0, 60, None, ""),
        page_ok=True,
        page_detail="answering",
    )


def make_snapshot(
    cfg: LoadedConfig,
    *,
    step: int = 0,
    primary_state: str = "OK",
    failed_check: str | None = None,
) -> EngineSnapshot:
    """Streams, telemetry, and a result for every check. `step` adds STEP_S to every age.

    The ages start well inside the stale limit, and a few steps keep them there.
    """
    extra = step * STEP_S
    primary = stream("video rx", primary_state, 0.5 + extra)
    streams = (primary, stream("tunnel rx", "OK", 0.7 + extra))
    link: dict[str, Any] = {
        "connected": True,
        "primary": primary,
        "streams": streams,
        "channel": 165,
        "freq_mhz": 5825,
        "bw_mhz": 20,
        "last_record_age_s": 0.5 + extra,
        "t_utc": 1_800_000_000.0,
    }
    empty = LinkMonitor(cfg.config, clock=FakeClock(), recorder=None).tick()
    checks = tuple(
        check(name, 0.8 + extra, Status.FAIL if name == failed_check else Status.PASS)
        for name in CHECK_IDS
    )
    return EngineSnapshot(
        replace(empty, **link),
        checks,
        True,
        {},
        "test-host",
        telemetry=telemetry(0.4 + extra),
        thermal=thermal(0.5 + extra),
    )


def page_titles(window: MainWindow) -> list[str]:
    return [button.text() for button in window.page_buttons.buttons()]


def preflight_page(window: MainWindow) -> PreflightPage:
    (page,) = (
        window.stack.widget(n)
        for n in range(window.stack.count())
        if isinstance(window.stack.widget(n), PreflightPage)
    )
    assert isinstance(page, PreflightPage)
    return page


def show_page(window: MainWindow, title: str) -> None:
    button = next(b for b in window.page_buttons.buttons() if b.text() == title)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


def test_every_page_is_checked(window: MainWindow) -> None:
    assert len(page_titles(window)) >= 5


@pytest.mark.parametrize("index", range(7))
def test_an_unchanged_snapshot_does_no_style_work(
    window: MainWindow, cfg: LoadedConfig, sheets: list[QWidget], index: int
) -> None:
    titles = page_titles(window)
    if index >= len(titles):
        pytest.skip("no such page in this build")
    show_page(window, titles[index])
    window.apply(make_snapshot(cfg))
    sheets.clear()

    window.apply(make_snapshot(cfg))
    assert [type(w).__name__ for w in sheets] == [], "same snapshot"

    window.apply(make_snapshot(cfg, step=1))
    window.apply(make_snapshot(cfg, step=2))
    assert [type(w).__name__ for w in sheets] == [], "only the ages grew"


@pytest.mark.parametrize("index", range(7))
def test_a_changed_state_is_still_shown(
    window: MainWindow, cfg: LoadedConfig, sheets: list[QWidget], index: int
) -> None:
    """The guard must not freeze the display."""
    titles = page_titles(window)
    if index >= len(titles):
        pytest.skip("no such page in this build")
    show_page(window, titles[index])
    window.apply(make_snapshot(cfg))
    assert window.strip.badge.state_text() == "OK"
    sheets.clear()

    window.apply(make_snapshot(cfg, step=1, primary_state="STALE", failed_check=CHECK_IDS[0]))
    assert sheets
    assert window.strip.badge.state_text() == "STALE"
    # A hidden page gets the newest snapshot when it is opened (plan gui-cpu O2).
    show_page(window, "PREFLIGHT")
    row = preflight_page(window).rows[CHECK_IDS[0]]
    assert row.badge.state_text() == "FAIL"
    assert row.state == "FAIL"


def test_a_check_row_whose_age_alone_changed_sets_only_the_age_text(
    themed: None, qtbot: QtBot, sheets: list[QWidget]
) -> None:
    row = CheckRow("Kernel")
    qtbot.addWidget(row)
    row.set_view(check("kernel", 0.8), show_age=True)
    assert row.ran.text() == "ran 0.8 s ago"
    sheets.clear()

    row.set_view(check("kernel", 0.9), show_age=True)
    assert row.ran.text() == "ran 0.9 s ago"
    assert sheets == []
    assert row.badge.state_text() == "PASS"
