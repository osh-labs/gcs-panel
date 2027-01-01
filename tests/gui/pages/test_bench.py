from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QSizePolicy, QWidget
from pytestqt.qtbot import QtBot

from gcspanel.airunit.types import (
    AirFiles,
    BenchOp,
    BenchOutcome,
    BenchResult,
    BenchSnapshot,
    Connection,
    JobStep,
)
from gcspanel.config import load_config
from gcspanel.control.types import Decision, Permit
from gcspanel.mavlink.types import ArmedState, ArmedView, LastKnown
from gcspanel_app import theme
from gcspanel_app.pages.bench import (
    DEMO_TEXT,
    DIALOG_TITLE,
    LOG_TEXT,
    NO_OPERATION_TEXT,
    NO_POWER_TEXT,
    NOT_AVAILABLE,
    NOT_CONFIGURED_LINES,
    PROPS_ON_TEXT,
    PROPS_TEXT,
    READ_TEXT,
    REASON_BUSY,
    REASON_PROPS,
    RESTART_TEXT,
    RESTORE_BUTTON_TEXT,
    BenchPage,
)
from gcspanel_app.widgets import ConfirmHoldDialog, TouchButton

PAGE_WIDTH, PAGE_HEIGHT = 1280, 676  # the page at the minimum window
SHEET_PX = 82  # the marker sheet of the shell covers this much of the page
HOLD_MS = 40
LEFT = Qt.MouseButton.LeftButton
T0 = 1_800_000_000.0
LOADED = load_config(env={"HOME": "/nonexistent"}).config
CONFIG = replace(LOADED, controls=replace(LOADED.controls, override_hold_ms=HOLD_MS))

DISARMED = ArmedView(ArmedState.DISARMED, 0.4, LastKnown(ArmedState.DISARMED, T0), 0.4)
ARMED = ArmedView(ArmedState.ARMED, 0.4, LastKnown(ArmedState.ARMED, T0), 0.4)
ALLOWED = Decision(Permit.ALLOWED, "vehicle is DISARMED")
BLOCKED = Decision(Permit.BLOCKED, "vehicle is ARMED")
FILES = AirFiles(
    wfb={"channel": "161", "driver_txpower_override": "5"},
    telemetry={"router": "mavfwd", "channels": "8"},
    hidden=7,
    channel=161,
    power_index=5,
    has_backup=True,
    backup_channel=165,
    backup_power_index=1,
    uptime_s=120.0,
    read_mono=1000.0,
    read_utc=T0,
)
CHANGES = ("set-channel", "set-power")


def snapshot(**changes: Any) -> BenchSnapshot:
    snap = BenchSnapshot(
        locked=False,
        lock_text="",
        demo=False,
        configured=True,
        gate=ALLOWED,
        props_off=True,
        connection=Connection.CONNECTED,
        connection_age_s=1.0,
        files=FILES,
        files_age_s=2.5,
        files_stale=False,
        busy=None,
        last=None,
        channel_allowlist=(161, 165),
        power_allowlist=(1, 20),
        log_ok=True,
    )
    return replace(snap, **changes)


def result(outcome: BenchOutcome = BenchOutcome.CONFIRMED, **changes: Any) -> BenchResult:
    steps = (
        JobStep("backup", "done", ""),
        JobStep("write", "done", ""),
        JobStep("restart", "running", "waiting"),
        JobStep("read back", "pending", ""),
        JobStep("ground check", "skipped", "no link"),
        JobStep("apply", "failed", "exit 1"),
    )
    res = BenchResult(
        4,
        BenchOp.SET_CHANNEL,
        165,
        outcome,
        "file shows the new value",
        steps,
        T0,
        T0 + 30,
        165,
        "ground saw the link again",
    )
    return replace(res, **changes)


@pytest.fixture
def page(qtbot: QtBot) -> Iterator[BenchPage]:
    widget = BenchPage(CONFIG)
    qtbot.addWidget(widget)
    widget.resize(PAGE_WIDTH, PAGE_HEIGHT)
    widget.show()
    yield widget


@pytest.fixture
def seen(page: BenchPage) -> list[tuple[Any, ...]]:
    events: list[tuple[Any, ...]] = []
    page.changeRequested.connect(lambda op, v: events.append(("change", op, v)))
    page.restoreRequested.connect(lambda: events.append(("restore",)))
    page.readRequested.connect(lambda: events.append(("read",)))
    page.propsToggled.connect(lambda on: events.append(("props", on)))
    return events


def show(page: BenchPage, armed: ArmedView | None = DISARMED, **changes: Any) -> None:
    page.apply_bench(snapshot(**changes), armed)
    QApplication.processEvents()


def visible[W: QWidget](page: QWidget, kind: type[W]) -> list[W]:
    return [w for w in page.findChildren(kind) if w.isVisible()]


def buttons(page: BenchPage, text: str) -> list[TouchButton]:
    return [b for b in page.findChildren(TouchButton) if b.text() == text and b.isVisible()]


def button(page: BenchPage, text: str) -> TouchButton:
    found = buttons(page, text)
    assert len(found) == 1, text
    return found[0]


def page_text(page: BenchPage) -> str:
    parts: list[str] = []
    for label in visible(page, QLabel):
        parts.append(getattr(label, "full_text", None) or label.text())
    parts += [b.text() for b in visible(page, QPushButton)]
    return "\n".join(parts)


def change_buttons(page: BenchPage) -> list[TouchButton]:
    return list(page._change_buttons)


def dialog_of(page: BenchPage) -> ConfirmHoldDialog:
    dialog = page._dialog
    assert dialog is not None
    assert dialog.isVisible()
    return dialog


def hold(qtbot: QtBot, target: QPushButton, ms: int) -> None:
    QTest.mousePress(target, LEFT)
    qtbot.wait(ms)
    if target.isVisible():
        QTest.mouseRelease(target, LEFT)


def test_builds_and_none_shows_not_available(page: BenchPage) -> None:
    assert page._unavailable.isVisible()
    assert page._unavailable.text() == NOT_AVAILABLE
    assert visible(page, TouchButton) == []
    show(page)
    assert not page._unavailable.isVisible()
    assert len(change_buttons(page)) == 4
    assert button(page, READ_TEXT).isEnabled()
    assert button(page, RESTORE_BUTTON_TEXT).isEnabled()
    page.apply_bench(None, None)
    assert page._unavailable.isVisible()
    assert page.findChildren(TouchButton) == []


def test_locked_has_no_control_and_shows_values(page: BenchPage) -> None:
    show(page, locked=True, lock_text="air unit not validated")
    assert page.findChildren(TouchButton) == []
    text = page_text(page)
    assert "LOCKED" in text
    assert "air unit not validated" in text
    assert "unlocked by the M5 stage 4 validation" in text
    rows = page._values.texts()
    assert ("channel", "161") in rows
    assert ("panel backup", "channel 165, index 1") in rows


def test_not_configured_text_and_read_disabled(page: BenchPage) -> None:
    show(page, configured=False, connection=Connection.NOT_CONFIGURED, files=None)
    lines = page._banner.line_texts()
    # Two lines; the last known state joins the shorter one, as the three lines are full.
    assert lines == (
        f"{NOT_CONFIGURED_LINES[0]}; last heartbeat: DISARMED, 0 s ago",
        NOT_CONFIGURED_LINES[1],
        "Changes disabled: the air unit is NOT CONFIGURED",
    )
    show(page, ARMED, gate=BLOCKED, configured=False, connection=Connection.NOT_CONFIGURED)
    lines = page._banner.line_texts()
    assert lines == (
        f"{NOT_CONFIGURED_LINES[0]}; last heartbeat: ARMED, 0 s ago",
        NOT_CONFIGURED_LINES[1],
        "Changes and reading disabled: vehicle is ARMED",
    )
    assert not button(page, READ_TEXT).isEnabled()
    assert not any(b.isEnabled() for b in change_buttons(page))


@pytest.mark.parametrize("connection", list(Connection))
def test_each_connection_text(page: BenchPage, connection: Connection) -> None:
    show(page, connection=connection)
    assert page._connection_badge.state_text() == connection.value
    assert "checked 1.0 s ago" in page._connection_badge.detail_text()
    usable = connection is Connection.CONNECTED
    assert all(b.isEnabled() is usable for b in change_buttons(page))
    assert button(page, RESTORE_BUTTON_TEXT).isEnabled() is usable
    assert button(page, READ_TEXT).isEnabled()


def test_gate_blocked_disables_everything_and_shows_reason(page: BenchPage) -> None:
    show(page, ARMED, gate=BLOCKED)
    assert page._gate_badge.state_text() == "BLOCKED"
    assert "vehicle is ARMED" in page_text(page)
    for b in visible(page, TouchButton):
        assert not b.isEnabled(), b.text()


def test_without_props_off_changes_are_disabled_and_read_is_enabled(
    page: BenchPage, seen: list[tuple[Any, ...]]
) -> None:
    show(page, props_off=False)
    assert not any(b.isEnabled() for b in change_buttons(page))
    assert not button(page, RESTORE_BUTTON_TEXT).isEnabled()
    assert REASON_PROPS in page_text(page)
    read = button(page, READ_TEXT)
    assert read.isEnabled()
    QTest.mouseClick(read, LEFT)
    assert seen == [("read",)]


def test_busy_disables_change_restore_and_read(page: BenchPage) -> None:
    show(page, busy=BenchOp.SET_CHANNEL, last=result(BenchOutcome.RUNNING))
    assert not any(b.isEnabled() for b in change_buttons(page))
    assert not button(page, RESTORE_BUTTON_TEXT).isEnabled()
    assert not button(page, READ_TEXT).isEnabled()
    assert "requested: 165" in page_text(page)
    show(page)
    assert "requested" not in page_text(page)


def test_toggle_emits_and_follows_the_snapshot(
    page: BenchPage, seen: list[tuple[Any, ...]]
) -> None:
    show(page, props_off=False)
    toggle = button(page, PROPS_TEXT)
    assert toggle.isCheckable()
    assert not toggle.isChecked()
    QTest.mouseClick(toggle, LEFT)
    assert seen == [("props", True)]
    assert not toggle.isChecked()  # the snapshot says off
    assert toggle.text() == PROPS_TEXT
    show(page, props_off=True)
    assert toggle.isChecked()
    assert toggle.text() == PROPS_ON_TEXT
    QTest.mouseClick(toggle, LEFT)
    assert seen[-1] == ("props", False)
    assert toggle.isChecked()


def test_empty_power_allowlist_shows_text_and_no_button(page: BenchPage) -> None:
    show(page, power_allowlist=())
    assert NO_POWER_TEXT in page_text(page)
    assert [b.text() for b in change_buttons(page)] == ["TO 161...", "TO 165..."]
    show(page)
    assert NO_POWER_TEXT not in page_text(page)


def test_change_opens_dialog_and_a_full_hold_emits(
    qtbot: QtBot, page: BenchPage, seen: list[tuple[Any, ...]]
) -> None:
    show(page)
    QTest.mouseClick(button(page, "TO 165..."), LEFT)
    dialog = dialog_of(page)
    assert dialog._title.text() == DIALOG_TITLE
    lines = dialog._lines.text()
    assert "Channel" in lines
    assert "value read: 161" in lines
    assert "new value: 165" in lines
    assert RESTART_TEXT in lines
    assert not dialog.statement_button.isVisible()
    assert dialog.hold_button.text() == "HOLD TO APPLY"
    assert dialog.hold_button.isEnabled()
    QTest.mousePress(dialog.hold_button, LEFT)
    qtbot.waitUntil(lambda: bool(seen), timeout=1000)
    assert not dialog.isVisible()
    assert seen == [("change", "set-channel", 165)]


def test_power_change_dialog_shows_the_index(
    qtbot: QtBot, page: BenchPage, seen: list[tuple[Any, ...]]
) -> None:
    show(page)
    QTest.mouseClick(button(page, "TO 20..."), LEFT)
    dialog = dialog_of(page)
    assert "Air TX power index" in dialog._lines.text()
    assert "value read: 5" in dialog._lines.text()
    QTest.mousePress(dialog.hold_button, LEFT)
    qtbot.waitUntil(lambda: bool(seen), timeout=1000)
    assert seen == [("change", "set-power", 20)]


def test_cancel_and_short_hold_emit_nothing(
    qtbot: QtBot, page: BenchPage, seen: list[tuple[Any, ...]]
) -> None:
    show(page)
    QTest.mouseClick(button(page, "TO 165..."), LEFT)
    dialog = dialog_of(page)
    hold(qtbot, dialog.hold_button, HOLD_MS // 4)
    QTest.mouseClick(dialog.cancel_button, LEFT)
    qtbot.wait(2 * HOLD_MS)
    assert not dialog.isVisible()
    assert seen == []


def test_a_state_change_closes_the_dialog_without_an_action(
    qtbot: QtBot, page: BenchPage, seen: list[tuple[Any, ...]]
) -> None:
    show(page)
    QTest.mouseClick(button(page, "TO 165..."), LEFT)
    dialog = dialog_of(page)
    QTest.mousePress(dialog.hold_button, LEFT)
    show(page, props_off=False)
    assert not dialog.isVisible()
    qtbot.wait(2 * HOLD_MS)
    assert seen == []


@pytest.mark.parametrize(
    ("text", "files"),
    [
        ("TO 165...", replace(FILES, channel=165)),
        ("TO 20...", replace(FILES, power_index=20)),
        ("TO 165...", None),
    ],
)
def test_a_changed_read_value_closes_the_change_dialog(
    qtbot: QtBot,
    page: BenchPage,
    seen: list[tuple[Any, ...]],
    text: str,
    files: AirFiles | None,
) -> None:
    show(page)
    QTest.mouseClick(button(page, text), LEFT)
    dialog = dialog_of(page)
    QTest.mousePress(dialog.hold_button, LEFT)
    show(page, files=files)
    assert not dialog.isVisible()
    qtbot.wait(2 * HOLD_MS)
    assert seen == []


def test_a_new_snapshot_with_the_same_values_keeps_the_dialog(
    qtbot: QtBot, page: BenchPage, seen: list[tuple[Any, ...]]
) -> None:
    show(page)
    QTest.mouseClick(button(page, "TO 165..."), LEFT)
    dialog = dialog_of(page)
    show(page, files_age_s=3.0, connection_age_s=2.0)
    assert dialog.isVisible()
    QTest.mousePress(dialog.hold_button, LEFT)
    qtbot.waitUntil(lambda: bool(seen), timeout=1000)
    assert seen == [("change", "set-channel", 165)]


@pytest.mark.parametrize(
    "files",
    [
        replace(FILES, backup_channel=161),
        replace(FILES, backup_power_index=20),
        replace(FILES, channel=165),
        replace(FILES, power_index=1),
    ],
)
def test_changed_backup_or_read_values_close_the_restore_dialog(
    qtbot: QtBot, page: BenchPage, seen: list[tuple[Any, ...]], files: AirFiles
) -> None:
    show(page)
    QTest.mouseClick(button(page, RESTORE_BUTTON_TEXT), LEFT)
    dialog = dialog_of(page)
    QTest.mousePress(dialog.hold_button, LEFT)
    show(page, files=files)
    assert not dialog.isVisible()
    assert page._dialog is None
    qtbot.wait(2 * HOLD_MS)
    assert seen == []


def test_a_long_allowlist_is_paged(page: BenchPage, seen: list[tuple[Any, ...]]) -> None:
    channels = tuple(range(149, 178, 4)) + (36, 40, 44, 48)
    show(page, channel_allowlist=channels)
    shown = [b.text() for b in change_buttons(page) if b.isVisible()]
    assert shown == ["TO 149...", "TO 153...", "TO 157...", "TO 1...", "TO 20..."]
    nexts = [
        b
        for b in page.findChildren(TouchButton)
        if b.accessibleName() == "next page" and b.isVisible()
    ]
    assert len(nexts) == 1
    QTest.mouseClick(nexts[0], LEFT)
    shown = [b.text() for b in change_buttons(page) if b.isVisible()]
    assert shown == ["TO 161...", "TO 165...", "TO 169...", "TO 1...", "TO 20..."]
    assert seen == []


def test_restore_opens_dialog_with_backup_values(
    qtbot: QtBot, page: BenchPage, seen: list[tuple[Any, ...]]
) -> None:
    show(page)
    QTest.mouseClick(button(page, RESTORE_BUTTON_TEXT), LEFT)
    dialog = dialog_of(page)
    lines = dialog._lines.text()
    assert "Channel: value read 161, backup 165" in lines
    assert "Air TX power index: value read 5, backup 1" in lines
    assert RESTART_TEXT in lines
    QTest.mouseClick(dialog.cancel_button, LEFT)
    assert seen == []
    QTest.mouseClick(button(page, RESTORE_BUTTON_TEXT), LEFT)
    dialog = dialog_of(page)
    QTest.mousePress(dialog.hold_button, LEFT)
    qtbot.waitUntil(lambda: bool(seen), timeout=1000)
    assert seen == [("restore",)]


def test_restore_is_disabled_without_a_backup(page: BenchPage) -> None:
    files = replace(FILES, has_backup=False, backup_channel=None, backup_power_index=None)
    show(page, files=files)
    assert not button(page, RESTORE_BUTTON_TEXT).isEnabled()
    text = page_text(page)
    assert "there is no panel backup" in text
    assert ("panel backup", "none") in page._values.texts()


def test_values_panel_shows_display_keys_and_counts(page: BenchPage) -> None:
    show(page)
    rows = page._values.texts()
    assert rows == (
        ("channel", "161"),
        ("driver_txpower_override", "5"),
        ("router", "mavfwd"),
        ("channels", "8"),
        ("other keys", "7 not shown"),
        ("panel backup", "channel 165, index 1"),
    )
    assert "read 2.5 s ago" in page_text(page)


def test_missing_values_are_not_zero(page: BenchPage) -> None:
    files = replace(FILES, channel=None, power_index=None)
    show(page, files=files)
    assert page._power_read is not None and page._channel_read is not None
    assert page._power_read.text() == theme.NO_VALUE
    assert page._channel_read.text() == theme.NO_VALUE
    show(page, files=None)
    assert "not read yet" in page_text(page)


@pytest.mark.parametrize("outcome", list(BenchOutcome))
def test_steps_and_each_outcome_render(page: BenchPage, outcome: BenchOutcome) -> None:
    show(page, last=result(outcome))
    assert page._result_badge.state_text() == outcome.value
    assert "#4 Set channel 165" in page._result_badge.detail_text()
    text = page_text(page)
    for step in ("backup: done", "restart: running (waiting)", "read back: pending"):
        assert step in text
    assert "ground check: skipped (no link)" in text
    assert "apply: failed (exit 1)" in text
    assert "file shows the new value" in text
    assert "file value: 165" in text
    assert "ground: ground saw the link again" in text


def test_stale_values_are_dimmed(page: BenchPage) -> None:
    show(page, files_stale=True, files_age_s=9.0)
    assert "STALE" in page_text(page)
    assert theme.TEXT_DIM in _first_value(page).styleSheet()
    assert page._channel_read is not None
    assert theme.TEXT_DIM in page._channel_read.styleSheet()
    show(page)
    assert "STALE" not in page_text(page)
    assert theme.TEXT_DIM not in _first_value(page).styleSheet()
    assert theme.TEXT_DIM not in page._channel_read.styleSheet()


def test_log_and_demo_notices(page: BenchPage) -> None:
    show(page, demo=True, log_ok=False)
    text = page_text(page)
    assert DEMO_TEXT in text
    assert LOG_TEXT in text
    assert page._banner.notice_text() == DEMO_TEXT
    assert page._banner.line_texts()[0].startswith(LOG_TEXT)
    assert page._banner.border_color() == theme.RED
    assert not any(b.isEnabled() for b in change_buttons(page))
    show(page)
    assert DEMO_TEXT not in page_text(page)


def test_text_holds_no_unit_address_or_path(page: BenchPage) -> None:
    for changes in (
        {},
        {"configured": False, "connection": Connection.NOT_CONFIGURED},
        {"last": result()},
        {"locked": True, "lock_text": "not validated"},
    ):
        show(page, **changes)
        text = page_text(page)
        assert "dBm" not in text and "mW" not in text
        assert not re.search(r"\d+\.\d+\.\d+\.\d+", text)
        assert not re.search(r"(^|\s)/[A-Za-z]", text)
        assert CONFIG.air_unit.wfb_file not in text
        assert CONFIG.air_unit.telemetry_file not in text


def test_show_and_hide_emit_active_changed(qtbot: QtBot) -> None:
    widget = BenchPage(CONFIG)
    qtbot.addWidget(widget)
    events: list[bool] = []
    widget.activeChanged.connect(events.append)
    widget.show()
    widget.hide()
    assert events == [True, False]


LONG_STEPS = tuple(
    JobStep(f"step number {n}", "failed", "the remote command gave a long message " * 3)
    for n in range(9)
)
TEN_KEYS = {f"display_key_number_{n}": "a long display value " * 3 for n in range(10)}
SIZE_CASES: tuple[dict[str, Any], ...] = (
    {"demo": True, "log_ok": False, "files_stale": True},
    {"gate": BLOCKED, "props_off": False, "power_allowlist": ()},
    {"configured": False, "connection": Connection.NOT_CONFIGURED, "files": None},
    {"channel_allowlist": tuple(range(1, 178, 8)), "power_allowlist": tuple(range(1, 64, 4))},
    {"channel_allowlist": (), "power_allowlist": (7,)},
    {"channel_allowlist": (36, 40, 44, 48, 165), "power_allowlist": tuple(range(1, 13))},
    {"files": replace(FILES, wfb={"channel": "161"}, telemetry={"a": "1", "b": "2"})},
    {"files": replace(FILES, wfb=TEN_KEYS, hidden=123456)},
    {"locked": True, "lock_text": "the air unit group is not validated on this station " * 3},
    {"busy": BenchOp.SET_CHANNEL, "props_off": False},
)


def test_sizes_and_no_clipping_at_minimum_size(page: BenchPage) -> None:
    last = result(
        BenchOutcome.NOT_CONFIRMED,
        detail="the file did not show the value " * 4,
        steps=LONG_STEPS,
        ground_note="the ground did not see the link again within the time " * 3,
    )
    for extra in SIZE_CASES:
        changes = {"last": last, **extra}
        page.apply_bench(snapshot(**changes), DISARMED)
        QApplication.processEvents()
        needed = page.minimumSizeHint()
        assert needed.width() <= PAGE_WIDTH
        assert needed.height() <= PAGE_HEIGHT
        page.resize(PAGE_WIDTH, PAGE_HEIGHT)
        QApplication.processEvents()
        for child in page.findChildren(QWidget):
            if not child.isVisible():
                continue
            corner = child.mapTo(page, QPoint(0, 0))
            assert page.rect().contains(child.rect().translated(corner)), child
            if isinstance(child, QPushButton):
                assert min(child.width(), child.height()) >= theme.TOUCH_PX
            if isinstance(child, QLabel) and not _elided(child):
                assert child.height() >= child.sizeHint().height(), child.text()
                assert child.width() >= child.sizeHint().width(), child.text()


def _elided(label: QLabel) -> bool:
    return label.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Ignored


def _first_value(page: BenchPage) -> QLabel:
    return page._values._rows[0].value


def test_nine_long_steps_are_shown_and_fit(page: BenchPage) -> None:
    show(page, last=result(steps=LONG_STEPS))
    shown = [label for label in page._steps if label.isVisible()]
    assert len(shown) == 9
    for label in shown:
        assert label.full_text.startswith("step number")
        assert page.rect().contains(QRect(label.mapTo(page, QPoint(0, 0)), label.size()))
    # three columns of three rows
    assert len({label.mapTo(page, QPoint(0, 0)).x() for label in shown}) == 3
    assert len({label.mapTo(page, QPoint(0, 0)).y() for label in shown}) == 3


def test_no_operation_yet_text(page: BenchPage) -> None:
    show(page)
    assert page._result_detail.full_text == NO_OPERATION_TEXT
    assert not page._result_badge.isVisible()
    assert not page._result_file.isVisible()


@pytest.mark.parametrize("count", [0, 1, 5, 12])
def test_allowlist_sizes(page: BenchPage, count: int) -> None:
    channels = tuple(range(100, 100 + 4 * count, 4))
    show(page, channel_allowlist=channels, power_allowlist=(1,))
    buttons_ = [b for b in change_buttons(page) if b.text() != "TO 1..."]
    assert [b.text() for b in buttons_] == [f"TO {c}..." for c in channels]
    shown = [b for b in buttons_ if b.isVisible()]
    pagers = [b for b in page.findChildren(TouchButton) if b.accessibleName() == "next page"]
    if count == 0:
        assert NO_POWER_TEXT in page_text(page)
    elif count <= 5:
        assert len(shown) == count
        assert pagers == []
    else:
        assert len(shown) == 3
        assert len(pagers) == 1
    for b in shown:
        assert b.isEnabled()
        assert page.rect().contains(QRect(b.mapTo(page, QPoint(0, 0)), b.size()))


@pytest.mark.parametrize("count", [3, 10])
def test_display_key_counts(page: BenchPage, count: int) -> None:
    keys = {f"key{n}": str(n) for n in range(count)}
    show(page, files=replace(FILES, wfb=keys, telemetry={}, hidden=2))
    rows = page._values.texts()
    assert len(rows) <= 7
    assert rows[-2:] == (("other keys", "2 not shown"), ("panel backup", "channel 165, index 1"))
    if count == 3:
        assert rows[:-2] == tuple(keys.items())
    else:
        assert rows[:4] == tuple(keys.items())[:4]
        assert rows[4] == ("+6 more keys", "")


def test_change_and_read_reasons_are_both_visible(page: BenchPage) -> None:
    show(page, props_off=False, busy=BenchOp.SET_CHANNEL)
    lines = page._banner.line_texts()
    assert f"Changes disabled: {REASON_PROPS}" in lines
    assert f"Reading disabled: {REASON_BUSY}" in lines
    for label in page._banner.line_labels:
        if label.full_text:
            assert label.isVisible()
    show(page, props_off=False)
    lines = page._banner.line_texts()
    assert f"Changes disabled: {REASON_PROPS}" in lines
    assert not any("Reading disabled" in line for line in lines)
    show(page, ARMED, gate=BLOCKED)
    assert "Changes and reading disabled: vehicle is ARMED" in page._banner.line_texts()


@pytest.mark.parametrize("demo", [False, True])
@pytest.mark.parametrize(
    "changes",
    [
        {"props_off": False, "busy": BenchOp.SET_CHANNEL, "log_ok": False},
        {
            "props_off": False,
            "busy": BenchOp.SET_CHANNEL,
            "gate": Decision(Permit.OVERRIDE, "no heartbeat"),
        },
        {"configured": False, "connection": Connection.NOT_CONFIGURED, "files": None},
        {
            "configured": False,
            "connection": Connection.NOT_CONFIGURED,
            "files": None,
            "log_ok": False,
        },
    ],
)
def test_last_known_state_is_drawn_in_full_when_the_banner_is_full(
    page: BenchPage, changes: dict[str, Any], demo: bool
) -> None:
    show(page, demo=demo, **changes)
    drawn = [label.text() for label in page._banner.line_labels if label.isVisible()]
    assert len(drawn) == 3
    assert any("last heartbeat: DISARMED, 0 s ago" in text for text in drawn), drawn
    if not changes.get("log_ok", True):
        assert drawn[0].startswith(LOG_TEXT)
    for full in page._banner.line_texts():
        for reason in full.split("; "):
            # Every reason is drawn whole: no line is elided.
            assert reason in "\n".join(drawn), (reason, drawn)


@pytest.mark.parametrize("size", [(PAGE_WIDTH, PAGE_HEIGHT), (1368, 836)])
def test_no_change_restore_or_read_button_under_the_marker_sheet(
    page: BenchPage, size: tuple[int, int]
) -> None:
    page.resize(*size)
    show(page, channel_allowlist=tuple(range(1, 178, 8)), last=result(steps=LONG_STEPS))
    QApplication.processEvents()
    found = [b for b in page.findChildren(QPushButton) if b.isVisible()]
    assert found
    limit = page.height() - SHEET_PX
    for b in found:
        bottom = b.mapTo(page, QPoint(0, b.height())).y()
        assert bottom <= limit, b.text()
