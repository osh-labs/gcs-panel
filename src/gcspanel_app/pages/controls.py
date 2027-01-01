"""Controls page: read-back, the ground controls with their interlock state, and the result.

The page reads snapshots and emits signals. It starts no process and opens nothing. Every value it
shows as the state of the system is a value read from the system (rule 4). A requested value is
shown only while its action runs, and it is labeled "requested".
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QHideEvent, QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gcspanel.config import Config
from gcspanel.control.interlock import last_known_text
from gcspanel.control.types import (
    Action,
    ActionResult,
    ControlsSnapshot,
    Decision,
    GroundState,
    GroundView,
    LauncherView,
    Permit,
)
from gcspanel.mavlink.types import ArmedView
from gcspanel_app import theme
from gcspanel_app.widgets import ConfirmHoldDialog, HoldButton, StateBadge, Tile, TouchButton

NOT_AVAILABLE = "not available"
DEMO_TEXT = "DEMO: simulated, nothing is changed"
LOG_TEXT = "action log cannot be written: actions are refused"
UNLOCK_TEXT = "unlocked by the M5 stage 3 validation"
STOP_WARNING = "Stopping the link can trigger the vehicle's failsafe"
OVERRIDE_TITLE = "Recovery override"
OVERRIDE_STATE_TEXT = "The telemetry link is down. The vehicle state is not known."
OVERRIDE_STATEMENT = "Vehicle is disarmed, props clear"
OVERRIDE_HOLD_TEXT = "Hold to override"
OVERRIDE_BUTTON_TEXT = "Override"
NOT_READ = "not read yet"

# The four link controls, in display order: action, row name, hold text.
LINK_ROWS: tuple[tuple[Action, str, str], ...] = (
    (Action.LINK_START, "Start link", "Hold to start link"),
    (Action.LINK_STOP, "Stop link", "Hold to stop link"),
    (Action.LINK_RESTART, "Restart link", "Hold to restart link"),
    (Action.RELOAD_DRIVER, "Reload driver", "Hold to reload driver"),
)
POWER_NAME = "TX power index"
_ACTION_NAMES: dict[Action, str] = {
    **{action: name for action, name, _hold in LINK_ROWS},
    Action.SET_POWER: "Set TX power index",
}
# The override is offered only for these actions, and only while their permit is OVERRIDE ONLY.
_OVERRIDE_ACTIONS = frozenset({Action.LINK_START, Action.LINK_RESTART, Action.RELOAD_DRIVER})

type _Kind = str  # "hold", "override", "blocked"


class ControlsPage(QWidget):
    """Shows the last controls snapshot it was given."""

    actionRequested = Signal(str, int, bool)  # Action value, index or -1, override
    launchRequested = Signal(str)
    activeChanged = Signal(bool)

    def __init__(self, cfg: Config) -> None:
        super().__init__()
        self._hold_ms = cfg.controls.hold_ms
        self._override_hold_ms = cfg.controls.override_hold_ms
        self._controls: ControlsSnapshot | None = None
        self._armed: ArmedView | None = None
        self._structure: object = None
        self._launch_key: object = None
        self._override_action: Action | None = None
        self._action_buttons: list[TouchButton] = []
        self._permit_badges: dict[Action, StateBadge] = {}
        self._reasons: dict[Action, _ElidedLabel] = {}
        self._power_requested: QLabel | None = None
        # Made for one opening and dropped after it closes, so that no hold button of the dialog
        # stays in the page while no override is offered.
        self._dialog: ConfirmHoldDialog | None = None

        self._unavailable = _label()
        self._unavailable.setText(NOT_AVAILABLE)
        self._unavailable.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._body = QWidget()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._unavailable)
        outer.addWidget(self._body)

        layout = QVBoxLayout(self._body)
        half = theme.SPACING_PX // 2
        layout.setContentsMargins(theme.SPACING_PX, half, theme.SPACING_PX, half)
        layout.setSpacing(half)

        # 1. Notice line
        self._lock_badge = StateBadge()
        self._notice = _label()
        self._notice.setStyleSheet(f"color: {theme.ORANGE};")
        notice = QHBoxLayout()
        notice.setSpacing(2 * theme.SPACING_PX)
        notice.addWidget(self._lock_badge)
        notice.addWidget(self._notice)
        notice.addStretch(1)
        layout.addLayout(notice)

        # 2. Interlock line
        self._armed_badge = StateBadge()
        self._last_known = _label(dim=True)
        interlock = QHBoxLayout()
        interlock.setSpacing(2 * theme.SPACING_PX)
        interlock.addWidget(self._armed_badge)
        interlock.addWidget(self._last_known)
        interlock.addStretch(1)
        layout.addLayout(interlock)

        # 3. Read-back tiles
        self._tiles = {
            "service": Tile("Service"),
            "adapters": Tile("Adapters"),
            "mode": Tile("Mode and channel"),
            "power": Tile("Ground TX power index"),
        }
        tiles = QHBoxLayout()
        tiles.setSpacing(theme.SPACING_PX)
        for tile in self._tiles.values():
            tile_layout = tile.layout()
            if tile_layout is not None:
                tile_layout.setContentsMargins(*(theme.SPACING_PX // 2,) * 4)
            tiles.addWidget(tile, 1)
        layout.addLayout(tiles)

        # 4 and 5. Link controls and power: rebuilt when their structure changes.
        self._actions_slot = QVBoxLayout()
        self._actions_slot.setContentsMargins(0, 0, 0, 0)
        self._actions: QWidget | None = None
        layout.addLayout(self._actions_slot)

        # 6 and 7. Result panel and applications
        bottom = QHBoxLayout()
        bottom.setSpacing(theme.SPACING_PX)
        result = QFrame()
        result.setObjectName("tile")
        result_layout = QVBoxLayout(result)
        result_layout.setContentsMargins(*(theme.SPACING_PX,) * 4)
        result_layout.setSpacing(0)
        self._result_badge = StateBadge()
        self._result_detail = _ElidedLabel()
        self._result_before = _ElidedLabel(dim=True)
        self._result_after = _ElidedLabel(dim=True)
        self._result_badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        first = QHBoxLayout()
        first.setSpacing(2 * theme.SPACING_PX)
        first.addWidget(self._result_badge)
        first.addWidget(self._result_detail, 1)
        result_layout.addLayout(first)
        result_layout.addWidget(self._result_before)
        result_layout.addWidget(self._result_after)
        bottom.addWidget(result, 1)
        self._apps_slot = QHBoxLayout()
        self._apps_slot.setContentsMargins(0, 0, 0, 0)
        self._apps: QWidget | None = None
        bottom.addLayout(self._apps_slot)
        layout.addLayout(bottom)
        layout.addStretch(1)

        self.apply_controls(None, None)

    # Public

    def apply_controls(self, controls: ControlsSnapshot | None, armed: ArmedView | None) -> None:
        """Show a snapshot. `None` shows "not available" and no control."""
        self._controls = controls
        self._armed = armed
        self._close_dialog_if_invalid()

        self._unavailable.setVisible(controls is None)
        self._body.setVisible(controls is not None)
        if controls is None:
            self._rebuild_actions(None)
            self._rebuild_apps(())
            return

        self._show_notice(controls)
        self._show_armed(armed)
        self._show_ground(controls.ground)
        self._rebuild_actions(controls)
        self._update_actions(controls)
        self._show_result(controls.last)
        self._rebuild_apps(controls.launchers)

    # Qt events

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.activeChanged.emit(True)

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        self.activeChanged.emit(False)

    # Display

    def _show_notice(self, controls: ControlsSnapshot) -> None:
        if controls.locked:
            lock = "; ".join(part for part in (controls.lock_text, UNLOCK_TEXT) if part)
            self._lock_badge.set_state("LOCKED", lock)
        self._lock_badge.setVisible(controls.locked)
        shown = ((controls.demo, DEMO_TEXT), (not controls.log_ok, LOG_TEXT))
        notices = [text for on, text in shown if on]
        self._notice.setText("  |  ".join(notices))
        self._notice.setVisible(bool(notices))

    def _show_armed(self, armed: ArmedView | None) -> None:
        if armed is None:
            self._armed_badge.set_state("UNKNOWN", "telemetry is off")
        else:
            age = armed.heartbeat_age_s
            detail = "no heartbeat" if age is None else f"heartbeat {_age_text(age)}"
            self._armed_badge.set_state(armed.state.value, detail)
        self._last_known.setText(last_known_text(armed))

    def _show_ground(self, ground: GroundView | None) -> None:
        if ground is None:
            for tile in self._tiles.values():
                tile.set_value(None)
                tile.set_lines((NOT_READ,))
            return
        state = ground.state
        values = {
            "service": state.service,
            "adapters": _number(state.adapters),
            "mode": _mode_text(state),
            "power": _number(state.power_index),
        }
        age = f"read {_age_text(ground.age_s)}"
        lines = (f"{age}  STALE",) if ground.stale else (age,)
        for key, tile in self._tiles.items():
            tile.set_value(values[key], dim=ground.stale)
            tile.set_lines(lines)

    def _show_result(self, last: ActionResult | None) -> None:
        if last is None:
            self._result_badge.set_state("", "no action yet")
            self._result_detail.show_text("")
            self._result_before.show_text("")
            self._result_after.show_text("")
            return
        title = f"#{last.number} {_ACTION_NAMES[last.action]}"
        if last.index is not None:
            title += f" {last.index}"
        if last.override:
            title += ", override"
        self._result_badge.set_state(last.outcome.value, title)
        self._result_detail.show_text(last.detail)
        self._result_before.show_text(f"before: {_state_text(last.before)}")
        self._result_after.show_text(f"after: {_state_text(last.after)}")

    # Action controls

    def _rebuild_actions(self, controls: ControlsSnapshot | None) -> None:
        structure = _structure(controls)
        if structure == self._structure:
            return
        self._structure = structure
        if self._actions is not None:
            self._actions_slot.removeWidget(self._actions)
            self._actions.hide()
            self._actions.setParent(None)
            self._actions.deleteLater()
            self._actions = None
        self._action_buttons = []
        self._permit_badges = {}
        self._reasons = {}
        self._power_requested = None
        if controls is None or controls.locked:
            return

        self._actions = QWidget()
        grid = QGridLayout(self._actions)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(theme.SPACING_PX)
        grid.setVerticalSpacing(theme.SPACING_PX // 2)
        for row, (action, name, hold_text) in enumerate(LINK_ROWS):
            warning = None
            if action is Action.LINK_STOP:
                warning = _label()
                warning.setStyleSheet(f"color: {theme.ORANGE};")
                warning.setText(STOP_WARNING)
            self._add_row(grid, row, action, name, beside_badge=None, under_reason=warning)
            kind = _kind(action, _decision(controls, action))
            control: TouchButton
            if kind == "hold":
                hold = HoldButton(hold_text, self._hold_ms)
                hold.held.connect(_bind(self._request, action, -1))
                control = hold
            elif kind == "override":
                control = TouchButton(OVERRIDE_BUTTON_TEXT)
                control.clicked.connect(_bind(self._open_override, action))
            else:
                control = TouchButton(hold_text)
                control.setEnabled(False)
            _no_keyboard(control)
            if kind != "blocked":
                self._action_buttons.append(control)
            grid.addWidget(control, row, 1, Qt.AlignmentFlag.AlignLeft)

        power_row = len(LINK_ROWS)
        self._power_requested = _label()
        self._add_row(
            grid,
            power_row,
            Action.SET_POWER,
            POWER_NAME,
            beside_badge=self._power_requested,
            under_reason=None,
        )
        presets = QHBoxLayout()
        presets.setSpacing(theme.SPACING_PX)
        power_kind = _kind(Action.SET_POWER, _decision(controls, Action.SET_POWER))
        for index in controls.power_presets:
            text = f"Hold: index {index}"
            button: TouchButton
            if power_kind == "hold":
                hold = HoldButton(text, self._hold_ms)
                hold.held.connect(_bind(self._request, Action.SET_POWER, index))
                button = hold
            else:
                button = TouchButton(text)
                button.setEnabled(False)
            _no_keyboard(button)
            if power_kind == "hold":
                self._action_buttons.append(button)
            presets.addWidget(button)
        presets.addStretch(1)
        grid.addLayout(presets, power_row, 1)
        grid.setColumnStretch(0, 1)
        self._actions_slot.addWidget(self._actions)

    def _add_row(
        self,
        grid: QGridLayout,
        row: int,
        action: Action,
        name: str,
        *,
        beside_badge: QLabel | None,
        under_reason: QLabel | None,
    ) -> None:
        """Name and permit on one line, the reason on the line below them.

        The name shares the permit's column, so that the longest reason and the widest control
        are the only two widths that add up. The reason is cut with an ellipsis only when even
        that column is too narrow for it, so the row never widens the page.
        """
        title = _label(bold=True)
        title.setText(name)
        badge = StateBadge()
        badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        reason = _ElidedLabel(dim=True)
        self._permit_badges[action] = badge
        self._reasons[action] = reason
        top = QHBoxLayout()
        top.setSpacing(2 * theme.SPACING_PX)
        top.addWidget(title)
        top.addWidget(badge)
        if beside_badge is not None:
            top.addWidget(beside_badge)
        top.addStretch(1)
        cell = QVBoxLayout()
        cell.setSpacing(0)
        cell.addLayout(top)
        cell.addWidget(reason)
        if under_reason is not None:
            cell.addWidget(under_reason)
        grid.addLayout(cell, row, 0)

    def _update_actions(self, controls: ControlsSnapshot) -> None:
        for action, badge in self._permit_badges.items():
            decision = _decision(controls, action)
            badge.set_state(decision.permit.value)
            self._reasons[action].show_text(decision.reason)
        usable = controls.busy is None and controls.log_ok
        for button in self._action_buttons:  # blocked controls stay disabled
            button.setEnabled(usable)
        if self._power_requested is not None:
            last = controls.last
            requested = (
                controls.busy is Action.SET_POWER
                and last is not None
                and last.action is Action.SET_POWER
                and last.index is not None
            )
            text = f"requested: index {last.index}" if requested and last is not None else ""
            self._power_requested.setText(text)
            self._power_requested.setVisible(bool(text))

    def _usable(self, action: Action, permit: Permit) -> bool:
        controls = self._controls
        if controls is None or controls.locked or controls.busy is not None:
            return False
        if not controls.log_ok:
            return False
        return _decision(controls, action).permit is permit

    def _request(self, action: Action, index: int) -> None:
        # The hold finished. Check again: the snapshot may have changed during the hold.
        if self._usable(action, Permit.ALLOWED):
            self.actionRequested.emit(action.value, index, False)

    # Override

    def _open_override(self, action: Action) -> None:
        if action not in _OVERRIDE_ACTIONS or not self._usable(action, Permit.OVERRIDE):
            return
        self._override_action = action
        self._drop_dialog()
        self._dialog = ConfirmHoldDialog(self)
        self._dialog.confirmed.connect(self._on_override_confirmed)
        self._dialog.open_for(
            title=OVERRIDE_TITLE,
            lines=(_ACTION_NAMES[action], last_known_text(self._armed), OVERRIDE_STATE_TEXT),
            statement=OVERRIDE_STATEMENT,
            hold_text=OVERRIDE_HOLD_TEXT,
            hold_ms=self._override_hold_ms,
        )

    def _on_override_confirmed(self) -> None:
        action, self._override_action = self._override_action, None
        if action is not None and self._usable(action, Permit.OVERRIDE):
            self.actionRequested.emit(action.value, -1, True)

    def _close_dialog_if_invalid(self) -> None:
        dialog = self._dialog
        action = self._override_action
        open_ = dialog is not None and dialog.isVisible()
        if open_ and action is not None and self._usable(action, Permit.OVERRIDE):
            return
        # The permit changed, or the dialog was closed: no action from this opening.
        self._override_action = None
        self._drop_dialog()

    def _drop_dialog(self) -> None:
        dialog, self._dialog = self._dialog, None
        if dialog is None:
            return
        dialog.confirmed.disconnect(self._on_override_confirmed)
        if dialog.isVisible():
            dialog.reject()
        dialog.setParent(None)  # no reference is kept, so Python deletes it

    # Applications

    def _rebuild_apps(self, launchers: Sequence[LauncherView]) -> None:
        key = tuple(launchers)
        if key == self._launch_key:
            return
        self._launch_key = key
        if self._apps is not None:
            self._apps_slot.removeWidget(self._apps)
            self._apps.hide()
            self._apps.setParent(None)
            self._apps.deleteLater()
            self._apps = None
        if not launchers:
            return
        self._apps = QWidget()
        column = QHBoxLayout(self._apps)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(theme.SPACING_PX)
        for view in launchers:
            text = view.label if view.available else f"{view.label}: {view.reason}"
            button = TouchButton(text)
            button.setEnabled(view.available)
            button.clicked.connect(_bind_name(self.launchRequested.emit, view.name))
            _no_keyboard(button)
            column.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
        self._apps_slot.addWidget(self._apps)


class _ElidedLabel(QLabel):
    """One line that never widens its parent. Text that does not fit is cut with an ellipsis."""

    def __init__(self, *, dim: bool = False) -> None:
        super().__init__()
        self.full_text = ""
        self.setFont(theme.body_font())
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(theme.lines_height(self.fontMetrics(), 1))
        _set_dim(self, dim)

    def show_text(self, text: str) -> None:
        self.full_text = " ".join(text.split())
        self._elide()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        metrics = self.fontMetrics()
        self.setText(metrics.elidedText(self.full_text, Qt.TextElideMode.ElideRight, self.width()))


# Helpers


def _structure(controls: ControlsSnapshot | None) -> object:
    if controls is None or controls.locked:
        return None
    kinds = tuple(_kind(action, _decision(controls, action)) for action in Action)
    return kinds, controls.power_presets


def _decision(controls: ControlsSnapshot, action: Action) -> Decision:
    decision = controls.permits.get(action.value)
    if decision is None:
        return Decision(Permit.BLOCKED, "no permit")
    return decision


def _kind(action: Action, decision: Decision) -> _Kind:
    if decision.permit is Permit.ALLOWED:
        return "hold"
    if decision.permit is Permit.OVERRIDE and action in _OVERRIDE_ACTIONS:
        return "override"
    return "blocked"


def _bind(slot: Callable[..., None], *args: object) -> Callable[[], None]:
    return lambda: slot(*args)


def _bind_name(slot: Callable[[str], None], name: str) -> Callable[[], None]:
    return lambda: slot(name)


def _number(value: int | None) -> str | None:
    return None if value is None else str(value)


def _mode_text(state: GroundState) -> str | None:
    if state.mode is None and state.channel is None:
        return None
    mode = state.mode if state.mode is not None else theme.NO_VALUE
    channel = str(state.channel) if state.channel is not None else theme.NO_VALUE
    return f"{mode} {channel}"


def _state_text(state: GroundState | None) -> str:
    if state is None:
        return NOT_AVAILABLE

    def show(value: object) -> str:
        return theme.NO_VALUE if value is None else str(value)

    return (
        f"service {show(state.service)}, adapters {show(state.adapters)}, "
        f"mode {show(state.mode)}, channel {show(state.channel)}, index {show(state.power_index)}"
    )


def _age_text(age_s: float) -> str:
    if not math.isfinite(age_s) or age_s < 0:
        return "age unknown"
    if age_s < 10:
        return f"{age_s:.1f} s ago"
    if age_s < 60:
        return f"{int(age_s)} s ago"
    if age_s < 3600:
        return f"{int(age_s // 60)} min ago"
    return f"{int(age_s // 3600)} h ago"


def _label(*, bold: bool = False, dim: bool = False) -> QLabel:
    label = QLabel()
    label.setFont(theme.body_font(bold=bold))
    label.setTextFormat(Qt.TextFormat.PlainText)
    _set_dim(label, dim)
    return label


def _set_dim(label: QLabel, dim: bool) -> None:
    label.setStyleSheet(f"color: {theme.TEXT_DIM if dim else theme.TEXT};")


def _no_keyboard(button: TouchButton) -> None:
    """Keep Enter and Space from working the button."""
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    button.setAutoDefault(False)
