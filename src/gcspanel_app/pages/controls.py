"""Controls page: the interlock banner, the read-back, the ground controls, and the result.

The page reads snapshots and emits signals. It starts no process and opens nothing. Every value it
shows as the state of the system is a value read from the system (rule 4). A requested value is
shown only while its action runs, and it is labeled "requested".

Heights at the minimum window (Ref E.4): banner 80, read-back 60, middle 362, bottom 126. Extra
height goes to the middle row. No hold or override button lies in the lowest 82 px, where the
marker sheet of the shell can cover the page.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QHideEvent, QShowEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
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
from gcspanel_app.widgets import ConfirmHoldDialog, HoldButton, Pager, StateBadge, TouchButton
from gcspanel_app.widgets.banner import Banner
from gcspanel_app.widgets.buttons import Tone, no_keyboard
from gcspanel_app.widgets.labels import ElidedLabel, age_text, text_label
from gcspanel_app.widgets.panel import Panel, ValueCell

NOT_AVAILABLE = "not available"
DEMO_TEXT = "DEMO: nothing is changed"
LOG_TEXT = "action log cannot be written: actions are refused"
UNLOCK_TEXT = "unlocked by the M5 stage 3 validation"
STOP_WARNING = "Can trigger the vehicle's failsafe"
OVERRIDE_TITLE = "RECOVERY OVERRIDE"
OVERRIDE_STATE_TEXT = "The telemetry link is down. The vehicle state is not known."
OVERRIDE_STATEMENT = "VEHICLE IS DISARMED, PROPS CLEAR"
OVERRIDE_HOLD_TEXT = "HOLD TO OVERRIDE"
OVERRIDE_BUTTON_TEXT = "OVERRIDE..."
NOT_READ = "not read yet"
NO_ACTION_TEXT = "No action in this session."
POWER_NOTE = "A driver index. Applied now, not saved."
STALE_TEXT = "STALE"

BANNER_LINES = 3
READ_BACK_PX = 60
BOTTOM_PX = 126
POWER_COLUMNS = 2
POWER_MAX_UNPAGED = 4  # at most this many presets without a pager
POWER_PER_PAGE = 2  # with a pager
LAUNCHER_MIN_PX = 160

# The four link controls, in display order: action, card name, hold text.
LINK_ROWS: tuple[tuple[Action, str, str], ...] = (
    (Action.LINK_START, "START LINK", "HOLD TO START LINK"),
    (Action.LINK_RESTART, "RESTART LINK", "HOLD TO RESTART LINK"),
    (Action.RELOAD_DRIVER, "RELOAD DRIVER", "HOLD TO RELOAD DRIVER"),
    (Action.LINK_STOP, "STOP LINK", "HOLD TO STOP LINK"),
)
POWER_NAME = "TRANSMIT POWER"
_ACTION_NAMES: dict[Action, str] = {
    **{action: name for action, name, _hold in LINK_ROWS},
    Action.SET_POWER: "SET TX POWER INDEX",
}
# The names that start a reason line of the banner, in the order of the cards.
_SHORT_NAMES: dict[Action, str] = {
    Action.LINK_START: "START",
    Action.LINK_RESTART: "RESTART",
    Action.RELOAD_DRIVER: "RELOAD",
    Action.LINK_STOP: "STOP",
    Action.SET_POWER: "SET POWER",
}
# The override is offered only for these actions, and only while their permit is OVERRIDE ONLY.
_OVERRIDE_ACTIONS = frozenset({Action.LINK_START, Action.LINK_RESTART, Action.RELOAD_DRIVER})

type _Kind = str  # "hold", "override", "blocked"


def preset_text(index: int) -> str:
    return f"HOLD TO SET INDEX {index}"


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
        self._power_cell: ValueCell | None = None
        self._power_note: ElidedLabel | None = None
        self._preset_buttons: list[TouchButton] = []
        self._power_pager: Pager | None = None
        self._power_page = 0
        # Made for one opening and dropped after it closes, so that no hold button of the dialog
        # stays in the page while no override is offered.
        self._dialog: ConfirmHoldDialog | None = None

        self._unavailable = text_label(NOT_AVAILABLE)
        self._unavailable.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._body = QWidget()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._unavailable)
        outer.addWidget(self._body)

        layout = QVBoxLayout(self._body)
        layout.setContentsMargins(*(theme.SPACING_PX,) * 4)
        layout.setSpacing(theme.SPACING_PX)

        # Banner: the armed state, the reasons, the last known state, demo, and the log alarm.
        self._banner = Banner()
        layout.addWidget(self._banner)

        # Read-back
        read_back = QFrame()
        read_back.setObjectName("tile")
        read_back.setFixedHeight(READ_BACK_PX)
        row = QHBoxLayout(read_back)
        row.setContentsMargins(12, 6, 12, 6)
        row.setSpacing(2 * theme.SPACING_PX)
        self._cells = {
            "service": ValueCell("SERVICE", value_font=theme.title_font()),
            "adapters": ValueCell("ADAPTERS", value_font=theme.title_font()),
            "mode": ValueCell("MODE", value_font=theme.title_font()),
            "channel": ValueCell("CHANNEL", value_font=theme.title_font()),
            "age": ValueCell("READ BACK", value_font=theme.title_font()),
        }
        for cell in self._cells.values():
            row.addWidget(cell, 1)
        layout.addWidget(read_back)

        # Middle: the locked notice, or panels 01 and 02, rebuilt when their structure changes.
        self._locked = QWidget()
        locked = QVBoxLayout(self._locked)
        locked.setContentsMargins(12, 12, 12, 12)
        locked.setSpacing(theme.SPACING_PX)
        self._lock_badge = StateBadge()
        self._lock_badge.set_state("LOCKED")
        self._lock_text = ElidedLabel()
        locked.addWidget(self._lock_badge)
        locked.addWidget(self._lock_text)
        locked.addWidget(text_label(UNLOCK_TEXT, dim=True))
        locked.addStretch(1)
        self._middle = QVBoxLayout()
        self._middle.setContentsMargins(0, 0, 0, 0)
        self._middle.addWidget(self._locked)
        self._actions: QWidget | None = None
        layout.addLayout(self._middle, 1)

        # Bottom: 03 LAST ACTION and 04 APPLICATIONS
        bottom = QWidget()
        bottom.setFixedHeight(BOTTOM_PX)
        bottom_row = QHBoxLayout(bottom)
        bottom_row.setContentsMargins(0, 0, 0, 0)
        bottom_row.setSpacing(theme.SPACING_PX)
        result = Panel(3, "LAST ACTION")
        result.body.setContentsMargins(12, 6, 12, 6)
        result.body.setSpacing(2)
        self._result_badge = StateBadge()
        self._result_badge.set_small(True)
        self._result_badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self._result_detail = ElidedLabel(font=theme.small_font())
        self._result_before = ElidedLabel(dim=True, font=theme.small_font())
        self._result_after = ElidedLabel(dim=True, font=theme.small_font())
        first = QHBoxLayout()
        first.setSpacing(2 * theme.SPACING_PX)
        first.addWidget(self._result_badge)
        first.addWidget(self._result_detail, 1)
        result.body.addLayout(first)
        result.body.addWidget(self._result_before)
        result.body.addWidget(self._result_after)
        result.body.addStretch(1)
        bottom_row.addWidget(result, 1)
        self._apps_slot = QHBoxLayout()
        self._apps_slot.setContentsMargins(0, 0, 0, 0)
        self._apps: QWidget | None = None
        bottom_row.addLayout(self._apps_slot)
        layout.addWidget(bottom)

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

        self._show_banner(controls, armed)
        self._rebuild_actions(controls)
        self._show_ground(controls.ground)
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

    def _show_banner(self, controls: ControlsSnapshot, armed: ArmedView | None) -> None:
        state = "UNKNOWN" if armed is None else armed.state.value
        alarm = "" if controls.log_ok else LOG_TEXT
        lines = banner_lines(controls, last_known_text(armed), alarm=bool(alarm))
        notice = DEMO_TEXT if controls.demo else ""
        self._banner.show_state(state, lines, notice=notice, alarm=alarm)
        self._locked.setVisible(controls.locked)
        self._lock_text.show_text(controls.lock_text)
        self._lock_text.setVisible(bool(controls.lock_text))

    def _show_ground(self, ground: GroundView | None) -> None:
        cells = self._cells
        if ground is None:
            for key in ("service", "adapters", "mode", "channel"):
                cells[key].set_value(None)
            cells["age"].set_value(NOT_READ, dim=True)
            if self._power_cell is not None:
                self._power_cell.set_value(None)
            return
        state = ground.state
        stale = ground.stale
        values = {
            "service": state.service,
            "adapters": _number(state.adapters),
            "mode": state.mode,
            "channel": _number(state.channel),
        }
        for key, value in values.items():
            cells[key].set_value(value, dim=stale)
        age = age_text(ground.age_s)
        cells["age"].set_value(f"{STALE_TEXT} {age}" if stale else age, dim=stale)
        if self._power_cell is not None:
            self._power_cell.set_value(_number(state.power_index), dim=stale)

    def _show_result(self, last: ActionResult | None) -> None:
        if last is None:
            self._result_badge.set_state("")
            self._result_badge.setVisible(False)
            self._result_detail.show_text(NO_ACTION_TEXT)
            self._result_before.show_text("")
            self._result_after.show_text("")
            return
        title = f"#{last.number} {_ACTION_NAMES[last.action]}"
        if last.index is not None:
            title += f" {last.index}"
        if last.override:
            title += ", OVERRIDE"
        self._result_badge.setVisible(True)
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
            self._middle.removeWidget(self._actions)
            self._actions.hide()
            self._actions.setParent(None)
            self._actions.deleteLater()
            self._actions = None
        self._action_buttons = []
        self._permit_badges = {}
        self._power_cell = None
        self._power_note = None
        self._preset_buttons = []
        self._power_pager = None
        if controls is None or controls.locked:
            return

        self._actions = QWidget()
        row = QHBoxLayout(self._actions)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.SPACING_PX)
        # 3 : 2, so that the Stop note fits its card and two preset buttons fit side by side.
        row.addWidget(self._link_panel(controls), 3)
        row.addWidget(self._power_panel(controls), 2)
        self._middle.addWidget(self._actions)

    def _link_panel(self, controls: ControlsSnapshot) -> Panel:
        panel = Panel(1, "LINK SERVICE")
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(theme.SPACING_PX)
        for position, (action, name, hold_text) in enumerate(LINK_ROWS):
            stop = action is Action.LINK_STOP
            tone: Tone = "caution" if stop else "normal"
            kind = _kind(action, _decision(controls, action))
            control: TouchButton
            if kind == "hold":
                hold = HoldButton(hold_text, self._hold_ms, tone=tone)
                hold.held.connect(_bind(self._request, action, -1))
                control = hold
            elif kind == "override":
                control = TouchButton(OVERRIDE_BUTTON_TEXT, tone="mark")
                control.setMinimumHeight(theme.HOLD_PX)
                control.clicked.connect(_bind(self._open_override, action))
            else:
                control = TouchButton(hold_text, tone=tone)
                control.setMinimumHeight(theme.HOLD_PX)
                control.setEnabled(False)
            no_keyboard(control)
            if kind != "blocked":
                self._action_buttons.append(control)
            card = self._card(action, name, STOP_WARNING if stop else "", control)
            grid.addWidget(card, position // 2, position % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        panel.body.addLayout(grid)
        panel.body.addStretch(1)
        return panel

    def _card(self, action: Action, name: str, note: str, control: TouchButton) -> QFrame:
        """Name and permit, a line for a note, and the control across the full width."""
        card = QFrame()
        card.setObjectName("card")
        card.setStyleSheet(
            f"QFrame#card {{ border: 1px solid {theme.DIVIDER};"
            f" border-radius: {theme.RADIUS_PX}px; }}"
        )
        layout = QVBoxLayout(card)
        layout.setContentsMargins(*(theme.SPACING_PX,) * 4)
        layout.setSpacing(theme.SPACING_PX // 2)
        badge = StateBadge()
        badge.set_small(True)
        badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self._permit_badges[action] = badge
        top = QHBoxLayout()
        top.setSpacing(theme.SPACING_PX)
        top.addWidget(text_label(name, font=theme.label_font(bold=True)))
        top.addStretch(1)
        top.addWidget(badge)
        layout.addLayout(top)
        note_label = ElidedLabel(font=theme.small_font())
        note_label.set_color(theme.ORANGE if note else theme.TEXT_DIM)
        note_label.show_text(note)
        layout.addWidget(note_label)
        control.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(control)
        return card

    def _power_panel(self, controls: ControlsSnapshot) -> Panel:
        panel = Panel(2, POWER_NAME)
        badge = StateBadge()
        badge.set_small(True)
        self._permit_badges[Action.SET_POWER] = badge
        panel.add_header_widget(badge)
        self._power_cell = ValueCell("INDEX READ BACK")
        panel.body.addWidget(self._power_cell)
        self._power_note = ElidedLabel(dim=True, font=theme.small_font())
        panel.body.addWidget(self._power_note)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(theme.SPACING_PX)
        power_kind = _kind(Action.SET_POWER, _decision(controls, Action.SET_POWER))
        presets = controls.power_presets
        paged = len(presets) > POWER_MAX_UNPAGED
        per_page = POWER_PER_PAGE if paged else POWER_MAX_UNPAGED
        for position, index in enumerate(presets):
            text = preset_text(index)
            button: TouchButton
            if power_kind == "hold":
                hold = HoldButton(text, self._hold_ms)
                hold.held.connect(_bind(self._request, Action.SET_POWER, index))
                button = hold
                self._action_buttons.append(button)
            else:
                button = TouchButton(text)
                button.setMinimumHeight(theme.HOLD_PX)
                button.setEnabled(False)
            no_keyboard(button)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            slot = position % per_page
            grid.addWidget(button, slot // POWER_COLUMNS, slot % POWER_COLUMNS)
            self._preset_buttons.append(button)
        for column in range(POWER_COLUMNS):
            grid.setColumnStretch(column, 1)
        panel.body.addLayout(grid)
        panel.body.addStretch(1)
        if paged:
            pager = Pager()
            pages = -(-len(presets) // POWER_PER_PAGE)
            pager.set_page_count(pages)
            pager.set_page(min(self._power_page, pages - 1))
            pager.pageChanged.connect(self._show_power_page)
            pager_row = QHBoxLayout()
            pager_row.addStretch(1)
            pager_row.addWidget(pager)
            panel.body.addLayout(pager_row)
            self._power_pager = pager
        self._show_power_page(self._power_pager.page() if self._power_pager else 0)
        return panel

    def _show_power_page(self, page: int) -> None:
        paged = self._power_pager is not None
        self._power_page = page if paged else 0
        for position, button in enumerate(self._preset_buttons):
            on_page = not paged or position // POWER_PER_PAGE == page
            button.setVisible(on_page)

    def _update_actions(self, controls: ControlsSnapshot) -> None:
        for action, badge in self._permit_badges.items():
            badge.set_state(_decision(controls, action).permit.value)
        usable = controls.busy is None and controls.log_ok
        for button in self._action_buttons:  # blocked controls stay disabled
            button.setEnabled(usable)
        if self._power_note is not None:
            last = controls.last
            requested = (
                controls.busy is Action.SET_POWER
                and last is not None
                and last.action is Action.SET_POWER
                and last.index is not None
            )
            if requested and last is not None:
                self._power_note.show_text(f"requested: index {last.index}")
                self._power_note.set_color(theme.TEXT)
            else:
                self._power_note.show_text(POWER_NOTE)
                self._power_note.set_color(theme.TEXT_DIM)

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
        panel = Panel(4, "APPLICATIONS")
        panel.body.setContentsMargins(12, 4, 12, 4)
        row = QHBoxLayout()
        row.setSpacing(theme.SPACING_PX)
        for view in launchers:
            column = QVBoxLayout()
            column.setSpacing(2)
            button = TouchButton(view.label)
            button.setMinimumWidth(LAUNCHER_MIN_PX)
            button.setEnabled(view.available)
            button.clicked.connect(_bind_name(self.launchRequested.emit, view.name))
            no_keyboard(button)
            reason = ElidedLabel(dim=True, font=theme.small_font())
            reason.show_text("" if view.available else view.reason)
            column.addWidget(button)
            column.addWidget(reason)
            column.addStretch(1)
            row.addLayout(column)
        panel.body.addLayout(row)
        self._apps = panel
        self._apps_slot.addWidget(panel)


# Helpers


def banner_lines(controls: ControlsSnapshot, last_known: str, *, alarm: bool) -> list[str]:
    """The reason lines and the last known state, in at most three banner lines.

    When every action has the same reason, one line gives it. Otherwise each distinct reason has
    a line that starts with the actions it holds for. An alarm replaces the first line of the
    banner, so with an alarm the lines start with an empty one and no reason is hidden. When the
    lines do not fit, the last known state joins the last line.
    """
    groups: dict[str, list[str]] = {}
    for action in (*(action for action, _name, _hold in LINK_ROWS), Action.SET_POWER):
        groups.setdefault(_decision(controls, action).reason, []).append(_SHORT_NAMES[action])
    if len(groups) == 1:
        reasons = list(groups)
    else:
        reasons = [f"{', '.join(names)}: {reason}" for reason, names in groups.items()]
    lines = ([""] if alarm else []) + reasons
    room = BANNER_LINES - len(lines)
    if room >= 1:
        return [*lines, last_known]
    kept = lines[: BANNER_LINES - 1]
    rest = [*lines[BANNER_LINES - 1 :], last_known]
    return [*kept, "; ".join(rest)]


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


def _state_text(state: GroundState | None) -> str:
    if state is None:
        return NOT_AVAILABLE

    def show(value: object) -> str:
        return theme.NO_VALUE if value is None else str(value)

    return (
        f"service {show(state.service)}, adapters {show(state.adapters)}, "
        f"mode {show(state.mode)}, channel {show(state.channel)}, index {show(state.power_index)}"
    )
