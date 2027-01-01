from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QSizePolicy, QWidget
from pytestqt.qtbot import QtBot

from gcspanel.config import load_config
from gcspanel.control.interlock import decide
from gcspanel.control.types import (
    Action,
    ActionResult,
    ControlsSnapshot,
    Decision,
    GroundState,
    GroundView,
    LauncherView,
    Outcome,
    Permit,
)
from gcspanel.mavlink.types import ArmedState, ArmedView, LastKnown
from gcspanel_app import theme
from gcspanel_app.pages.controls import (
    DEMO_TEXT,
    LINK_ROWS,
    LOG_TEXT,
    NO_ACTION_TEXT,
    NOT_AVAILABLE,
    OVERRIDE_BUTTON_TEXT,
    OVERRIDE_HOLD_TEXT,
    OVERRIDE_STATE_TEXT,
    OVERRIDE_STATEMENT,
    STOP_WARNING,
    ControlsPage,
    preset_text,
)
from gcspanel_app.widgets import HoldButton, Pager, StateBadge, TouchButton
from gcspanel_app.widgets.panel import ValueCell

# A page at the minimum window: 1280 x 800 less navigation 56, status line 36, and footer 32.
PAGE_WIDTH, PAGE_HEIGHT = 1280, 676
SHEET_PX = 82  # the lowest part of a page, which the marker sheet of the shell may cover
HOLD_MS = 30
OVERRIDE_HOLD_MS = 40
LEFT = Qt.MouseButton.LeftButton
T0 = 1_800_000_000.0
LOADED = load_config(env={"HOME": "/nonexistent"}).config
CONFIG = replace(
    LOADED,
    controls=replace(LOADED.controls, hold_ms=HOLD_MS, override_hold_ms=OVERRIDE_HOLD_MS),
)

DISARMED = ArmedView(ArmedState.DISARMED, 0.4, LastKnown(ArmedState.DISARMED, T0), 0.4)
ARMED = ArmedView(ArmedState.ARMED, 0.4, LastKnown(ArmedState.ARMED, T0), 0.4)
NO_HEARTBEAT = ArmedView(ArmedState.UNKNOWN, None, LastKnown(ArmedState.DISARMED, T0), 840.0)
LAST_ARMED = ArmedView(ArmedState.UNKNOWN, None, LastKnown(ArmedState.ARMED, T0), 30.0)
STORE_ERROR = ArmedView(ArmedState.UNKNOWN, None, LastKnown(ArmedState.ARMED, T0, True), 5.0)
VIEWS = (None, DISARMED, ARMED, NO_HEARTBEAT, LAST_ARMED, STORE_ERROR)
GROUND = GroundState("active", 2, 1, "monitor", 165, 1000.0, T0)


def permits(armed: ArmedView | None) -> dict[str, Decision]:
    return {action.value: decide(action, armed) for action in Action}


def snapshot(armed: ArmedView | None = DISARMED, **changes: Any) -> ControlsSnapshot:
    snap = ControlsSnapshot(
        locked=False,
        lock_text="",
        demo=False,
        permits=permits(armed),
        ground=GroundView(GROUND, 1.2, False),
        busy=None,
        last=None,
        power_presets=(1, 20),
        log_ok=True,
    )
    return replace(snap, **changes)


@pytest.fixture
def page(qtbot: QtBot) -> Iterator[ControlsPage]:
    widget = ControlsPage(CONFIG)
    qtbot.addWidget(widget)
    widget.resize(PAGE_WIDTH, PAGE_HEIGHT)
    widget.show()
    yield widget


@pytest.fixture
def requests(page: ControlsPage) -> list[tuple[str, int, bool]]:
    seen: list[tuple[str, int, bool]] = []
    page.actionRequested.connect(lambda a, i, o: seen.append((a, i, o)))
    return seen


def show(page: ControlsPage, armed: ArmedView | None = DISARMED, **changes: Any) -> None:
    page.apply_controls(snapshot(armed, **changes), armed)
    QApplication.processEvents()


def visible[W: QWidget](page: QWidget, kind: type[W]) -> list[W]:
    return [w for w in page.findChildren(kind) if w.isVisible()]


def buttons(page: ControlsPage, text: str) -> list[TouchButton]:
    return [b for b in page.findChildren(TouchButton) if b.text() == text]


def button(page: ControlsPage, text: str) -> TouchButton:
    found = buttons(page, text)
    assert len(found) == 1, text
    return found[0]


def page_text(page: ControlsPage) -> str:
    parts = [label.text() for label in visible(page, QLabel)]
    parts += [b.text() for b in visible(page, QPushButton)]
    return "\n".join(parts)


def cells(page: ControlsPage) -> dict[str, ValueCell]:
    """The read-back values, and the index of panel 02 when the page shows it."""
    shown = {key: cell for key, cell in page._cells.items() if key != "age"}
    if page._power_cell is not None:
        shown["power"] = page._power_cell
    return shown


def banner_shown(page: ControlsPage) -> list[str]:
    """The texts of the banner lines as drawn, after any eliding."""
    return [label.text() for label in page._banner.line_labels if label.isVisible()]


def badge_of(page: ControlsPage, action: Action) -> StateBadge:
    return page._permit_badges[action]


def hold(qtbot: QtBot, target: QPushButton, ms: int) -> None:
    QTest.mousePress(target, LEFT)
    qtbot.wait(ms)
    if target.isVisible():
        QTest.mouseRelease(target, LEFT)


def test_builds_and_none_shows_not_available(page: ControlsPage) -> None:
    assert page._unavailable.isVisible()
    assert page._unavailable.text() == NOT_AVAILABLE
    assert page.findChildren(HoldButton) == []
    show(page)
    assert not page._unavailable.isVisible()
    assert len(page.findChildren(HoldButton)) == 4 + 2
    page.apply_controls(None, DISARMED)
    QApplication.processEvents()
    assert page._unavailable.isVisible()
    assert page.findChildren(HoldButton) == []


def test_locked_has_no_action_control_and_shows_values(page: ControlsPage) -> None:
    show(page, NO_HEARTBEAT, locked=True, lock_text="ground controls are locked")
    assert page.findChildren(HoldButton) == []
    assert buttons(page, OVERRIDE_BUTTON_TEXT) == []
    assert not [b for b in page.findChildren(TouchButton) if b.isVisible()]
    text = page_text(page)
    assert "LOCKED" in text
    assert "ground controls are locked" in text
    assert "M5 stage 3" in text
    # The banner and the read-back stay. The index is in panel 02, which the lock replaces.
    assert page._banner.isVisible()
    shown = cells(page)
    assert shown["service"].value_text() == "active"
    assert shown["adapters"].value_text() == "2"
    assert shown["mode"].value_text() == "monitor"
    assert shown["channel"].value_text() == "165"
    assert "power" not in shown
    show(page, NO_HEARTBEAT)
    assert cells(page)["power"].value_text() == "1"


def test_missing_values_are_not_zero(page: ControlsPage) -> None:
    empty = GroundState(None, None, None, None, None, 1000.0, T0)
    show(page, ground=GroundView(empty, 0.5, False))
    assert set(cells(page)) == {"service", "adapters", "mode", "channel", "power"}
    for cell in cells(page).values():
        assert cell.value_text() == theme.NO_VALUE
    show(page, ground=None)
    for cell in cells(page).values():
        assert cell.value_text() == theme.NO_VALUE
    assert page._cells["age"].value_text() == "not read yet"


@pytest.mark.parametrize("armed", VIEWS)
def test_each_permit_renders_its_text_and_reason(
    page: ControlsPage, armed: ArmedView | None
) -> None:
    show(page, armed)
    for action in Action:
        decision = decide(action, armed)
        badge = badge_of(page, action)
        assert badge.state_text() == decision.permit.value
        # The reasons moved from the rows to the banner, unchanged and in full.
        assert any(decision.reason in line for line in banner_shown(page))


def test_full_hold_emits_and_early_release_does_not(
    qtbot: QtBot, page: ControlsPage, requests: list[tuple[str, int, bool]]
) -> None:
    show(page)
    stop = button(page, "HOLD TO STOP LINK")
    assert isinstance(stop, HoldButton)
    QTest.mousePress(stop, LEFT)
    QTest.mouseRelease(stop, LEFT)
    qtbot.wait(3 * HOLD_MS)
    assert requests == []
    with qtbot.waitSignal(page.actionRequested, timeout=1000):
        QTest.mousePress(stop, LEFT)
    QTest.mouseRelease(stop, LEFT)
    assert requests == [("link-stop", -1, False)]
    power = button(page, preset_text(20))
    with qtbot.waitSignal(page.actionRequested, timeout=1000):
        QTest.mousePress(power, LEFT)
    QTest.mouseRelease(power, LEFT)
    assert requests[-1] == ("set-power", 20, False)


@pytest.mark.parametrize("armed", [None, ARMED, LAST_ARMED, STORE_ERROR])
def test_blocked_controls_are_visible_and_disabled(
    qtbot: QtBot, page: ControlsPage, requests: list[tuple[str, int, bool]], armed: ArmedView | None
) -> None:
    show(page, armed)
    assert page.findChildren(HoldButton) == []
    assert buttons(page, OVERRIDE_BUTTON_TEXT) == []
    for text in ("HOLD TO START LINK", "HOLD TO STOP LINK", preset_text(1)):
        control = button(page, text)
        assert control.isVisible()
        assert not control.isEnabled()
        hold(qtbot, control, 3 * HOLD_MS)
    assert requests == []


def test_override_opens_the_dialog_and_confirms_with_override(
    qtbot: QtBot, page: ControlsPage, requests: list[tuple[str, int, bool]]
) -> None:
    show(page, NO_HEARTBEAT)
    overrides = buttons(page, OVERRIDE_BUTTON_TEXT)
    assert len(overrides) == 3  # start, restart, reload
    assert all(b.tone() == "mark" for b in overrides)
    QTest.mouseClick(overrides[0], LEFT)
    dialog = page._dialog
    assert dialog is not None
    assert dialog.isVisible()
    lines = dialog._lines.text()
    assert "START LINK" in lines
    assert "last heartbeat: DISARMED, 14 min ago" in lines
    assert OVERRIDE_STATE_TEXT in lines
    assert dialog.statement_button.text() == OVERRIDE_STATEMENT
    assert not dialog.hold_button.isEnabled()
    hold(qtbot, dialog.hold_button, 2 * OVERRIDE_HOLD_MS)
    assert requests == []
    QTest.mouseClick(dialog.statement_button, LEFT)
    assert dialog.hold_button.text() == OVERRIDE_HOLD_TEXT
    QTest.mousePress(dialog.hold_button, LEFT)
    qtbot.waitUntil(lambda: bool(requests), timeout=1000)
    assert not dialog.isVisible()
    assert requests == [("link-start", -1, True)]


def test_a_permit_change_closes_the_dialog_without_an_action(
    qtbot: QtBot, page: ControlsPage, requests: list[tuple[str, int, bool]]
) -> None:
    show(page, NO_HEARTBEAT)
    QTest.mouseClick(buttons(page, OVERRIDE_BUTTON_TEXT)[1], LEFT)
    dialog = page._dialog
    assert dialog is not None
    assert dialog.isVisible()
    QTest.mouseClick(dialog.statement_button, LEFT)
    QTest.mousePress(dialog.hold_button, LEFT)
    show(page, LAST_ARMED)
    assert not dialog.isVisible()
    qtbot.wait(2 * OVERRIDE_HOLD_MS)
    assert requests == []
    assert buttons(page, OVERRIDE_BUTTON_TEXT) == []


@pytest.mark.parametrize("armed", VIEWS)
def test_no_override_for_power_or_stop(page: ControlsPage, armed: ArmedView | None) -> None:
    forced = {action.value: Decision(Permit.OVERRIDE, "no heartbeat") for action in Action}
    for permit_map in (permits(armed), forced):
        page.apply_controls(snapshot(armed, permits=permit_map), armed)
        assert len(buttons(page, OVERRIDE_BUTTON_TEXT)) <= 3
        stop = button(page, "HOLD TO STOP LINK")
        power = button(page, preset_text(1))
        if permit_map is forced:
            assert not stop.isEnabled()
            assert not power.isEnabled()


def test_stop_card_shows_the_failsafe_warning(page: ControlsPage) -> None:
    for armed in VIEWS:
        show(page, armed)
        assert STOP_WARNING in page_text(page)


@pytest.mark.parametrize("armed", [DISARMED, NO_HEARTBEAT, ARMED])
def test_stop_is_the_last_card_and_has_the_caution_tone(
    page: ControlsPage, armed: ArmedView | None
) -> None:
    show(page, armed)
    assert [action for action, _name, _hold in LINK_ROWS][-1] is Action.LINK_STOP
    stop = button(page, "HOLD TO STOP LINK")
    assert stop.tone() == "caution"
    mine = page._permit_badges[Action.LINK_STOP].mapTo(page, QPoint(0, 0))
    for action in (Action.LINK_START, Action.LINK_RESTART, Action.RELOAD_DRIVER):
        other = page._permit_badges[action].mapTo(page, QPoint(0, 0))
        assert (other.y(), other.x()) < (mine.y(), mine.x())


def test_stale_read_back_is_dimmed(page: ControlsPage) -> None:
    show(page, ground=GroundView(GROUND, 7.5, True))
    age = page._cells["age"]
    assert age.value_text().startswith("STALE")
    assert "7.5 s ago" in age.value_text()
    for cell in cells(page).values():
        assert theme.TEXT_DIM in cell.value.styleSheet()
    show(page)
    assert "STALE" not in age.value_text()
    assert age.value_text() == "1.2 s ago"
    for cell in cells(page).values():
        assert theme.TEXT_DIM not in cell.value.styleSheet()


def result(action: Action, index: int | None, outcome: Outcome) -> ActionResult:
    return ActionResult(
        3, action, index, False, outcome, "waiting for read-back", T0, None, None, GROUND, None
    )


def test_requested_index_shows_only_while_busy(page: ControlsPage) -> None:
    running = result(Action.SET_POWER, 20, Outcome.RUNNING)
    show(page, busy=Action.SET_POWER, last=running)
    assert "requested: index 20" in page_text(page)
    assert all(not b.isEnabled() for b in page.findChildren(TouchButton) if b.isVisible())
    done = replace(running, outcome=Outcome.CONFIRMED, after=replace(GROUND, power_index=20))
    show(page, last=done)
    text = page_text(page)
    assert "requested" not in text
    assert "CONFIRMED" in text
    assert "before: service active" in text
    assert "index 20" in text
    assert button(page, preset_text(1)).isEnabled()


def test_no_action_yet_has_no_badge(page: ControlsPage) -> None:
    show(page)
    assert not page._result_badge.isVisible()
    assert page._result_detail.full_text == NO_ACTION_TEXT
    show(page, last=result(Action.LINK_STOP, None, Outcome.CONFIRMED))
    assert page._result_badge.isVisible()
    assert page._result_badge.state_text() == "CONFIRMED"


def test_busy_disables_every_action_control(page: ControlsPage) -> None:
    show(page, NO_HEARTBEAT, busy=Action.LINK_RESTART)
    assert all(not b.isEnabled() for b in buttons(page, OVERRIDE_BUTTON_TEXT))
    show(page, busy=Action.LINK_STOP)
    assert all(not b.isEnabled() for b in page.findChildren(HoldButton))


def test_power_is_an_index_and_never_a_unit(page: ControlsPage) -> None:
    last = result(Action.SET_POWER, 20, Outcome.RUNNING)
    for armed in VIEWS:
        show(page, armed, busy=Action.SET_POWER, last=last)
        text = page_text(page)
        assert "index" in text
        assert "dBm" not in text
        assert "mW" not in text


def test_log_and_demo_notices(page: ControlsPage) -> None:
    show(page)
    assert LOG_TEXT not in page_text(page)
    assert DEMO_TEXT not in page_text(page)
    show(page, log_ok=False)
    assert LOG_TEXT in page_text(page)
    assert page._banner.border_color() == theme.RED
    show(page, demo=True)
    assert DEMO_TEXT in page_text(page)
    assert page._banner.notice_text() == DEMO_TEXT


def test_one_reason_for_every_action_is_one_line(page: ControlsPage) -> None:
    show(page, DISARMED)
    assert banner_shown(page) == ["vehicle is DISARMED", "last heartbeat: DISARMED, 0 s ago"]
    show(page, ARMED)
    assert banner_shown(page)[0] == "vehicle is ARMED"
    assert page._banner.border_color() == theme.MAGENTA


MIXED = (
    "START, RESTART, RELOAD: no heartbeat; recovery only through the override",
    "STOP, SET POWER: no heartbeat; blocked until a heartbeat shows DISARMED",
)


@pytest.mark.parametrize("log_ok", [True, False])
@pytest.mark.parametrize("demo", [False, True])
def test_each_distinct_reason_is_shown_in_full_with_its_actions(
    page: ControlsPage, log_ok: bool, demo: bool
) -> None:
    show(page, NO_HEARTBEAT, log_ok=log_ok, demo=demo)
    shown = banner_shown(page)
    for line in MIXED:
        assert any(text.startswith(line) for text in shown), (line, shown)
    # The last known state and its age are drawn in full (Ref E.4), as drawn after eliding.
    assert any("last heartbeat: DISARMED, 14 min ago" in text for text in shown), shown
    if log_ok:
        assert "last heartbeat: DISARMED, 14 min ago" in shown
    else:
        # The alarm stays first, hides no reason, and carries the last known state.
        assert shown[0] == f"{LOG_TEXT}; last heartbeat: DISARMED, 14 min ago"
        assert len(shown) == 3


def test_three_reasons_and_the_alarm_hide_no_reason(page: ControlsPage) -> None:
    mixed = {
        Action.LINK_START.value: Decision(Permit.ALLOWED, "vehicle is DISARMED"),
        Action.LINK_RESTART.value: Decision(Permit.OVERRIDE, "no heartbeat"),
        Action.RELOAD_DRIVER.value: Decision(Permit.OVERRIDE, "no heartbeat"),
        Action.LINK_STOP.value: Decision(Permit.BLOCKED, "vehicle is ARMED"),
        Action.SET_POWER.value: Decision(Permit.BLOCKED, "vehicle is ARMED"),
    }
    for log_ok in (True, False):
        show(page, NO_HEARTBEAT, permits=mixed, log_ok=log_ok, demo=True)
        lines = banner_shown(page)
        shown = "\n".join(lines)
        assert "START: vehicle is DISARMED" in shown
        assert "RESTART, RELOAD: no heartbeat" in shown
        assert "STOP, SET POWER: vehicle is ARMED" in shown
        assert (LOG_TEXT in shown) is not log_ok
        assert lines[0].startswith(LOG_TEXT) is not log_ok
        # The last known state and its age are drawn in full, not elided.
        assert "last heartbeat: DISARMED, 14 min ago" in shown, lines


@pytest.mark.parametrize("armed", [DISARMED, NO_HEARTBEAT])
@pytest.mark.parametrize("presets", [(1,), (1, 5, 10, 20), tuple(range(1, 21))])
def test_no_hold_or_override_button_in_the_lowest_part(
    page: ControlsPage, armed: ArmedView, presets: tuple[int, ...]
) -> None:
    launchers = (LauncherView("qgc", "QGroundControl", True, ""),)
    show(page, armed, power_presets=presets, launchers=launchers, last=LAST_RELOAD)
    sheet = QRect(0, PAGE_HEIGHT - SHEET_PX, PAGE_WIDTH, SHEET_PX)
    risky = [*visible(page, HoldButton), *buttons(page, OVERRIDE_BUTTON_TEXT)]
    assert risky
    for control in risky:
        corner = control.mapTo(page, QPoint(0, 0))
        assert not control.rect().translated(corner).intersects(sheet), control.text()


def test_one_four_and_twenty_presets(
    qtbot: QtBot, page: ControlsPage, requests: list[tuple[str, int, bool]]
) -> None:
    show(page, power_presets=(1,))
    assert [b.text() for b in visible(page, HoldButton) if "INDEX" in b.text()] == [preset_text(1)]
    assert visible(page, Pager) == []
    four = (1, 5, 10, 20)
    show(page, power_presets=four)
    assert sorted(b.text() for b in visible(page, HoldButton) if "INDEX" in b.text()) == sorted(
        preset_text(index) for index in four
    )
    assert visible(page, Pager) == []
    twenty = tuple(range(1, 21))
    show(page, power_presets=twenty)
    shown = [b.text() for b in visible(page, HoldButton) if "INDEX" in b.text()]
    assert shown == [preset_text(1), preset_text(2)]
    pagers = visible(page, Pager)
    assert len(pagers) == 1
    assert pagers[0].text() == "1 / 10"
    QTest.mouseClick(pagers[0].next_button, LEFT)
    QApplication.processEvents()
    shown = [b.text() for b in visible(page, HoldButton) if "INDEX" in b.text()]
    assert shown == [preset_text(3), preset_text(4)]
    with qtbot.waitSignal(page.actionRequested, timeout=1000):
        QTest.mousePress(button(page, preset_text(4)), LEFT)
    QTest.mouseRelease(button(page, preset_text(4)), LEFT)
    assert requests == [("set-power", 4, False)]
    # A permit change rebuilds the controls and keeps the page.
    show(page, NO_HEARTBEAT, power_presets=twenty)
    assert visible(page, Pager)[0].text() == "2 / 10"
    assert all(not b.isEnabled() for b in buttons(page, preset_text(3)))


def test_launcher_buttons_follow_launchers(page: ControlsPage) -> None:
    seen: list[str] = []
    page.launchRequested.connect(seen.append)
    show(page)
    assert buttons(page, "QGroundControl") == []
    launchers = (
        LauncherView("qgc", "QGroundControl", True, ""),
        LauncherView("viewer", "Video", False, "not configured"),
    )
    show(page, launchers=launchers)
    assert "not configured" in page_text(page)
    qgc = button(page, "QGroundControl")
    viewer = button(page, "Video")
    assert qgc.isEnabled()
    assert not viewer.isEnabled()
    QTest.mouseClick(qgc, LEFT)
    QTest.mouseClick(viewer, LEFT)
    assert seen == ["qgc"]
    show(page)
    assert buttons(page, "QGroundControl") == []


def test_show_and_hide_emit_active_changed(qtbot: QtBot) -> None:
    widget = ControlsPage(CONFIG)
    qtbot.addWidget(widget)
    seen: list[bool] = []
    widget.activeChanged.connect(seen.append)
    widget.show()
    widget.hide()
    assert seen == [True, False]


def test_sizes_and_no_clipping_at_minimum_size(page: ControlsPage) -> None:
    launchers = (
        LauncherView("qgc", "QGroundControl", True, ""),
        LauncherView("viewer", "Video viewer", False, "the command is not on the path " * 4),
    )
    last = replace(
        result(Action.RELOAD_DRIVER, None, Outcome.NOT_CONFIRMED),
        override=True,
        detail="read-back did not show the expected state " * 4,
        after=GROUND,
    )
    ground = GroundView(replace(GROUND, service="activating", channel=177), 59_000.0, True)
    for armed in (NO_HEARTBEAT, STORE_ERROR, DISARMED):
        page.apply_controls(
            snapshot(
                armed,
                demo=True,
                log_ok=False,
                ground=ground,
                last=last,
                power_presets=(1, 20, 63),
                launchers=launchers,
            ),
            armed,
        )
        QApplication.processEvents()

        # The navigation, status line, and footer take the rest of the minimum window.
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


LAST_RELOAD = replace(
    result(Action.RELOAD_DRIVER, None, Outcome.NOT_CONFIRMED), override=True, after=GROUND
)
