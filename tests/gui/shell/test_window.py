from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import fields as dataclass_fields
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget
from pytestqt.qtbot import QtBot

from gcspanel.airunit.types import (
    AirFiles,
    BenchOp,
    BenchSnapshot,
    Connection,
)
from gcspanel.clock import FakeClock
from gcspanel.config import LoadedConfig, load_config
from gcspanel.control.interlock import decide
from gcspanel.control.types import (
    Action,
    ControlsSnapshot,
    GroundState,
    GroundView,
    LauncherView,
)
from gcspanel.engine import (
    CheckView,
    Command,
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
    StartRun,
    StopRun,
)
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
from gcspanel.monitor import LinkMonitor, Marker, StreamView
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
    RxState,
    SessionInfo,
    antenna_views,
    best_antenna,
)
from gcspanel_app import theme
from gcspanel_app.app import build_window, main
from gcspanel_app.pages import bench as bench_module
from gcspanel_app.pages.bench import BenchPage
from gcspanel_app.pages.controls import NOT_AVAILABLE, ControlsPage
from gcspanel_app.pages.link import LinkPage
from gcspanel_app.pages.preflight import PreflightPage
from gcspanel_app.pages.telemetry import TelemetryPage
from gcspanel_app.pages.thermal import ThermalPage
from gcspanel_app.session import Session
from gcspanel_app.shell import MainWindow, PageSpec
from gcspanel_app.shell.marker_sheet import SHEET_PX
from gcspanel_app.widgets import HoldButton

PAGE_PX = 676  # height of the page at the minimum window size (plan ui-signal, Ref A)
NAV_PX, STATUS_PX, FOOTER_PX = 56, 36, 32
TITLES = ["Link", "Preflight", "Telemetry", "Thermal", "Controls", "Bench", "Settings"]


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
def session(qtbot: QtBot, cfg: LoadedConfig, fake_clock: FakeClock) -> Iterator[Session]:
    engine = Engine(
        cfg.config,
        clock=fake_clock,
        client=SilentClient("127.0.0.1", 18103, clock=fake_clock),
        recorder=None,
        readers=SystemReaders(timeout_s=1.0),
    )
    session = Session(engine, cfg.config, threaded=False)
    yield session
    session.stop()


@pytest.fixture
def window(themed: None, qtbot: QtBot, cfg: LoadedConfig, session: Session) -> MainWindow:
    window = build_window(cfg, session)
    qtbot.addWidget(window)
    return window


type MakeSnapshot = Callable[..., EngineSnapshot]


def stream(stream_id: str, state: str = "OK", age_s: float | None = 0.5) -> StreamView:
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


@pytest.fixture
def snap(cfg: LoadedConfig) -> MakeSnapshot:
    empty = LinkMonitor(cfg.config, clock=FakeClock(), recorder=None).tick()

    def make(state: str = "OK", age_s: float | None = 0.5, **link: Any) -> EngineSnapshot:
        primary = stream("video rx", state, age_s)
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
        return EngineSnapshot(replace(empty, **(values | link)), (), False, {}, "test-host")

    return make


def telemetry(state: ArmedState = ArmedState.ARMED, age_s: float | None = 0.4) -> TelemetrySnapshot:
    inspector = InspectorSnapshot(
        rows=tuple(
            InspectorRow(1, 1, f"MESSAGE_{n}", n, 5, 4.0, 0.2, {f"field_{i}": i for i in range(20)})
            for n in range(12)
        ),
        sources=(
            SourceStats(1, 1, "vehicle", 100, 2, 7),
            SourceStats(3, 68, "radio", 50, 0, 0),
            SourceStats(42, 190, "other", 10, 0, 0),
        ),
        log=(),
        radio=RadioStatusView(-52, -60, -95, False, True, 3, 12, 0.5),
        bad_bytes=0,
        dropped_rows=0,
    )
    armed = ArmedView(state, age_s, LastKnown(state, 1_800_000_000.0), age_s)
    return TelemetrySnapshot(armed, inspector, True, "127.0.0.1:14551", 160)


def controls(armed: ArmedView | None, ground_age_s: float = 1.2) -> ControlsSnapshot:
    ground = GroundState("active", 2, 1, "monitor", 165, 1000.0, 1_800_000_000.0)
    return ControlsSnapshot(
        locked=False,
        lock_text="",
        demo=True,
        permits={action.value: decide(action, armed) for action in Action},
        ground=GroundView(ground, ground_age_s, False),
        busy=None,
        last=None,
        power_presets=(1, 20),
        log_ok=True,
        launchers=(
            LauncherView("qgc", "QGroundControl", True, ""),
            LauncherView("viewer", "Video viewer", False, "not installed"),
        ),
    )


def controls_page(window: MainWindow) -> ControlsPage:
    (page,) = (
        window.stack.widget(n)
        for n in range(window.stack.count())
        if isinstance(window.stack.widget(n), ControlsPage)
    )
    assert isinstance(page, ControlsPage)
    return page


def offers_controls(page: ControlsPage) -> bool:
    return bool(page.findChildren(HoldButton)) and not page._unavailable.isVisibleTo(page)


def armed_badge(window: MainWindow) -> tuple[str, str]:
    badge = window.strip.armed_badge
    assert badge is not None
    return badge.state_text(), badge.detail_text()


def telemetry_page(window: MainWindow) -> TelemetryPage:
    page = window.stack.widget(2)
    assert isinstance(page, TelemetryPage)
    return page


def tab(window: MainWindow, title: str) -> QPushButton:
    return next(b for b in window.page_buttons.buttons() if b.text() == title.upper())  # type: ignore[return-value]


def click(button: QWidget) -> None:
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


def open_page(window: MainWindow, title: str) -> None:
    """A snapshot updates the page in view only (plan gui-cpu O2)."""
    window.show()
    click(tab(window, title))


def spy_streams(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> Callable[[], list[tuple[str, str]]]:
    """The stream states in the snapshot that the window last showed, after aging.

    The stream row left the shell (plan ui-signal S6); the Link page shows the streams again.
    """
    seen: list[EngineSnapshot] = []
    show = window.strip.apply

    def apply(snap: EngineSnapshot) -> None:
        seen.append(snap)
        show(snap)

    monkeypatch.setattr(window.strip, "apply", apply)
    return lambda: [(view.stream_id, view.state) for view in seen[-1].link.streams]


def assert_fits(window: QWidget) -> None:
    QApplication.processEvents()
    for child in window.findChildren(QWidget):
        if not child.isVisible() or child.window() is not window:
            continue
        name = f"{type(child).__name__} {child.accessibleName()}"
        parent = child.parentWidget()
        assert parent is not None
        # A plot canvas has inner widgets that are larger than their view on purpose.
        if type(child).__module__.startswith("gcspanel_app") or isinstance(
            child, QLabel | QPushButton
        ):
            corner = child.mapTo(window, QPoint(0, 0))
            assert corner.x() >= 0 and corner.y() >= 0, name
            assert corner.x() + child.width() <= window.width(), name
            assert corner.y() + child.height() <= window.height(), name
        if isinstance(child, QLabel):
            needed = child.heightForWidth(child.width()) if child.wordWrap() else None
            if needed is None:
                assert child.sizeHint().width() <= child.width(), child.text()
                needed = child.sizeHint().height()
            assert needed <= child.height(), child.text()
        if isinstance(child, QPushButton):
            assert child.width() >= 48 and child.height() >= 48, child.text()


def test_builds_with_six_pages_and_settings(window: MainWindow) -> None:
    window.show()
    # The titles stay in normal case; the navigation bar shows them in capitals.
    assert [button.text() for button in window.page_buttons.buttons()] == [
        "LINK",
        "PREFLIGHT",
        "TELEMETRY",
        "THERMAL",
        "CONTROLS",
        "BENCH",
        "SETTINGS",
    ]
    assert window.stack.count() == 7
    assert isinstance(window.stack.currentWidget(), LinkPage)
    click(tab(window, "Preflight"))
    assert isinstance(window.stack.currentWidget(), PreflightPage)
    click(tab(window, "Telemetry"))
    assert isinstance(window.stack.currentWidget(), TelemetryPage)
    click(tab(window, "Thermal"))
    assert isinstance(window.stack.currentWidget(), ThermalPage)
    click(tab(window, "Controls"))
    assert isinstance(window.stack.currentWidget(), ControlsPage)
    click(tab(window, "Bench"))
    assert isinstance(window.stack.currentWidget(), BenchPage)
    click(tab(window, "Settings"))
    assert window.stack.currentWidget() is window.settings_view


def test_the_window_has_a_controls_page_connected_to_the_session(
    window: MainWindow, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    posted: list[Command] = []
    monkeypatch.setattr(session, "_post", posted.append)
    window.show()
    page = controls_page(window)
    assert "CONTROLS" in [button.text() for button in window.page_buttons.buttons()]
    click(tab(window, "Controls"))
    page.actionRequested.emit("set-power", 0, False)
    page.actionRequested.emit("link-start", -1, True)
    page.launchRequested.emit("qgc")
    click(tab(window, "Settings"))
    assert [c for c in posted if not isinstance(c, SetControlsActive)] == [
        RunControl(Action.SET_POWER, 0, False),
        RunControl(Action.LINK_START, None, True),
        LaunchApp("qgc"),
    ]
    active = [c.active for c in posted if isinstance(c, SetControlsActive)]
    assert active[0] is True and active[-1] is False


def test_a_snapshot_with_controls_reaches_the_page(window: MainWindow, snap: MakeSnapshot) -> None:
    open_page(window, "Controls")
    page = controls_page(window)
    assert page._unavailable.text() == NOT_AVAILABLE
    assert not offers_controls(page)
    value = telemetry(ArmedState.DISARMED)
    ctrl = controls(value.armed)
    window.apply(replace(snap(), telemetry=value, controls=ctrl))
    assert page._controls == ctrl
    assert page._armed == value.armed
    assert offers_controls(page)
    window.apply(replace(snap(), telemetry=None, controls=controls(None)))
    assert page._armed is None


def test_the_ground_view_ages_while_the_engine_is_silent(
    window: MainWindow, snap: MakeSnapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    window._feed_timer.stop()
    silent = SilentFor(0.0)
    monkeypatch.setattr(window, "_since_snapshot", silent)
    open_page(window, "Controls")
    page = controls_page(window)
    value = telemetry(ArmedState.DISARMED)
    window.apply(replace(snap(), telemetry=value, controls=controls(value.armed, 1.2)))
    silent.seconds = 1.0
    window.check_feed()
    assert page._controls is not None and page._controls.ground is not None
    assert page._controls.ground.age_s == pytest.approx(2.2)
    assert not page._controls.ground.stale
    silent.seconds = 2.0  # the ground view passes its limit of 3 s
    window.check_feed()
    assert page._controls is not None and page._controls.ground is not None
    assert page._controls.ground.stale
    silent.seconds = 3.1  # the engine is silent for longer than the stream limit
    window.check_feed()
    assert page._controls is None
    assert page._unavailable.isVisibleTo(page) and page._unavailable.text() == NOT_AVAILABLE
    assert not offers_controls(page)


def test_engine_failure_leaves_no_control(
    window: MainWindow, session: Session, snap: MakeSnapshot
) -> None:
    open_page(window, "Controls")
    value = telemetry(ArmedState.DISARMED)
    window.apply(replace(snap(), telemetry=value, controls=controls(value.armed)))
    page = controls_page(window)
    assert offers_controls(page)
    session.failed.emit("RuntimeError")
    assert page._controls is None
    assert not offers_controls(page)


def test_settings_show_ground_controls_as_locked(window: MainWindow) -> None:
    assert "Ground controls: tested against simulator (locked)" in window.settings_view.lines


def bench(files_age_s: float = 1.5, connection_age_s: float = 1.0) -> BenchSnapshot:
    files = AirFiles(
        wfb={"channel": "165", "driver_txpower_override": "1"},
        telemetry={"router": "mavfwd", "channels": "8"},
        hidden=3,
        channel=165,
        power_index=1,
        has_backup=True,
        backup_channel=165,
        backup_power_index=1,
        uptime_s=120.0,
        read_mono=1000.0,
        read_utc=1_800_000_000.0,
    )
    return BenchSnapshot(
        locked=False,
        lock_text="",
        demo=True,
        configured=True,
        gate=decide(Action.SET_POWER, telemetry(ArmedState.DISARMED).armed),
        props_off=True,
        connection=Connection.CONNECTED,
        connection_age_s=connection_age_s,
        files=files,
        files_age_s=files_age_s,
        files_stale=False,
        busy=None,
        last=None,
        channel_allowlist=(165,),
        power_allowlist=(1, 20),
        log_ok=True,
    )


def bench_page(window: MainWindow) -> BenchPage:
    (page,) = (
        window.stack.widget(n)
        for n in range(window.stack.count())
        if isinstance(window.stack.widget(n), BenchPage)
    )
    assert isinstance(page, BenchPage)
    return page


def test_the_bench_page_follows_controls_and_is_connected_to_the_session(
    window: MainWindow, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    posted: list[Command] = []
    monkeypatch.setattr(session, "_post", posted.append)
    window.show()
    titles = [button.text() for button in window.page_buttons.buttons()]
    assert titles.index("BENCH") == titles.index("CONTROLS") + 1
    page = bench_page(window)
    click(tab(window, "Bench"))
    page.readRequested.emit()
    page.changeRequested.emit("set-channel", 165)
    page.changeRequested.emit("unknown", 1)
    page.restoreRequested.emit()
    page.propsToggled.emit(True)
    click(tab(window, "Settings"))
    assert [c for c in posted if not isinstance(c, SetBenchActive)] == [
        RunBench(BenchOp.READ),
        RunBench(BenchOp.SET_CHANNEL, 165),
        RunBench(BenchOp.RESTORE),
        SetManual("props_off", True),
    ]
    active = [c.active for c in posted if isinstance(c, SetBenchActive)]
    assert active[0] is True and active[-1] is False


def test_a_snapshot_with_bench_data_reaches_the_page(
    window: MainWindow, snap: MakeSnapshot
) -> None:
    open_page(window, "Bench")
    page = bench_page(window)
    assert page._unavailable.text() == bench_module.NOT_AVAILABLE
    value = telemetry(ArmedState.DISARMED)
    data = bench()
    window.apply(replace(snap(), telemetry=value, bench=data))
    assert page._bench == data
    assert page._armed == value.armed
    assert not page._unavailable.isVisibleTo(page)
    window.apply(replace(snap(), telemetry=None, bench=None))
    assert page._bench is None and page._armed is None
    assert page._unavailable.isVisibleTo(page)


def test_the_air_files_age_while_the_engine_is_silent(
    window: MainWindow, snap: MakeSnapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    window._feed_timer.stop()
    silent = SilentFor(0.0)
    monkeypatch.setattr(window, "_since_snapshot", silent)
    open_page(window, "Bench")
    page = bench_page(window)
    value = telemetry(ArmedState.DISARMED)
    window.apply(replace(snap(), telemetry=value, bench=bench(1.5, 1.0)))
    silent.seconds = 1.0
    window.check_feed()
    assert page._bench is not None
    assert page._bench.files_age_s == pytest.approx(2.5)
    assert page._bench.connection_age_s == pytest.approx(2.0)
    assert not page._bench.files_stale
    silent.seconds = 2.0  # the files pass their limit of 3 s
    window.check_feed()
    assert page._bench is not None and page._bench.files_stale
    silent.seconds = 3.1  # the engine is silent for longer than the stream limit
    window.check_feed()
    assert page._bench is None
    assert page._unavailable.isVisibleTo(page)
    assert page._unavailable.text() == bench_module.NOT_AVAILABLE


def test_engine_failure_leaves_no_bench_data(
    window: MainWindow, session: Session, snap: MakeSnapshot
) -> None:
    open_page(window, "Bench")
    window.apply(replace(snap(), telemetry=telemetry(ArmedState.DISARMED), bench=bench()))
    page = bench_page(window)
    assert page._bench is not None
    session.failed.emit("RuntimeError")
    assert page._bench is None
    assert page._unavailable.isVisibleTo(page)


def test_settings_show_the_air_unit_as_locked(window: MainWindow) -> None:
    assert "Air unit: tested against simulator (locked)" in window.settings_view.lines


def test_main_demo(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, themed: None
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the demo starts no process")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    titles: list[str] = []

    def look() -> None:
        titles.extend(
            widget.windowTitle()
            for widget in QApplication.topLevelWidgets()
            if isinstance(widget, MainWindow) and widget.isVisible()
        )

    QTimer.singleShot(50, look)
    assert main(["--demo", "--windowed", "--exit-after", "0.2"]) == 0
    assert "GCS Panel (DEMO)" in titles


def test_no_telemetry_page_or_badge_when_mavlink_is_disabled(
    themed: None, qtbot: QtBot, cfg: LoadedConfig, session: Session, snap: MakeSnapshot
) -> None:
    config = replace(cfg.config, mavlink=replace(cfg.config.mavlink, enabled=False))
    window = build_window(replace(cfg, config=config), session)
    qtbot.addWidget(window)
    titles = [button.text() for button in window.page_buttons.buttons()]
    assert titles == ["LINK", "PREFLIGHT", "THERMAL", "CONTROLS", "BENCH", "SETTINGS"]
    assert window.stack.count() == 6
    window.apply(replace(snap(), telemetry=telemetry()))
    assert window.strip.armed_badge is None


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        (telemetry(ArmedState.ARMED), ("ARMED", "")),
        (telemetry(ArmedState.DISARMED), ("DISARMED", "")),
        # Older than 3 s, but not yet at the heartbeat timeout of 5 s.
        (telemetry(ArmedState.DISARMED, 4.0), ("DISARMED", "STALE 4 s")),
        (telemetry(ArmedState.UNKNOWN, None), ("UNKNOWN", "no heartbeat")),
        (None, ("UNKNOWN", "no telemetry")),
        (object(), ("UNKNOWN", "no telemetry")),
    ],
)
def test_armed_badge(
    window: MainWindow, snap: MakeSnapshot, value: Any, shown: tuple[str, str]
) -> None:
    assert armed_badge(window) == ("UNKNOWN", "no telemetry")
    open_page(window, "Telemetry")
    window.apply(replace(snap(), telemetry=value))
    assert armed_badge(window) == shown
    unavailable = not isinstance(value, TelemetrySnapshot)
    assert telemetry_page(window)._body.isHidden() is unavailable


def test_preflight_runs_only_while_its_page_is_visible(
    window: MainWindow, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    posted: list[object] = []
    monkeypatch.setattr(session, "_post", posted.append)
    window.show()
    assert not posted
    click(tab(window, "Preflight"))
    click(tab(window, "Link"))
    assert [getattr(item, "active", None) for item in posted] == [True, False]


@pytest.mark.parametrize("state", list(RxState))
def test_strip_shows_the_primary_state(
    window: MainWindow, snap: MakeSnapshot, state: RxState
) -> None:
    window.apply(snap(state.value))
    assert window.strip.badge.state_text() == state.value


def test_strip_values(window: MainWindow, snap: MakeSnapshot) -> None:
    strip = window.strip
    window.apply(snap())
    assert strip.channel_label.text() == "CH 165"
    assert strip.freq_label.text() == "5825 MHz"
    assert strip.bandwidth_label.text() == "BW 20 MHz"
    assert strip.bitrate_label.text() == "VIDEO 8.25 Mbit/s"
    assert strip.snr_label.text() == "SNR 20 dB"
    assert strip.clock_label.text() == "08:00:00 UTC"
    assert strip.badge.detail_text() == ""

    window.apply(snap(primary=None, channel=None, freq_mhz=None, bw_mhz=None))
    assert strip.badge.state_text() == "UNKNOWN"
    for label in (strip.channel_label, strip.freq_label, strip.bitrate_label, strip.snr_label):
        assert theme.NO_VALUE in label.text() and "0" not in label.text()


def test_stale_strip_values_are_dimmed_with_their_age(
    window: MainWindow, snap: MakeSnapshot
) -> None:
    window.apply(snap())
    assert theme.TEXT in window.strip.channel_label.styleSheet()
    window.apply(snap("STALE", 12.0, channel_mismatch=True, freq_mhz=5805))
    assert window.strip.badge.detail_text() == "12 s old"
    for label in (window.strip.channel_label, window.strip.freq_label, window.strip.snr_label):
        assert theme.TEXT_DIM in label.styleSheet()
    assert window.strip.channel_label.text() == "CH 165"
    assert window.strip.mismatch_badge.isHidden()


def test_disconnected_shows_no_last_values(window: MainWindow, snap: MakeSnapshot) -> None:
    strip = window.strip
    window.apply(snap())
    window.apply(snap("DISCONNECTED", 12.0, channel_mismatch=True, freq_mhz=5805))
    window.check_feed()  # aging the snapshot brings nothing back
    assert (strip.badge.state_text(), strip.badge.detail_text()) == ("DISCONNECTED", "")
    for label in (
        strip.channel_label,
        strip.freq_label,
        strip.bandwidth_label,
        strip.bitrate_label,
        strip.snr_label,
    ):
        assert theme.NO_VALUE in label.text()
        assert not any(char.isdigit() for char in label.text())
    assert strip.mismatch_badge.isHidden()


def test_close_button_must_be_held(qtbot: QtBot, window: MainWindow, cfg: LoadedConfig) -> None:
    button = window.close_button
    assert "hold" in button.text().lower()
    assert min(button.width(), button.height()) >= cfg.config.ui.touch_target_px
    button._progress.setDuration(100)
    window.show()
    click(button)
    QTest.qWait(150)
    assert window.isVisible()

    QTest.mousePress(button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: button.progress() > 0, timeout=1000)
    QTest.mouseMove(button, QPoint(-50, -50))  # sliding off cancels
    QTest.qWait(150)
    assert window.isVisible() and button.progress() == 0
    QTest.mouseRelease(button, Qt.MouseButton.LeftButton, pos=QPoint(-50, -50))

    QTest.mousePress(button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=1000)


def test_channel_mismatch_shows_both_values(window: MainWindow, snap: MakeSnapshot) -> None:
    window.apply(snap())
    assert window.strip.mismatch_badge.isHidden()
    window.apply(snap(channel_mismatch=True, freq_mhz=5805))
    badge = window.strip.mismatch_badge
    assert not badge.isHidden()
    assert badge.state_text() == "WARN"
    assert badge.detail_text() == "CH 165, RX 5805 MHz"
    assert window.strip.channel_label.isHidden() and window.strip.freq_label.isHidden()


def test_footer(window: MainWindow, snap: MakeSnapshot) -> None:
    footer = window.footer
    assert footer.updated_label.text() == "no data"
    window.apply(snap(last_record_age_s=None))
    assert footer.updated_label.text() == "no data"
    assert footer.rec_label.text() == "NOT RECORDING"
    window.apply(snap(age_s=2.9, recording=True, rec_elapsed_s=3725.0, rec_file="session-x.jsonl"))
    assert footer.updated_label.text() == "updated 2 s ago"
    assert footer.rec_label.text() == "REC 1:02:05"
    assert footer.file_label.text() == "session-x.jsonl"
    assert footer.host_label.text() == "test-host"


def check(check_id: str) -> CheckView:
    result = CheckResult(check_id, check_id, Status.PASS, "some value", "", 0.0, 0.0)
    return CheckView(result, 1.0, False)


def test_engine_failure_makes_the_whole_display_stale(
    window: MainWindow, session: Session, snap: MakeSnapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    stream_texts = spy_streams(window, monkeypatch)
    live = snap(recording=True, rec_elapsed_s=5.0, streams=(stream("video rx"), stream("x")))
    window.apply(replace(live, preflight=tuple(check(name) for name in CHECK_IDS)))
    session.failed.emit("RuntimeError")

    assert window.strip.badge.state_text() == "STALE"
    assert theme.TEXT_DIM in window.strip.snr_label.styleSheet()
    assert [state for _, state in stream_texts()] == ["STALE", "STALE"]
    assert window.footer.rec_label.text() == "NOT RECORDING"
    assert "RuntimeError" in window.footer.file_label.text()
    link, preflight = window.stack.widget(0), window.stack.widget(1)
    assert isinstance(link, LinkPage) and isinstance(preflight, PreflightPage)
    assert link.session_label.text().endswith("s old")
    open_page(window, "Preflight")  # opened after the failure, it shows no live value
    assert {row.badge.state_text() for row in preflight.rows.values()} == {"STALE"}


def test_engine_failure_before_the_first_snapshot(window: MainWindow, session: Session) -> None:
    session.failed.emit("RuntimeError")
    assert "RuntimeError" in window.footer.file_label.text()
    assert window.strip.badge.state_text() == "UNKNOWN"


class SilentFor:
    """Stands in for the timer that measures the time since the last snapshot."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds

    def start(self) -> None:
        self.seconds = 0.0

    def elapsed(self) -> int:
        return round(self.seconds * 1000)


def test_values_age_while_the_engine_is_silent(
    window: MainWindow, snap: MakeSnapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The limit applies to the age of a value, not to the time since the last snapshot."""
    window._feed_timer.stop()
    silent = SilentFor(0.0)
    monkeypatch.setattr(window, "_since_snapshot", silent)
    stream_texts = spy_streams(window, monkeypatch)
    open_page(window, "Preflight")
    preflight = window.stack.widget(1)
    assert isinstance(preflight, PreflightPage)
    streams = (stream("video rx", age_s=2.9), stream("tunnel rx", age_s=1.0))
    checks = (replace(check("kernel"), age_s=2.9), replace(check("disk"), age_s=1.0))
    live = replace(snap(age_s=2.9, streams=streams), preflight=checks)

    def states() -> list[str]:
        window.check_feed()
        return [
            window.strip.badge.state_text(),
            *(state for _, state in stream_texts()),
            preflight.rows["kernel"].badge.state_text(),
            preflight.rows["disk"].badge.state_text(),
        ]

    window.apply(live)
    silent.seconds = 0.05
    assert states() == ["OK", "OK", "OK", "PASS", "PASS"]
    silent.seconds = 0.2
    assert states() == ["STALE", "STALE", "OK", "STALE", "PASS"]
    assert window.footer.updated_label.text() == "updated 3 s ago"
    silent.seconds = 2.1
    assert states() == ["STALE"] * 5
    window.apply(live)
    assert states() == ["OK", "OK", "OK", "PASS", "PASS"]


def test_telemetry_ages_while_the_engine_is_silent(
    window: MainWindow, snap: MakeSnapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    window._feed_timer.stop()
    silent = SilentFor(0.0)
    monkeypatch.setattr(window, "_since_snapshot", silent)
    open_page(window, "Telemetry")
    page = telemetry_page(window)

    def after(seconds: float) -> tuple[str, str]:
        silent.seconds = seconds
        window.check_feed()
        return armed_badge(window)

    window.apply(replace(snap(), telemetry=telemetry(ArmedState.DISARMED, 2.5)))
    assert after(0.2) == ("DISARMED", "")
    assert after(1.0) == ("DISARMED", "STALE 4 s")
    assert after(2.6) == ("UNKNOWN", "no heartbeat")
    assert page._armed_text.full_text == "last heartbeat: DISARMED, 5.1 s ago"
    assert page._rows[0].when.text() == "2.8 s ago"
    assert page._radio_title.text().endswith("STALE, 3.1 s ago")
    assert after(3.1) == ("UNKNOWN", "no telemetry")
    assert page._body.isHidden()
    window.apply(replace(snap(), telemetry=telemetry(ArmedState.ARMED)))
    assert after(0.1) == ("ARMED", "")


def test_engine_failure_leaves_no_armed_state(
    window: MainWindow, session: Session, snap: MakeSnapshot
) -> None:
    open_page(window, "Telemetry")
    window.apply(replace(snap(), telemetry=telemetry(ArmedState.DISARMED)))
    session.failed.emit("RuntimeError")
    assert armed_badge(window) == ("UNKNOWN", "no telemetry")
    assert telemetry_page(window)._body.isHidden()


def test_the_window_notices_a_silent_engine_by_itself(
    qtbot: QtBot, window: MainWindow, snap: MakeSnapshot
) -> None:
    assert window._feed_timer.isActive() and window._feed_timer.interval() <= 200
    window.apply(snap(age_s=2.9))
    assert window.strip.badge.state_text() == "OK"
    qtbot.waitUntil(lambda: window.strip.badge.state_text() == "STALE", timeout=1000)


@pytest.mark.parametrize("title", TITLES)
@pytest.mark.parametrize("case", ["mismatch", "stale", "disconnected", "failed"])
def test_sizes_and_no_clipping_at_the_minimum_size(
    window: MainWindow,
    session: Session,
    cfg: LoadedConfig,
    snap: MakeSnapshot,
    title: str,
    case: str,
) -> None:
    ui = cfg.config.ui
    # The feed check runs on wall time. When it fires inside assert_fits, it shows an aged
    # snapshot whose layout is still pending when the widths are read. Aging has its own tests.
    window._feed_timer.stop()
    window.resize(ui.min_width, ui.min_height)
    window.show()
    click(tab(window, title))
    many = 5 if case == "mismatch" else 64
    state = {"mismatch": "NO SESSION", "disconnected": "DISCONNECTED"}.get(case, "STALE")
    live = snap(
        state,
        0.5 if case == "mismatch" else 99_999.0,
        channel_mismatch=True,
        recording=True,
        rec_elapsed_s=360_000.0,
        rec_file="session-20270115T080000Z-10.jsonl",
        streams=tuple(stream(f"{n:05} " + "M" * 20, "DISCONNECTED") for n in range(many)),
    )
    live = replace(live, host="h" * 64, preflight=tuple(check(name) for name in CHECK_IDS))
    for value in (telemetry(ArmedState.DISARMED, 4.9), telemetry(ArmedState.UNKNOWN, None), None):
        armed = None if value is None else value.armed
        window.apply(replace(live, telemetry=value, controls=controls(armed), bench=bench()))
        if case == "failed":
            session.failed.emit("A" * 60)
        assert_fits(window)
        assert_status_line_keeps_the_essentials(window, mismatch=case == "mismatch")
    assert (window.width(), window.height()) == (ui.min_width, ui.min_height)
    assert window.stack.height() >= PAGE_PX
    assert window.strip.height() == STATUS_PX and window.footer.height() == FOOTER_PX
    assert window.stack.y() == NAV_PX + STATUS_PX


def assert_status_line_keeps_the_essentials(window: MainWindow, *, mismatch: bool) -> None:
    """Bandwidth and bitrate may give way. States, the warning, SNR, and the clock never do."""
    strip = window.strip
    essentials: list[QWidget] = [strip.badge, strip.snr_label, strip.clock_label]
    if strip.armed_badge is not None:
        essentials.append(strip.armed_badge)
    if mismatch:
        essentials.append(strip.mismatch_badge)
    for widget in essentials:
        assert widget.isVisible(), type(widget).__name__


def marked(
    make: MakeSnapshot, number: int = 1, age_s: float = 0.0, note: str | None = None
) -> EngineSnapshot:
    live = make()
    t_mono = live.link.t_mono
    marker = Marker(number, t_mono - age_s, live.link.t_utc - age_s, note)
    return replace(live, link=replace(live.link, markers=(marker,)))


def test_the_frame_heights_at_the_minimum_size(window: MainWindow, cfg: LoadedConfig) -> None:
    ui = cfg.config.ui
    window.resize(ui.min_width, ui.min_height)
    window.show()
    QApplication.processEvents()
    nav = window.mark_button.parentWidget()
    assert nav is not None and nav.height() == NAV_PX
    assert window.strip.height() == STATUS_PX
    assert window.stack.height() == PAGE_PX
    assert window.footer.height() == FOOTER_PX


def test_mark_flicker_posts_one_mark_from_every_page(
    window: MainWindow, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    posted: list[object] = []
    monkeypatch.setattr(session, "_post", posted.append)
    window.show()
    for count, title in enumerate(TITLES, start=1):
        click(tab(window, title))
        click(window.mark_button)
        assert sum(isinstance(item, Mark) for item in posted) == count, title


def test_mark_flicker_says_marked_for_a_moment_in_the_same_width(
    qtbot: QtBot, window: MainWindow, snap: MakeSnapshot
) -> None:
    button = window.mark_button
    assert button.text() == "MARK FLICKER" and button.tone() == "mark"
    assert window._marked_timer.interval() == 1500
    window._marked_timer.setInterval(100)
    window.show()
    QApplication.processEvents()
    width = button.width()
    click(button)
    QApplication.processEvents()
    assert (button.text(), button.width()) == ("MARKED", width)
    # The number appears only once a snapshot holds the marker (rule 4).
    assert window.marker_sheet.isHidden()
    qtbot.waitUntil(lambda: button.text() == "MARK FLICKER", timeout=1000)
    assert button.width() == width


def test_a_seventh_page_still_fits(
    themed: None, qtbot: QtBot, cfg: LoadedConfig, session: Session
) -> None:
    titles = ["Link", "Preflight", "Telemetry", "Controls", "Bench", "Thermal"]
    window = MainWindow(cfg, session, [PageSpec(title, QWidget()) for title in titles])
    qtbot.addWidget(window)
    ui = cfg.config.ui
    window.resize(ui.min_width, ui.min_height)
    window.show()
    assert [button.text() for button in window.page_buttons.buttons()][-2:] == [
        "THERMAL",
        "SETTINGS",
    ]
    assert_fits(window)
    last = window.page_buttons.buttons()[-1].geometry()
    assert last.right() < window.mark_button.geometry().left()
    assert (window.width(), window.height()) == (ui.min_width, ui.min_height)


@pytest.mark.parametrize("title", TITLES)
def test_the_marker_sheet_covers_the_page_bottom_and_moves_nothing(
    window: MainWindow, cfg: LoadedConfig, snap: MakeSnapshot, title: str
) -> None:
    ui = cfg.config.ui
    window.resize(ui.min_width, ui.min_height)
    window.show()
    click(tab(window, title))
    chosen: list[tuple[int, str]] = []
    window.noteChosen.connect(lambda number, note: chosen.append((number, note)))
    window.apply(marked(snap, 2))
    QApplication.processEvents()
    sheet = window.marker_sheet
    assert sheet.isVisible() and sheet.number_label.text() == "M02"
    stack = window.stack.geometry()
    assert sheet.geometry() == stack.adjusted(8, stack.height() - 8 - SHEET_PX, -8, -8)
    assert sheet.geometry().bottom() < window.footer.geometry().top()
    assert_fits(window)
    # The Link page still has its own note row until its rebuild, so the same snapshot is kept
    # and only the sheet goes away.
    page = window.stack.currentWidget()
    assert page is not None
    shown = {id(child): child.geometry() for child in page.findChildren(QWidget)}
    (skip,) = [b for b in sheet.findChildren(QPushButton) if b.accessibleName() == "skip the note"]
    click(skip)
    window.apply(marked(snap, 2))
    QApplication.processEvents()
    assert sheet.isHidden() and chosen == []
    assert {id(child): child.geometry() for child in page.findChildren(QWidget)} == shown
    assert_fits(window)


def test_a_note_from_the_sheet_posts_one_set_note(
    window: MainWindow, session: Session, snap: MakeSnapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    posted: list[object] = []
    monkeypatch.setattr(session, "_post", posted.append)
    chosen: list[tuple[int, str]] = []
    window.noteChosen.connect(lambda number, note: chosen.append((number, note)))
    window.show()
    window.apply(marked(snap, 3))
    sheet = window.marker_sheet
    click(sheet.note_buttons[1])
    window.apply(marked(snap, 3))
    note = sheet.note_buttons[1].text()
    assert chosen == [(3, note)]
    assert [item for item in posted if isinstance(item, SetNote)] == [SetNote(3, note)]
    assert sheet.isHidden()


def test_the_marker_sheet_goes_away_while_the_engine_is_silent(
    window: MainWindow, snap: MakeSnapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    window.show()
    window.apply(marked(snap, 1, age_s=9.5))
    assert window.marker_sheet.isVisible()
    monkeypatch.setattr(window, "_since_snapshot", SilentFor(1.0))
    window.check_feed()
    assert window.marker_sheet.isHidden()


# Thermal page


def thermal_sample(**changes: Any) -> ThermalSample:
    base: dict[str, Any] = dict.fromkeys(f.name for f in dataclass_fields(ThermalSample))
    base.update(
        t_utc=1_800_000_000.0,
        t0_source="fc_boot",
        since_up_s=125.0,
        air_temp_c=52.0,
        air_temp_src="page",
        air_temp_page_c=52.0,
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
    base.update(changes)
    return ThermalSample(**base)


def thermal(
    air_temp_c: float = 52.0, age_s: float | None = 0.5, *, seq: int = 1, active: bool = False
) -> ThermalSnapshot:
    x = (-3.0, -2.0, -1.0)
    series = {name: (x, (40.0, None, 41.0)) for name in SERIES}
    return ThermalSnapshot(
        sample=thermal_sample(air_temp_c=air_temp_c),
        sample_age_s=age_s,
        plot=ThermalPlot(window_s=600.0, data_seq=seq, series=series, dropouts=((-2.5, -1.5),)),
        run=RunView(
            active=active,
            label="",
            file=None,
            elapsed_s=12.0 if active else None,
            rows=12 if active else 0,
            stats=None,
            error="",
        ),
        page_ok=True,
        page_detail="answering",
    )


def thermal_page(window: MainWindow) -> ThermalPage:
    (page,) = (
        window.stack.widget(n)
        for n in range(window.stack.count())
        if isinstance(window.stack.widget(n), ThermalPage)
    )
    assert isinstance(page, ThermalPage)
    return page


def shows_thermal(page: ThermalPage) -> str | None:
    """The air temperature the page shows, or None while it shows no data."""
    if page._unavailable.isVisibleTo(page):
        return None
    return page.cells["air_temp"].value_text()


def test_the_thermal_page_follows_telemetry_and_is_connected_to_the_session(
    window: MainWindow, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    posted: list[Command] = []
    monkeypatch.setattr(session, "_post", posted.append)
    window.show()
    titles = [button.text() for button in window.page_buttons.buttons()]
    assert titles.index("THERMAL") == titles.index("TELEMETRY") + 1
    assert isinstance(window.stack.widget(2), TelemetryPage)
    page = thermal_page(window)
    page.startRequested.emit()
    page.stopRequested.emit()
    assert posted == [StartRun(), StopRun()]


def test_no_thermal_page_when_thermal_is_disabled(
    themed: None, qtbot: QtBot, cfg: LoadedConfig, session: Session, snap: MakeSnapshot
) -> None:
    config = replace(cfg.config, thermal=replace(cfg.config.thermal, enabled=False))
    window = build_window(replace(cfg, config=config), session)
    qtbot.addWidget(window)
    titles = [button.text() for button in window.page_buttons.buttons()]
    assert titles == ["LINK", "PREFLIGHT", "TELEMETRY", "CONTROLS", "BENCH", "SETTINGS"]
    assert not any(
        isinstance(window.stack.widget(n), ThermalPage) for n in range(window.stack.count())
    )
    window.apply(replace(snap(), thermal=thermal()))


def test_a_thermal_snapshot_updates_the_page_only_while_it_is_in_view(
    window: MainWindow, snap: MakeSnapshot
) -> None:
    window._feed_timer.stop()
    open_page(window, "Link")
    page = thermal_page(window)
    window.apply(replace(snap(), thermal=thermal(50.0)))
    assert shows_thermal(page) is None
    window.apply(replace(snap(), thermal=thermal(51.0)))
    open_page(window, "Thermal")
    assert shows_thermal(page) == "51.0 °C"
    window.apply(replace(snap(), thermal=thermal(53.0)))
    assert shows_thermal(page) == "53.0 °C"
    open_page(window, "Link")
    window.apply(replace(snap(), thermal=thermal(54.0)))
    assert shows_thermal(page) == "53.0 °C"


def test_the_thermal_sample_ages_while_the_engine_is_silent(
    window: MainWindow, snap: MakeSnapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    window._feed_timer.stop()
    silent = SilentFor(0.0)
    monkeypatch.setattr(window, "_since_snapshot", silent)
    open_page(window, "Thermal")
    page = thermal_page(window)
    seen: list[ThermalSnapshot | None] = []
    show = page.apply_thermal

    def apply(value: ThermalSnapshot | None) -> None:
        seen.append(value)
        show(value)

    monkeypatch.setattr(page, "apply_thermal", apply)
    window.apply(replace(snap(), thermal=thermal(age_s=0.5)))
    silent.seconds = 2.0
    window.check_feed()
    assert seen[-1] is not None and seen[-1].sample_age_s == pytest.approx(2.5)
    assert shows_thermal(page) == "52.0 °C"
    silent.seconds = 3.5
    window.check_feed()
    assert seen[-1] is None
    assert shows_thermal(page) is None
    window.apply(replace(snap(), thermal=thermal()))
    assert shows_thermal(page) == "52.0 °C"


def test_engine_failure_leaves_no_thermal_value(
    window: MainWindow, session: Session, snap: MakeSnapshot
) -> None:
    open_page(window, "Thermal")
    window.apply(replace(snap(), thermal=thermal()))
    page = thermal_page(window)
    assert shows_thermal(page) == "52.0 °C"
    session.failed.emit("RuntimeError")
    assert shows_thermal(page) is None


@pytest.mark.parametrize("active", [False, True])
def test_the_thermal_page_fits_at_the_minimum_size(
    window: MainWindow, cfg: LoadedConfig, snap: MakeSnapshot, active: bool
) -> None:
    ui = cfg.config.ui
    window._feed_timer.stop()
    window.resize(ui.min_width, ui.min_height)
    window.show()
    click(tab(window, "Thermal"))
    value = telemetry(ArmedState.DISARMED)
    window.apply(replace(snap(), telemetry=value, thermal=thermal(active=active)))
    assert shows_thermal(thermal_page(window)) == "52.0 °C"
    assert_fits(window)
    last = window.page_buttons.buttons()[-1].geometry()
    assert last.right() < window.mark_button.geometry().left()
    assert (window.width(), window.height()) == (ui.min_width, ui.min_height)
