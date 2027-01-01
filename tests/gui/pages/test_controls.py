from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt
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
    LOG_TEXT,
    NOT_AVAILABLE,
    OVERRIDE_STATE_TEXT,
    OVERRIDE_STATEMENT,
    STOP_WARNING,
    ControlsPage,
)
from gcspanel_app.widgets import HoldButton, StateBadge, Tile, TouchButton

PAGE_WIDTH, PAGE_HEIGHT = 1264, 560  # a page at the minimum window size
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
    widget.resize(CONFIG.ui.min_width, 560)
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


def tiles(page: ControlsPage) -> dict[str, Tile]:
    return {tile._title.text(): tile for tile in page.findChildren(Tile)}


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
    assert buttons(page, "Override") == []
    text = page_text(page)
    assert "LOCKED" in text
    assert "ground controls are locked" in text
    assert "M5 stage 3" in text
    shown = tiles(page)
    assert shown["Service"].value_text() == "active"
    assert shown["Adapters"].value_text() == "2"
    assert shown["Mode and channel"].value_text() == "monitor 165"
    assert shown["Ground TX power index"].value_text() == "1"


def test_missing_values_are_not_zero(page: ControlsPage) -> None:
    empty = GroundState(None, None, None, None, None, 1000.0, T0)
    show(page, ground=GroundView(empty, 0.5, False))
    for tile in tiles(page).values():
        assert tile.value_text() == theme.NO_VALUE
    show(page, ground=None)
    for tile in tiles(page).values():
        assert tile.value_text() == theme.NO_VALUE


@pytest.mark.parametrize("armed", VIEWS)
def test_each_permit_renders_its_text_and_reason(
    page: ControlsPage, armed: ArmedView | None
) -> None:
    show(page, armed)
    for action in Action:
        decision = decide(action, armed)
        badge = badge_of(page, action)
        assert badge.state_text() == decision.permit.value
        assert page._reasons[action].text() == decision.reason


def test_full_hold_emits_and_early_release_does_not(
    qtbot: QtBot, page: ControlsPage, requests: list[tuple[str, int, bool]]
) -> None:
    show(page)
    stop = button(page, "Hold to stop link")
    assert isinstance(stop, HoldButton)
    QTest.mousePress(stop, LEFT)
    QTest.mouseRelease(stop, LEFT)
    qtbot.wait(3 * HOLD_MS)
    assert requests == []
    with qtbot.waitSignal(page.actionRequested, timeout=1000):
        QTest.mousePress(stop, LEFT)
    QTest.mouseRelease(stop, LEFT)
    assert requests == [("link-stop", -1, False)]
    power = button(page, "Hold: index 20")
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
    assert buttons(page, "Override") == []
    for text in ("Hold to start link", "Hold to stop link", "Hold: index 1"):
        control = button(page, text)
        assert control.isVisible()
        assert not control.isEnabled()
        hold(qtbot, control, 3 * HOLD_MS)
    assert requests == []


def test_override_opens_the_dialog_and_confirms_with_override(
    qtbot: QtBot, page: ControlsPage, requests: list[tuple[str, int, bool]]
) -> None:
    show(page, NO_HEARTBEAT)
    overrides = buttons(page, "Override")
    assert len(overrides) == 3  # start, restart, reload
    QTest.mouseClick(overrides[0], LEFT)
    dialog = page._dialog
    assert dialog is not None
    assert dialog.isVisible()
    lines = dialog._lines.text()
    assert "Start link" in lines
    assert "last heartbeat: DISARMED, 14 min ago" in lines
    assert OVERRIDE_STATE_TEXT in lines
    assert dialog.statement_button.text() == OVERRIDE_STATEMENT
    assert not dialog.hold_button.isEnabled()
    hold(qtbot, dialog.hold_button, 2 * OVERRIDE_HOLD_MS)
    assert requests == []
    QTest.mouseClick(dialog.statement_button, LEFT)
    assert dialog.hold_button.text() == "Hold to override"
    QTest.mousePress(dialog.hold_button, LEFT)
    qtbot.waitUntil(lambda: bool(requests), timeout=1000)
    assert not dialog.isVisible()
    assert requests == [("link-start", -1, True)]


def test_a_permit_change_closes_the_dialog_without_an_action(
    qtbot: QtBot, page: ControlsPage, requests: list[tuple[str, int, bool]]
) -> None:
    show(page, NO_HEARTBEAT)
    QTest.mouseClick(buttons(page, "Override")[1], LEFT)
    dialog = page._dialog
    assert dialog is not None
    assert dialog.isVisible()
    QTest.mouseClick(dialog.statement_button, LEFT)
    QTest.mousePress(dialog.hold_button, LEFT)
    show(page, LAST_ARMED)
    assert not dialog.isVisible()
    qtbot.wait(2 * OVERRIDE_HOLD_MS)
    assert requests == []
    assert buttons(page, "Override") == []


@pytest.mark.parametrize("armed", VIEWS)
def test_no_override_for_power_or_stop(page: ControlsPage, armed: ArmedView | None) -> None:
    forced = {action.value: Decision(Permit.OVERRIDE, "no heartbeat") for action in Action}
    for permit_map in (permits(armed), forced):
        page.apply_controls(snapshot(armed, permits=permit_map), armed)
        assert len(buttons(page, "Override")) <= 3
        stop = button(page, "Hold to stop link")
        power = button(page, "Hold: index 1")
        if permit_map is forced:
            assert not stop.isEnabled()
            assert not power.isEnabled()


def test_stop_row_shows_the_failsafe_warning(page: ControlsPage) -> None:
    for armed in VIEWS:
        show(page, armed)
        assert STOP_WARNING in page_text(page)


def test_stale_read_back_is_dimmed(page: ControlsPage) -> None:
    show(page, ground=GroundView(GROUND, 7.5, True))
    for tile in tiles(page).values():
        assert "STALE" in tile.lines_text()
        assert "7.5 s ago" in tile.lines_text()
        assert theme.TEXT_DIM in tile._value.styleSheet()
    show(page)
    for tile in tiles(page).values():
        assert "STALE" not in tile.lines_text()
        assert theme.TEXT_DIM not in tile._value.styleSheet()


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
    assert button(page, "Hold: index 1").isEnabled()


def test_busy_disables_every_action_control(page: ControlsPage) -> None:
    show(page, NO_HEARTBEAT, busy=Action.LINK_RESTART)
    assert all(not b.isEnabled() for b in buttons(page, "Override"))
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
    show(page, demo=True)
    assert DEMO_TEXT in page_text(page)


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
    qgc = button(page, "QGroundControl")
    viewer = button(page, "Video: not configured")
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
        LauncherView("qgc", "QGroundControl", False, "not configured"),
        LauncherView("viewer", "Video viewer", False, "not configured"),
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

        # The shell's strip, stream row, page bar, and footer also need room in the window.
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
