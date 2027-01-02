"""The window draws a snapshot at most once per `ui.render_interval_ms` (plan gui-cpu, S2, O1).

The first snapshot, a change of the armed state, and an engine failure are drawn at once. The
stale state still shows when the snapshots stop. Tested against simulator (offscreen).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QElapsedTimer
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from gcspanel.clock import FakeClock
from gcspanel.config import LoadedConfig, load_config
from gcspanel.engine import Engine, EngineSnapshot
from gcspanel.mavlink.types import (
    ArmedState,
    ArmedView,
    InspectorSnapshot,
    LastKnown,
    TelemetrySnapshot,
)
from gcspanel.monitor import LinkMonitor, StreamView
from gcspanel.system.readers import SystemReaders
from gcspanel.wfb.client import ClientEvent, StatsClient
from gcspanel.wfb.model import (
    AntennaEntry,
    RxMetrics,
    RxRecord,
    RxState,
    SessionInfo,
    antenna_views,
    best_antenna,
)
from gcspanel_app import theme
from gcspanel_app.app import build_window
from gcspanel_app.session import Session
from gcspanel_app.shell import MainWindow

type MakeWindow = Callable[[int], MainWindow]
type MakeSnapshot = Callable[..., EngineSnapshot]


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
def make_window(themed: None, qtbot: QtBot, cfg: LoadedConfig) -> Iterator[MakeWindow]:
    sessions: list[Session] = []

    def make(interval_ms: int) -> MainWindow:
        config = replace(cfg.config, ui=replace(cfg.config.ui, render_interval_ms=interval_ms))
        loaded = replace(cfg, config=config)
        clock = FakeClock()
        engine = Engine(
            config,
            clock=clock,
            client=SilentClient("127.0.0.1", 18103, clock=clock),
            recorder=None,
            readers=SystemReaders(timeout_s=1.0),
        )
        session = Session(engine, config, threaded=False)
        sessions.append(session)
        window = build_window(loaded, session)
        window.session_for_test = session  # type: ignore[attr-defined]
        qtbot.addWidget(window)
        return window

    yield make
    for session in sessions:
        session.stop()


@pytest.fixture
def window(make_window: MakeWindow) -> MainWindow:
    return make_window(250)


def test_the_default_interval_is_250_ms(cfg: LoadedConfig) -> None:
    assert cfg.config.ui.render_interval_ms == 250


def stream(state: str = "OK", age_s: float | None = 0.5) -> StreamView:
    entry = AntennaEntry(0, 5825, 1, 20, 100, -52, -50, -48, 18, 20, 22)
    record = RxRecord(
        stream_id="video rx",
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
        "video rx", "rx", state, age_s, record, None, metrics, views, best_antenna(views)
    )


def telemetry(state: ArmedState) -> TelemetrySnapshot:
    inspector = InspectorSnapshot(
        rows=(), sources=(), log=(), radio=None, bad_bytes=0, dropped_rows=0
    )
    armed = ArmedView(state, 0.4, LastKnown(state, 1_800_000_000.0), 0.4)
    return TelemetrySnapshot(armed, inspector, True, "127.0.0.1:14551", 160)


@pytest.fixture
def snap(cfg: LoadedConfig) -> MakeSnapshot:
    empty = LinkMonitor(cfg.config, clock=FakeClock(), recorder=None).tick()

    def make(
        state: str = "OK", age_s: float | None = 0.5, armed: ArmedState | None = None
    ) -> EngineSnapshot:
        primary = stream(state, age_s)
        values: dict[str, Any] = {
            "connected": state != RxState.DISCONNECTED,
            "primary": primary,
            "streams": (primary,),
            "channel": 165,
            "freq_mhz": 5825,
            "bw_mhz": 20,
            "last_record_age_s": age_s,
            "t_utc": 1_800_000_000.0,
        }
        result = EngineSnapshot(replace(empty, **values), (), False, {}, "test-host")
        return result if armed is None else replace(result, telemetry=telemetry(armed))

    return make


def link_state(window: MainWindow) -> str:
    return window.strip.badge.state_text()


def armed_state(window: MainWindow) -> str:
    badge = window.strip.armed_badge
    assert badge is not None
    return badge.state_text()


def offer_for(window: MainWindow, snapshot: EngineSnapshot, count: int, step_ms: int) -> None:
    """Offer the snapshot `count` times, one every `step_ms` on the wall clock."""
    started = QElapsedTimer()
    started.start()
    for index in range(count):
        while started.elapsed() < index * step_ms:
            QApplication.processEvents()
        window.offer(snapshot)


def test_a_second_snapshot_is_drawn_within_the_interval(
    qtbot: QtBot, window: MainWindow, snap: MakeSnapshot
) -> None:
    window.offer(snap("OK"))
    window.offer(snap("STALE"))
    assert link_state(window) == "OK"
    qtbot.waitUntil(lambda: link_state(window) == "STALE", timeout=400)


def test_at_most_one_draw_per_interval(window: MainWindow, snap: MakeSnapshot) -> None:
    before = window.renders
    offer_for(window, snap(), count=20, step_ms=50)
    assert 1 <= window.renders - before <= 6


def test_an_interval_of_0_draws_every_snapshot(make_window: MakeWindow, snap: MakeSnapshot) -> None:
    window = make_window(0)
    # Without snapshots for 200 ms the feed check would add draws of its own.
    window._feed_timer.stop()
    before = window.renders
    offer_for(window, snap(), count=20, step_ms=50)
    assert window.renders - before == 20


@pytest.mark.parametrize("change", [ArmedState.ARMED, ArmedState.UNKNOWN])
def test_a_change_of_the_armed_state_is_drawn_at_once(
    window: MainWindow, snap: MakeSnapshot, change: ArmedState
) -> None:
    window.offer(snap(armed=ArmedState.DISARMED))
    assert armed_state(window) == "DISARMED"
    window.offer(snap(armed=change))
    assert armed_state(window) == change.value


def test_telemetry_that_goes_away_or_appears_is_drawn_at_once(
    window: MainWindow, snap: MakeSnapshot
) -> None:
    window.offer(snap(armed=ArmedState.ARMED))
    assert armed_state(window) == "ARMED"
    window.offer(snap())
    assert armed_state(window) == "UNKNOWN"
    window.offer(snap(armed=ArmedState.ARMED))
    assert armed_state(window) == "ARMED"


def test_the_window_notices_silence_after_an_offer(
    qtbot: QtBot, window: MainWindow, snap: MakeSnapshot
) -> None:
    window.offer(snap(age_s=2.9))
    assert link_state(window) == "OK"
    qtbot.waitUntil(lambda: link_state(window) == "STALE", timeout=1000)


def test_a_failure_is_drawn_at_once_and_stays(
    qtbot: QtBot, window: MainWindow, snap: MakeSnapshot
) -> None:
    window.offer(snap(armed=ArmedState.DISARMED))
    window.offer(snap(armed=ArmedState.DISARMED))  # waits for its draw
    window.show_failure("engine stopped")
    assert link_state(window) == "STALE"
    assert armed_state(window) == "UNKNOWN"
    qtbot.wait(600)
    assert link_state(window) == "STALE"
    assert armed_state(window) == "UNKNOWN"


def test_the_session_feeds_the_window_through_offer(
    qtbot: QtBot, window: MainWindow, snap: MakeSnapshot
) -> None:
    session: Session = window.session_for_test  # type: ignore[attr-defined]
    before = window.renders
    session.snapshot.emit(snap("OK"))
    session.snapshot.emit(snap("STALE"))
    # apply would have drawn the second at once.
    assert link_state(window) == "OK"
    assert window.renders - before == 1
    qtbot.waitUntil(lambda: link_state(window) == "STALE", timeout=400)
