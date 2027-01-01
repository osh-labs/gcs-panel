from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import replace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget
from pytestqt.qtbot import QtBot

from gcspanel.config import load_config
from gcspanel.mavlink.types import (
    ArmedState,
    ArmedView,
    InspectorRow,
    InspectorSnapshot,
    LastKnown,
    MavMessage,
    RadioStatusView,
    SourceRole,
    SourceStats,
    TelemetrySnapshot,
)
from gcspanel_app import theme
from gcspanel_app.pages.telemetry import (
    DETAIL_LINES,
    ROWS_PER_PAGE,
    TelemetryPage,
    _ElidedLabel,
)

T0 = 1_700_000_000.0  # 22:13:20 UTC
CONFIG = load_config(env={"HOME": "/nonexistent"}).config
VEHICLE = (CONFIG.mavlink.vehicle_sysid, CONFIG.mavlink.vehicle_compid)
RADIO = (CONFIG.mavlink.radio_sysid, CONFIG.mavlink.radio_compid)
OTHER = (42, 190)
NEVER = LastKnown(ArmedState.UNKNOWN, None)
DISARMED = ArmedView(ArmedState.DISARMED, 0.4, LastKnown(ArmedState.DISARMED, T0), 0.4)
RADIO_VIEW = RadioStatusView(-52, -60, -95, False, True, 3, 12, 0.5)


def row(
    source: tuple[int, int],
    name: str,
    fields: Mapping[str, object] | None = None,
    *,
    age_s: float = 0.2,
) -> InspectorRow:
    return InspectorRow(*source, name, 1, 5, 4.0, age_s, {"a": 1} if fields is None else fields)


def message(index: int, source: tuple[int, int] = VEHICLE) -> MavMessage:
    fields = {"index": index}
    return MavMessage(index, T0 + index, *source, index % 256, 30, f"LOG_{index}", fields)


def stats(source: tuple[int, int], role: SourceRole, received: int = 100) -> SourceStats:
    return SourceStats(*source, role, received, 2, 7)


SOURCES = (stats(VEHICLE, "vehicle"), stats(RADIO, "radio", 50), stats(OTHER, "other"))
ROWS = (
    row(VEHICLE, "HEARTBEAT"),
    row(VEHICLE, "ATTITUDE", {"roll": 0.25, "pitch": None}),
    row(RADIO, "RADIO_STATUS", {"rssi": 204, "remnoise": 2}),
    row(OTHER, "PING"),
)


def telemetry(
    *,
    armed: ArmedView = DISARMED,
    rows: tuple[InspectorRow, ...] = ROWS,
    log: tuple[MavMessage, ...] = (),
    sources: tuple[SourceStats, ...] = SOURCES,
    radio: RadioStatusView | None = RADIO_VIEW,
) -> TelemetrySnapshot:
    inspector = InspectorSnapshot(rows, sources, log, radio, 0, 0)
    return TelemetrySnapshot(armed, inspector, True, "127.0.0.1:14551", 160)


@pytest.fixture
def page(qtbot: QtBot, qapp: QApplication) -> Iterator[TelemetryPage]:
    theme.apply_theme(qapp)
    widget = TelemetryPage(CONFIG)
    qtbot.addWidget(widget)
    widget.resize(CONFIG.ui.min_width, CONFIG.ui.min_height)
    widget.show()
    yield widget
    qapp.setStyleSheet("")


def click(button: QPushButton) -> None:
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


def page_text(page: QWidget) -> str:
    return "\n".join(w.text() for w in page.findChildren(QLabel) if w.isVisible())


def names(page: TelemetryPage) -> list[str]:
    return [r.name.full_text for r in page._rows if r.isVisible()]


def test_none_shows_unavailable(page: TelemetryPage) -> None:
    assert page_text(page) == "telemetry not available"
    page.apply_telemetry(telemetry())
    assert "not available" not in page_text(page)
    page.apply_telemetry(None)
    assert page_text(page) == "telemetry not available"


@pytest.mark.parametrize(
    ("view", "detail"),
    [
        (DISARMED, "heartbeat 0.4 s ago"),
        (replace(DISARMED, state=ArmedState.ARMED), "heartbeat 0.4 s ago"),
        (replace(DISARMED, heartbeat_age_s=3.5), "heartbeat STALE, 3.5 s ago"),
        (ArmedView(ArmedState.UNKNOWN, None, NEVER, None), "last heartbeat: never seen"),
        (
            ArmedView(ArmedState.UNKNOWN, 860.0, LastKnown(ArmedState.DISARMED, T0), 860.0),
            "last heartbeat: DISARMED, 14 min ago",
        ),
        (
            ArmedView(ArmedState.UNKNOWN, None, LastKnown(ArmedState.ARMED, None, True), None),
            "last known state unreadable, treated as ARMED",
        ),
        (
            replace(DISARMED, last_known=LastKnown(ArmedState.DISARMED, T0, True)),
            "heartbeat 0.4 s ago (error: the state could not be saved)",
        ),
    ],
)
def test_armed_header(page: TelemetryPage, view: ArmedView, detail: str) -> None:
    page.apply_telemetry(telemetry(armed=view))
    assert page._armed.state_text() == view.state.value
    assert page._armed.detail_text() == detail


def test_listener_state(page: TelemetryPage) -> None:
    page.apply_telemetry(telemetry())
    assert page._listener.state_text() == "OK"
    assert "127.0.0.1:14551" in page._listener_text.full_text
    page.apply_telemetry(replace(telemetry(), listener_ok=False, listener_detail="port in use"))
    assert page._listener.state_text() == "FAIL"
    assert "port in use" in page._listener_text.full_text


def test_sources_and_gaps(page: TelemetryPage) -> None:
    page.apply_telemetry(telemetry())
    vehicle = page._source_labels[0].text()
    assert vehicle.startswith("Vehicle")
    assert "received 100\nMAVLink gaps: 2 events, 7 messages" in vehicle
    assert page._source_labels[1].text().startswith("Other 42/190")
    assert all("WFB-ng" not in label.text() for label in page._source_labels)
    assert page._radio_title.text().startswith("WFB-ng injected")
    assert "received 50, MAVLink gaps: 2 events, 7 messages" in page._radio_stats.text()
    assert "packet loss" not in page_text(page).lower()


def test_more_sources_than_lines(page: TelemetryPage) -> None:
    others = tuple(stats((s, 1), "other") for s in range(50, 54))
    page.apply_telemetry(telemetry(sources=(*others, *SOURCES)))
    assert page._source_labels[0].text().startswith("Vehicle")
    seen = []
    for _ in range(3):
        seen += [label.text() for label in page._source_labels]
        click(page._source_button)
    assert len({text for text in seen if text}) == 6
    assert page._source_labels[0].text().startswith("Vehicle")


def test_radio_panel(page: TelemetryPage) -> None:
    page.apply_telemetry(telemetry())
    assert page._radio_signal.text() == "RSSI -52 dBm, remote RSSI -60 dBm, noise -95 dBm"
    assert page._radio_flags.text() == "link lost: no, link jammed: YES, rxerrors 3, fixed 12"
    old = replace(RADIO_VIEW, rssi_dbm=None, link_lost=True, link_jammed=False, age_s=12.0)
    page.apply_telemetry(telemetry(radio=old))
    assert "RSSI \N{EM DASH}," in page._radio_signal.text()
    assert "link lost: YES, link jammed: no" in page._radio_flags.text()
    assert "STALE, 12 s ago" in page._radio_title.text()
    assert theme.TEXT_DIM in page._radio_signal.styleSheet()
    page.apply_telemetry(telemetry(radio=None))
    assert "dBm" not in page_text(page)


def test_filters_and_order(page: TelemetryPage) -> None:
    page.apply_telemetry(telemetry(rows=tuple(reversed(ROWS))))
    expected = sorted(ROWS, key=lambda r: (r.sysid, r.compid, r.name))
    assert names(page) == [r.name for r in expected]
    for value, wanted in (
        ("vehicle", ["ATTITUDE", "HEARTBEAT"]),
        ("radio", ["RADIO_STATUS"]),
        ("other", ["PING"]),
    ):
        click(page._filter_buttons[value])
        assert names(page) == wanted
    click(page._filter_buttons["all"])
    assert len(names(page)) == 4


def test_row_text_and_stale_row(page: TelemetryPage) -> None:
    page.apply_telemetry(telemetry(rows=(ROWS[1], row(VEHICLE, "SYS_STATUS", age_s=8.0))))
    fresh, stale = page._rows[:2]
    assert fresh.fields.full_text == "roll=0.25 pitch=\N{EM DASH}"
    assert (fresh.rate.text(), fresh.when.text()) == ("4.0 Hz", "0.2 s ago")
    assert stale.when.text() == "STALE, 8.0 s ago"
    assert theme.TEXT_DIM in stale.fields.styleSheet()


def test_pause_and_resume(page: TelemetryPage) -> None:
    page.apply_telemetry(telemetry())
    click(page._pause)
    armed = replace(DISARMED, state=ArmedState.ARMED)
    page.apply_telemetry(telemetry(armed=armed, rows=ROWS[:1], log=(message(1),)))
    assert page._armed.state_text() == "ARMED"
    assert len(names(page)) == 4
    assert "PAUSED" in page._note.text()
    assert theme.TEXT_DIM in page._rows[0].name.styleSheet()
    click(page._log_button)
    assert names(page) == []
    click(page._types_button)
    click(page._pause)
    assert names(page) == ["HEARTBEAT"]
    assert "PAUSED" not in page._note.text()


def test_paging(page: TelemetryPage) -> None:
    rows = tuple(row(VEHICLE, f"TYPE_{i:02}") for i in range(ROWS_PER_PAGE + 2))
    page.apply_telemetry(telemetry(rows=rows))
    assert page._pager.text() == "1 / 2"
    click(page._pager.next_button)
    assert names(page) == [r.name for r in rows[ROWS_PER_PAGE:]]
    page.apply_telemetry(telemetry(rows=rows))
    assert page._pager.text() == "2 / 2"
    page.apply_telemetry(telemetry(rows=rows[:1]))
    assert names(page) == ["TYPE_00"]


def test_detail_shows_all_fields_and_follows_updates(page: TelemetryPage) -> None:
    fields: dict[str, object] = {f"field_{i}": i for i in range(DETAIL_LINES + 3)}
    page.apply_telemetry(telemetry(rows=(row(VEHICLE, "BIG", fields), *ROWS)))
    click(page._rows[1])
    detail = page._detail
    assert detail.title.full_text == "BIG"
    seen = detail.text.text().split("\n")
    click(detail.pager.next_button)
    seen += detail.text.text().split("\n")
    assert seen == [f"field_{i}: {i}" for i in range(DETAIL_LINES + 3)]
    page.apply_telemetry(telemetry(rows=(row(VEHICLE, "BIG", {"field_0": 99}), *ROWS)))
    assert detail.text.text() == "field_0: 99"


def test_detail_wraps_long_values(page: TelemetryPage) -> None:
    data = "0123456789abcdef" * 8
    page.apply_telemetry(telemetry(rows=(row(VEHICLE, "DATA", {"data": data}),)))
    click(page._rows[0])
    lines = page._detail.text.text().split("\n")
    assert len(lines) > 2
    assert "".join(lines).replace(" ", "") == f"data:{data}"


def test_injected_radio_fields_are_labeled_as_raw(page: TelemetryPage) -> None:
    page.apply_telemetry(telemetry())
    click(page._filter_buttons["radio"])
    click(page._rows[0])
    assert page._detail.text.text() == "rssi (raw byte): 204\nremnoise (flag bits): 2"


def test_log_view_is_newest_first(page: TelemetryPage) -> None:
    log = (*(message(i) for i in range(6)), message(6, OTHER))
    page.apply_telemetry(telemetry(log=log))
    click(page._log_button)
    assert names(page) == ["LOG_6", "LOG_5", "LOG_4", "LOG_3", "LOG_2"]
    assert page._rows[0].when.text() == "22:13:26.000"
    click(page._rows[0])
    page.apply_telemetry(telemetry(log=(*log, message(7))))
    assert names(page)[0] == "LOG_7"
    assert page._detail.title.full_text == "LOG_6"
    click(page._filter_buttons["other"])
    assert names(page) == ["LOG_6"]


def test_sizes_and_no_clipping_at_minimum_size(page: TelemetryPage) -> None:
    big = 9_999_999
    sources = tuple(
        replace(source, received=big, gap_events=99_999, gap_messages=999_999)
        for source in (
            stats((255, 250), "vehicle"),
            stats((254, 250), "radio"),
            *(stats((s, 250), "other") for s in range(200, 204)),
        )
    )
    rows = tuple(
        row((255, 250), f"A_RATHER_LONG_MESSAGE_NAME_{i}", {"text": "x" * 50}, age_s=59_000)
        for i in range(30)
    )
    unknown = ArmedView(
        ArmedState.UNKNOWN, None, LastKnown(ArmedState.DISARMED, T0, True), 59_000.0
    )
    radio = RadioStatusView(-127, -127, -127, True, True, 65_535, 65_535, 5_000.0)
    snap = telemetry(armed=unknown, rows=rows, sources=sources, radio=radio)
    page.apply_telemetry(replace(snap, listener_ok=False, listener_detail="W" * 300))
    click(page._pause)
    click(page._rows[0])
    QApplication.processEvents()

    # The shell's strip, stream row, page bar, and footer also need room in the window.
    needed = page.minimumSizeHint()
    assert needed.width() <= CONFIG.ui.min_width
    assert needed.height() <= CONFIG.ui.min_height - 4 * theme.TOUCH_PX
    page.resize(CONFIG.ui.min_width, needed.height())
    QApplication.processEvents()
    assert page.size().width() == CONFIG.ui.min_width
    for child in page.findChildren(QWidget):
        if not child.isVisible():
            continue
        corner = child.mapTo(page, QPoint(0, 0))
        assert page.rect().contains(child.rect().translated(corner)), child
        if isinstance(child, QPushButton):
            assert min(child.width(), child.height()) >= theme.TOUCH_PX
        if isinstance(child, QLabel):
            assert child.height() >= child.sizeHint().height(), child.text()
            assert child.width() >= child.sizeHint().width(), child.text()


def test_a_line_that_is_too_wide_is_abbreviated_before_it_is_cut(qtbot: QtBot) -> None:
    label = _ElidedLabel(abbreviate=True)
    qtbot.addWidget(label)
    label.show()
    full = "received 9999999, MAVLink gaps: 99999 events, 999999 messages"
    short = "received 9999999, MAVLink gaps: 99999 ev, 999999 msg"
    metrics = label.fontMetrics()
    label.show_text(full)
    for width, shown in (
        (metrics.size(0, full).width(), full),
        (metrics.size(0, full).width() - 1, short),
        (metrics.size(0, short).width(), short),
    ):
        label.resize(width, label.height())
        assert label.text() == shown
    label.resize(metrics.size(0, short).width() - 2, label.height())
    assert label.text().endswith("\N{HORIZONTAL ELLIPSIS}")
    assert label.full_text == full
