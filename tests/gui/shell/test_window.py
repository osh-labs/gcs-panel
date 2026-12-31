from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget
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
from gcspanel_app.pages.link import LinkPage
from gcspanel_app.pages.preflight import PreflightPage
from gcspanel_app.pages.telemetry import TelemetryPage
from gcspanel_app.session import Session
from gcspanel_app.shell import MainWindow

TELEMETRY_PAGE_PX = 581  # height that the telemetry page needs at the minimum window size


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


def armed_badge(window: MainWindow) -> tuple[str, str]:
    badge = window.strip.armed_badge
    assert badge is not None
    return badge.state_text(), badge.detail_text()


def telemetry_page(window: MainWindow) -> TelemetryPage:
    page = window.stack.widget(2)
    assert isinstance(page, TelemetryPage)
    return page


def tab(window: MainWindow, title: str) -> QPushButton:
    return next(b for b in window.page_buttons.buttons() if b.text() == title)  # type: ignore[return-value]


def click(button: QWidget) -> None:
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


def stream_texts(window: MainWindow) -> list[tuple[str, str]]:
    return [
        (badge.detail_text(), badge.state_text())
        for badge in window.stream_row.badges
        if not badge.isHidden()
    ]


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


def test_builds_with_three_pages_and_settings(window: MainWindow) -> None:
    window.show()
    assert [button.text() for button in window.page_buttons.buttons()] == [
        "Link",
        "Preflight",
        "Telemetry",
        "Settings",
    ]
    assert isinstance(window.stack.currentWidget(), LinkPage)
    click(tab(window, "Preflight"))
    assert isinstance(window.stack.currentWidget(), PreflightPage)
    click(tab(window, "Telemetry"))
    assert isinstance(window.stack.currentWidget(), TelemetryPage)
    click(tab(window, "Settings"))
    assert window.stack.currentWidget() is window.settings_view


def test_no_telemetry_page_or_badge_when_mavlink_is_disabled(
    themed: None, qtbot: QtBot, cfg: LoadedConfig, session: Session, snap: MakeSnapshot
) -> None:
    config = replace(cfg.config, mavlink=replace(cfg.config.mavlink, enabled=False))
    window = build_window(replace(cfg, config=config), session)
    qtbot.addWidget(window)
    titles = [button.text() for button in window.page_buttons.buttons()]
    assert titles == ["Link", "Preflight", "Settings"]
    assert window.stack.count() == 3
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
    assert strip.channel_label.text() == "Channel 165"
    assert strip.freq_label.text() == "5825 MHz"
    assert strip.bandwidth_label.text() == "BW 20 MHz"
    assert strip.bitrate_label.text() == "8.25 Mbit/s"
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
    assert window.strip.channel_label.text() == "Channel 165"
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
    assert stream_texts(window) == [("video rx", "DISCONNECTED")]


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
    assert "165" in badge.detail_text() and "5805 MHz" in badge.detail_text()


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


def test_stream_row_follows_the_stream_list(window: MainWindow, snap: MakeSnapshot) -> None:
    window.apply(snap(streams=(stream("video rx"), stream("tunnel rx", "NO SIGNAL"))))
    assert stream_texts(window) == [("video rx", "OK"), ("tunnel rx", "NO SIGNAL")]
    window.apply(snap(streams=(stream("tunnel rx"),)))
    assert stream_texts(window) == [("tunnel rx", "OK")]
    assert window.stream_row.pager.isHidden()

    window.apply(snap(streams=tuple(stream(f"s{n}") for n in range(9))))
    assert [name for name, _ in stream_texts(window)] == [f"s{n}" for n in range(6)]
    click(window.stream_row.pager.next_button)
    assert [name for name, _ in stream_texts(window)] == ["s6", "s7", "s8"]
    window.apply(snap(streams=(stream("video rx"),)))
    assert stream_texts(window) == [("video rx", "OK")]


def check(check_id: str) -> CheckView:
    result = CheckResult(check_id, check_id, Status.PASS, "some value", "", 0.0, 0.0)
    return CheckView(result, 1.0, False)


def test_engine_failure_makes_the_whole_display_stale(
    window: MainWindow, session: Session, snap: MakeSnapshot
) -> None:
    live = snap(recording=True, rec_elapsed_s=5.0, streams=(stream("video rx"), stream("x")))
    window.apply(replace(live, preflight=tuple(check(name) for name in CHECK_IDS)))
    session.failed.emit("RuntimeError")

    assert window.strip.badge.state_text() == "STALE"
    assert theme.TEXT_DIM in window.strip.snr_label.styleSheet()
    assert [state for _, state in stream_texts(window)] == ["STALE", "STALE"]
    assert window.footer.rec_label.text() == "NOT RECORDING"
    assert "RuntimeError" in window.footer.file_label.text()
    link, preflight = window.stack.widget(0), window.stack.widget(1)
    assert isinstance(link, LinkPage) and isinstance(preflight, PreflightPage)
    assert link.session_label.text().endswith("s old")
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
    preflight = window.stack.widget(1)
    assert isinstance(preflight, PreflightPage)
    streams = (stream("video rx", age_s=2.9), stream("tunnel rx", age_s=1.0))
    checks = (replace(check("kernel"), age_s=2.9), replace(check("disk"), age_s=1.0))
    live = replace(snap(age_s=2.9, streams=streams), preflight=checks)

    def states() -> list[str]:
        window.check_feed()
        return [
            window.strip.badge.state_text(),
            *(state for _, state in stream_texts(window)),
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
    page = telemetry_page(window)

    def after(seconds: float) -> tuple[str, str]:
        silent.seconds = seconds
        window.check_feed()
        return armed_badge(window)

    window.apply(replace(snap(), telemetry=telemetry(ArmedState.DISARMED, 2.5)))
    assert after(0.2) == ("DISARMED", "")
    assert after(1.0) == ("DISARMED", "STALE 4 s")
    assert after(2.6) == ("UNKNOWN", "no heartbeat")
    assert page._armed.detail_text() == "last heartbeat: DISARMED, 5.1 s ago"
    assert page._rows[0].when.text() == "2.8 s ago"
    assert page._radio_title.text().endswith("STALE, 3.1 s ago")
    assert after(3.1) == ("UNKNOWN", "no telemetry")
    assert page._body.isHidden()
    window.apply(replace(snap(), telemetry=telemetry(ArmedState.ARMED)))
    assert after(0.1) == ("ARMED", "")


def test_engine_failure_leaves_no_armed_state(
    window: MainWindow, session: Session, snap: MakeSnapshot
) -> None:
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


@pytest.mark.parametrize("title", ["Link", "Preflight", "Telemetry", "Settings"])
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
        window.apply(replace(live, telemetry=value))
        if case == "failed":
            session.failed.emit("A" * 60)
        assert_fits(window)
    assert (window.width(), window.height()) == (ui.min_width, ui.min_height)
    assert window.stack.height() >= TELEMETRY_PAGE_PX
