"""Bench page: the air unit connection, its file values, the fixed changes, and the last operation.

The page reads snapshots and emits signals. It starts no process and opens nothing. Every value it
shows as the state of the air unit is a value read from its files (rule 4). A requested value is
shown only while its operation runs, and it is labeled "requested". No address, host name, key
path, or file path is ever shown.

Layout (Ref E.5 of the ui-signal plan): the banner with the gate, then 01 AIR UNIT beside
02 CHANGE SETTINGS, then 03 LAST OPERATION. The lowest part of the page holds no button, so the
marker sheet of the shell never covers a change, restore, or read button.
"""

from __future__ import annotations

import math
from collections.abc import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QHideEvent, QShowEvent
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gcspanel.airunit.types import (
    AirFiles,
    BenchOp,
    BenchResult,
    BenchSnapshot,
    Connection,
)
from gcspanel.config import Config
from gcspanel.control.interlock import last_known_text
from gcspanel.control.types import Permit
from gcspanel.mavlink.types import ArmedView
from gcspanel_app import theme
from gcspanel_app.widgets import ConfirmHoldDialog, Pager, StateBadge, TouchButton
from gcspanel_app.widgets.banner import Banner
from gcspanel_app.widgets.buttons import no_keyboard
from gcspanel_app.widgets.labels import ElidedLabel, age_text, set_dim, text_label
from gcspanel_app.widgets.panel import KeyValueRows, Panel

NOT_AVAILABLE = "not available"
DEMO_TEXT = "DEMO: simulated, nothing changed"
LOG_TEXT = "action log cannot be written: actions are refused"
UNLOCK_TEXT = "unlocked by the M5 stage 4 validation"
NOT_CONFIGURED_LINES = (
    "Air unit is not configured.",
    "Set the address, the key file, and the host key file in local configuration.",
)
NOT_CONFIGURED_TEXT = " ".join(NOT_CONFIGURED_LINES)
PROPS_TEXT = "TAP: PROPELLERS ARE OFF"
PROPS_ON_TEXT = "CONFIRMED: PROPELLERS ARE OFF"
READ_TEXT = "READ"
RESTORE_TEXT = "Restore backup"  # the first line of the restore dialog
RESTORE_BUTTON_TEXT = "RESTORE..."
POWER_NAME = "Air TX power index"  # dialog text
CHANNEL_NAME = "Channel"  # dialog text
POWER_ROW = "TX POWER INDEX"
CHANNEL_ROW = "CHANNEL"
RESTORE_ROW = "RESTORE BACKUP"
NO_POWER_TEXT = "no power value is allowlisted"
NOT_READ = "not read yet"
NO_OPERATION_TEXT = "No operation in this session."
DIALOG_TITLE = "Change air unit setting"
RESTART_TEXT = "The air unit restarts. Video and telemetry stop for about 20 s."
HOLD_TEXT = "HOLD TO APPLY"

REASON_PROPS = "confirm that the propellers are off"
REASON_BUSY = "an operation is running"
REASON_NOT_CONFIGURED = "the air unit is not configured"
REASON_NO_BACKUP = "there is no panel backup"

_OP_NAMES: dict[BenchOp, str] = {
    BenchOp.READ: "Read files",
    BenchOp.SET_POWER: "Set air TX power index",
    BenchOp.SET_CHANNEL: "Set channel",
    BenchOp.RESTORE: "Restore backup",
}
_STEP_COLUMNS = 3
_MAX_BUTTONS = 5  # change buttons in a row without a pager
_PER_PAGE = 3  # change buttons per page of a paged row
_MAX_STEPS = 9
_MAX_ROWS = 7  # rows of panel 01: display keys, the hidden count, and the backup
_MAX_KEYS = _MAX_ROWS - 2

# Ref E.5 heights at the minimum window, and the width of panel 01.
_MIDDLE_PX = 386
_BOTTOM_PX = 178
_AIR_UNIT_PX = 500
_LINE_PX = 34  # the line of a change row that shows the value read
_BOTTOM_PADDING_PX = 8


class BenchPage(QWidget):
    """Shows the last bench snapshot it was given."""

    readRequested = Signal()
    changeRequested = Signal(str, int)  # BenchOp value, value
    restoreRequested = Signal()
    propsToggled = Signal(bool)
    activeChanged = Signal(bool)

    def __init__(self, cfg: Config) -> None:
        super().__init__()
        self._hold_ms = cfg.controls.override_hold_ms
        self._bench: BenchSnapshot | None = None
        self._armed: ArmedView | None = None
        self._structure: object = None
        # What the open dialog asks for: (op, value) for a change, (RESTORE, -1) for a restore.
        self._pending: tuple[BenchOp, int] | None = None
        # The values the open dialog shows. A snapshot with other values closes it.
        self._shown: tuple[object, ...] | None = None
        # Made for one opening and dropped after it closes.
        self._dialog: ConfirmHoldDialog | None = None
        self._props_button: TouchButton | None = None
        self._read_button: TouchButton | None = None
        self._restore_button: TouchButton | None = None
        self._change_buttons: list[TouchButton] = []
        self._restore_reason: ElidedLabel | None = None
        self._power_read: QLabel | None = None
        self._channel_read: QLabel | None = None

        self._unavailable = text_label(NOT_AVAILABLE)
        self._unavailable.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._body = QWidget()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._unavailable)
        outer.addWidget(self._body)

        layout = QVBoxLayout(self._body)
        margin = theme.SPACING_PX
        layout.setContentsMargins(margin, margin, margin, margin)
        layout.setSpacing(theme.SPACING_PX)

        # Banner: the gate, its reasons, why changes or reading are disabled, and the notices.
        self._banner = Banner()
        self._gate_badge = self._banner.badge
        layout.addWidget(self._banner)

        # Middle row: 01 AIR UNIT and 02 CHANGE SETTINGS. Extra height goes here.
        middle = QHBoxLayout()
        middle.setSpacing(theme.SPACING_PX)
        layout.addLayout(middle, 1)

        air = Panel(1, "AIR UNIT")
        air.setFixedWidth(_AIR_UNIT_PX)
        air.setMinimumHeight(_MIDDLE_PX)
        self._connection_badge = StateBadge()
        self._connection_badge.set_small(True)
        air.add_header_widget(self._connection_badge)
        self._values = KeyValueRows(_MAX_ROWS, row_px=_LINE_PX)
        air.body.addWidget(self._values)
        air.body.addStretch(1)
        age_row = QHBoxLayout()
        age_row.setSpacing(theme.SPACING_PX)
        self._values_info = ElidedLabel(dim=True)
        age_row.addWidget(self._values_info, 1, Qt.AlignmentFlag.AlignVCenter)
        self._read_slot = QHBoxLayout()
        self._read_slot.setContentsMargins(0, 0, 0, 0)
        age_row.addLayout(self._read_slot)
        air.body.addLayout(age_row)
        middle.addWidget(air)

        change = Panel(2, "CHANGE SETTINGS")
        change.setMinimumHeight(_MIDDLE_PX)
        self._locked_box = QWidget()
        locked = QVBoxLayout(self._locked_box)
        locked.setContentsMargins(0, 0, 0, 0)
        locked.setSpacing(theme.SPACING_PX)
        self._lock_badge = StateBadge()
        self._lock_badge.set_state("LOCKED")
        self._lock_text = ElidedLabel()
        self._unlock_text = ElidedLabel(dim=True)
        self._unlock_text.show_text(UNLOCK_TEXT)
        for widget in (self._lock_badge, self._lock_text, self._unlock_text):
            locked.addWidget(widget)
        locked.addStretch(1)
        change.body.addWidget(self._locked_box)
        # The toggle, the change rows, and restore: rebuilt when their structure changes.
        self._actions_slot = QVBoxLayout()
        self._actions_slot.setContentsMargins(0, 0, 0, 0)
        self._actions: QWidget | None = None
        change.body.addLayout(self._actions_slot, 1)
        middle.addWidget(change, 1)

        # 03 LAST OPERATION: the first line, then the steps in three columns, and at the right
        # the file value over the ground note.
        operation = Panel(3, "LAST OPERATION", padding=_BOTTOM_PADDING_PX)
        operation.setFixedHeight(_BOTTOM_PX)
        operation.body.setSpacing(theme.SPACING_PX // 2)
        self._result_badge = StateBadge()
        self._result_badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self._result_detail = ElidedLabel()
        first = QHBoxLayout()
        first.setSpacing(2 * theme.SPACING_PX)
        first.addWidget(self._result_badge)
        first.addWidget(self._result_detail, 1)
        operation.body.addLayout(first)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(2 * theme.SPACING_PX)
        grid.setVerticalSpacing(theme.SPACING_PX // 2)
        self._steps: list[ElidedLabel] = []
        for index in range(_MAX_STEPS):
            step = ElidedLabel(dim=True, font=theme.label_font())
            step.hide()
            self._steps.append(step)
            grid.addWidget(step, index // _STEP_COLUMNS, index % _STEP_COLUMNS)
        self._result_file = ElidedLabel()
        self._result_ground = ElidedLabel(dim=True)
        grid.addWidget(self._result_file, 0, _STEP_COLUMNS)
        grid.addWidget(self._result_ground, 1, _STEP_COLUMNS)
        for column in range(_STEP_COLUMNS):
            grid.setColumnStretch(column, 2)
        grid.setColumnStretch(_STEP_COLUMNS, 3)
        operation.body.addLayout(grid)
        operation.body.addStretch(1)
        layout.addWidget(operation)

        self.apply_bench(None, None)

    # Public

    def apply_bench(self, bench: BenchSnapshot | None, armed: ArmedView | None) -> None:
        """Show a snapshot. `None` shows "not available" and no control."""
        self._bench = bench
        self._armed = armed
        self._close_dialog_if_invalid()

        self._unavailable.setVisible(bench is None)
        self._body.setVisible(bench is not None)
        self._rebuild_controls(bench)
        if bench is None:
            return

        self._show_lock(bench)
        self._show_state(bench, armed)
        self._show_files(bench)
        self._update_controls(bench)
        self._show_result(bench.last)

    # Qt events

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.activeChanged.emit(True)

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        self.activeChanged.emit(False)

    # Display

    def _show_lock(self, bench: BenchSnapshot) -> None:
        self._locked_box.setVisible(bench.locked)
        self._lock_text.show_text(bench.lock_text)
        self._lock_text.setVisible(bool(bench.lock_text))

    def _show_state(self, bench: BenchSnapshot, armed: ArmedView | None) -> None:
        age = bench.connection_age_s
        detail = "not checked yet" if age is None else f"checked {age_text(age)}"
        self._connection_badge.set_state(bench.connection.value, detail)
        self._banner.show_state(
            bench.gate.permit.value,
            _banner_lines(bench, armed),
            notice=DEMO_TEXT if bench.demo else "",
            alarm="" if bench.log_ok else LOG_TEXT,
        )

    def _show_files(self, bench: BenchSnapshot) -> None:
        files = bench.files
        dim = bench.files_stale
        if files is None:
            self._values.set_rows((("values", NOT_READ), ("panel backup", NOT_READ)), dim=True)
            self._values_info.show_text("")
        else:
            self._values.set_rows(_value_rows(files), dim=dim)
            info: list[str] = []
            if dim:
                info.append("STALE")
            if bench.files_age_s is not None:
                info.append(f"read {age_text(bench.files_age_s)}")
            self._values_info.show_text("  ".join(info))
        read_values = (
            (self._power_read, None if files is None else files.power_index),
            (self._channel_read, None if files is None else files.channel),
        )
        for read_label, value in read_values:
            if read_label is None:
                continue
            read_label.setText(_number(value))
            set_dim(read_label, dim or value is None)

    def _show_result(self, last: BenchResult | None) -> None:
        if last is None:
            self._result_badge.set_state("")
            self._result_badge.hide()
            self._result_detail.show_text(NO_OPERATION_TEXT)
            set_dim(self._result_detail, True)
            for step_label in self._steps:
                step_label.hide()
            for label in (self._result_file, self._result_ground):
                label.show_text("")
                label.hide()
            return
        title = f"#{last.number} {_OP_NAMES[last.op]}"
        if last.value is not None:
            title += f" {last.value}"
        self._result_badge.set_state(last.outcome.value, title)
        self._result_badge.show()
        self._result_detail.show_text(last.detail)
        set_dim(self._result_detail, False)
        for index, label in enumerate(self._steps):
            if index < len(last.steps):
                step = last.steps[index]
                text = f"{step.name}: {step.state}"
                if step.detail:
                    text += f" ({step.detail})"
                label.show_text(text)
                label.show()
            else:
                label.hide()
        self._result_file.show_text(f"file value: {_number(last.file_value)}")
        self._result_ground.show_text(f"ground: {last.ground_note or theme.NO_VALUE}")
        for label in (self._result_file, self._result_ground):
            label.show()

    # Controls

    def _rebuild_controls(self, bench: BenchSnapshot | None) -> None:
        structure = _structure(bench)
        if structure == self._structure:
            return
        self._structure = structure
        for slot, widget in (
            (self._read_slot, self._read_button),
            (self._actions_slot, self._actions),
        ):
            if widget is not None:
                slot.removeWidget(widget)
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self._props_button = None
        self._read_button = None
        self._restore_button = None
        self._actions = None
        self._change_buttons = []
        self._restore_reason = None
        self._power_read = None
        self._channel_read = None
        if bench is None or bench.locked:
            return

        read = TouchButton(READ_TEXT)
        read.clicked.connect(self._on_read)
        no_keyboard(read)
        self._read_button = read
        self._read_slot.addWidget(read, 0, Qt.AlignmentFlag.AlignVCenter)

        self._actions = QWidget()
        column = QVBoxLayout(self._actions)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(theme.SPACING_PX)

        props = TouchButton(PROPS_ON_TEXT)  # the longer text first, so the width never changes
        props.setText(PROPS_TEXT)
        props.setCheckable(True)
        props.toggled.connect(_bind_props_text(props))
        props.clicked.connect(self._on_props_clicked)
        no_keyboard(props)
        self._props_button = props
        props_row = QHBoxLayout()
        props_row.addWidget(props)
        props_row.addStretch(1)
        column.addLayout(props_row)

        rows = (
            (CHANNEL_ROW, BenchOp.SET_CHANNEL, bench.channel_allowlist),
            (POWER_ROW, BenchOp.SET_POWER, bench.power_allowlist),
        )
        for name, op, allowlist in rows:
            row = QVBoxLayout()
            row.setSpacing(0)
            line = QWidget()
            line.setFixedHeight(_LINE_PX)
            line_layout = QHBoxLayout(line)
            line_layout.setContentsMargins(0, 0, 0, 0)
            line_layout.setSpacing(2 * theme.SPACING_PX)
            line_layout.addWidget(text_label(name, dim=True, font=theme.label_font(bold=True)))
            read_value = text_label(bold=True)
            line_layout.addWidget(read_value)
            line_layout.addStretch(1)
            row.addWidget(line)
            if op is BenchOp.SET_POWER:
                self._power_read = read_value
            else:
                self._channel_read = read_value
            buttons = QHBoxLayout()
            buttons.setSpacing(theme.SPACING_PX)
            if not allowlist:
                empty = text_label(NO_POWER_TEXT, dim=True)
                empty.setMinimumHeight(theme.TOUCH_PX)
                buttons.addWidget(empty)
            row_buttons: list[TouchButton] = []
            for value in allowlist:
                button = TouchButton(f"TO {value}...")
                button.clicked.connect(_bind(self._open_change, op, value))
                no_keyboard(button)
                self._change_buttons.append(button)
                row_buttons.append(button)
                buttons.addWidget(button)
            buttons.addStretch(1)
            if len(row_buttons) > _MAX_BUTTONS:
                # No scrolling and no wrapping: a long allowlist is shown in pages.
                pager = Pager()
                pager.set_page_count(math.ceil(len(row_buttons) / _PER_PAGE))
                pager.pageChanged.connect(_bind_page(_show_page, row_buttons))
                _show_page(row_buttons, 0)
                buttons.addWidget(pager)
            row.addLayout(buttons)
            column.addLayout(row)

        restore = TouchButton(RESTORE_BUTTON_TEXT)
        restore.clicked.connect(self._open_restore)
        no_keyboard(restore)
        self._restore_button = restore
        self._restore_reason = ElidedLabel(dim=True)
        restore_row = QHBoxLayout()
        restore_row.setSpacing(2 * theme.SPACING_PX)
        restore_row.addWidget(text_label(RESTORE_ROW, dim=True, font=theme.label_font(bold=True)))
        restore_row.addWidget(restore)
        restore_row.addWidget(self._restore_reason, 1)
        column.addLayout(restore_row)
        column.addStretch(1)
        self._actions_slot.addWidget(self._actions)

    def _update_controls(self, bench: BenchSnapshot) -> None:
        if self._props_button is not None:
            self._props_button.setChecked(bench.props_off)
            self._props_button.setEnabled(bench.gate.permit is not Permit.BLOCKED)
        change = _change_block(bench)
        for button in self._change_buttons:
            button.setEnabled(change is None)
        restore = _restore_block(bench)
        if self._restore_button is not None:
            self._restore_button.setEnabled(restore is None)
        if self._restore_reason is not None:
            self._restore_reason.show_text(restore or "")
        read = _read_block(bench)
        if self._read_button is not None:
            self._read_button.setEnabled(read is None)
        self._show_requested(bench)

    def _show_requested(self, bench: BenchSnapshot) -> None:
        last = bench.last
        for op, label in (
            (BenchOp.SET_POWER, self._power_read),
            (BenchOp.SET_CHANNEL, self._channel_read),
        ):
            if label is None:
                continue
            running = bench.busy is op and last is not None and last.op is op
            if running and last is not None and last.value is not None:
                label.setText(f"{label.text()}  requested: {last.value}")

    def _on_props_clicked(self, checked: bool) -> None:
        # Show the state from the snapshot, not the press.
        bench = self._bench
        if self._props_button is not None:
            self._props_button.setChecked(bench is not None and bench.props_off)
        if bench is not None and not bench.locked and bench.gate.permit is not Permit.BLOCKED:
            self.propsToggled.emit(checked)

    def _on_read(self) -> None:
        bench = self._bench
        if bench is not None and not bench.locked and _read_block(bench) is None:
            self.readRequested.emit()

    # Dialog

    def _usable(self, pending: tuple[BenchOp, int]) -> bool:
        bench = self._bench
        if bench is None or bench.locked:
            return False
        op, value = pending
        if op is BenchOp.RESTORE:
            return _restore_block(bench) is None
        allowlist = bench.power_allowlist if op is BenchOp.SET_POWER else bench.channel_allowlist
        return _change_block(bench) is None and value in allowlist

    def _still_valid(self, pending: tuple[BenchOp, int]) -> bool:
        """Usable, and the snapshot still has the values that the dialog shows."""
        bench = self._bench
        if bench is None or not self._usable(pending):
            return False
        return self._shown is not None and _shown_values(bench, pending[0]) == self._shown

    def _open_change(self, op: BenchOp, value: int) -> None:
        bench = self._bench
        if bench is None or not self._usable((op, value)):
            return
        files = bench.files
        if op is BenchOp.SET_POWER:
            name, read = POWER_NAME, None if files is None else files.power_index
        else:
            name, read = CHANNEL_NAME, None if files is None else files.channel
        lines = (name, f"value read: {_number(read)}", f"new value: {value}", RESTART_TEXT)
        self._open_dialog((op, value), lines)

    def _open_restore(self) -> None:
        bench = self._bench
        pending = (BenchOp.RESTORE, -1)
        if bench is None or bench.files is None or not self._usable(pending):
            return
        files = bench.files
        lines = (
            RESTORE_TEXT,
            f"{CHANNEL_NAME}: value read {_number(files.channel)}, "
            f"backup {_number(files.backup_channel)}",
            f"{POWER_NAME}: value read {_number(files.power_index)}, "
            f"backup {_number(files.backup_power_index)}",
            RESTART_TEXT,
        )
        self._open_dialog(pending, lines)

    def _open_dialog(self, pending: tuple[BenchOp, int], lines: tuple[str, ...]) -> None:
        self._drop_dialog()
        bench = self._bench
        if bench is None:
            return
        self._pending = pending
        self._shown = _shown_values(bench, pending[0])
        self._dialog = ConfirmHoldDialog(self)
        self._dialog.confirmed.connect(self._on_confirmed)
        self._dialog.open_for(
            title=DIALOG_TITLE,
            lines=lines,
            statement=None,
            hold_text=HOLD_TEXT,
            hold_ms=self._hold_ms,
        )

    def _on_confirmed(self) -> None:
        pending, self._pending = self._pending, None
        valid = pending is not None and self._still_valid(pending)
        self._shown = None
        if pending is None or not valid:
            return
        op, value = pending
        if op is BenchOp.RESTORE:
            self.restoreRequested.emit()
        else:
            self.changeRequested.emit(op.value, value)

    def _close_dialog_if_invalid(self) -> None:
        dialog = self._dialog
        pending = self._pending
        open_ = dialog is not None and dialog.isVisible()
        if open_ and pending is not None and self._still_valid(pending):
            return
        # The state or a shown value changed, or the dialog was closed: no operation from
        # this opening.
        self._pending = None
        self._shown = None
        self._drop_dialog()

    def _drop_dialog(self) -> None:
        dialog, self._dialog = self._dialog, None
        if dialog is None:
            return
        dialog.confirmed.disconnect(self._on_confirmed)
        if dialog.isVisible():
            dialog.reject()
        dialog.setParent(None)  # no reference is kept, so Python deletes it


# Helpers


def _structure(bench: BenchSnapshot | None) -> object:
    if bench is None or bench.locked:
        return None
    return bench.power_allowlist, bench.channel_allowlist


def _shown_values(bench: BenchSnapshot, op: BenchOp) -> tuple[object, ...]:
    """The file values that the dialog for `op` shows."""
    files = bench.files
    if files is None:
        return (op, None)
    if op is BenchOp.SET_POWER:
        return (op, files.power_index)
    if op is BenchOp.SET_CHANNEL:
        return (op, files.channel)
    return (
        op,
        files.channel,
        files.power_index,
        files.has_backup,
        files.backup_channel,
        files.backup_power_index,
    )


def _show_page(buttons: list[TouchButton], page: int) -> None:
    for index, button in enumerate(buttons):
        button.setVisible(index // _PER_PAGE == page)


def _bind_page(
    slot: Callable[[list[TouchButton], int], None], buttons: list[TouchButton]
) -> Callable[[int], None]:
    return lambda page: slot(buttons, page)


def _change_block(bench: BenchSnapshot) -> str | None:
    """Why the change controls are disabled, or None when they are usable."""
    if bench.gate.permit is Permit.BLOCKED:
        return bench.gate.reason
    if not bench.props_off:
        return REASON_PROPS
    if bench.busy is not None:
        return REASON_BUSY
    if bench.connection is not Connection.CONNECTED:
        return f"the air unit is {bench.connection.value}"
    if not bench.log_ok:
        return LOG_TEXT
    return None


def _restore_block(bench: BenchSnapshot) -> str | None:
    change = _change_block(bench)
    if change is not None:
        return change
    if bench.files is None or not bench.files.has_backup:
        return REASON_NO_BACKUP
    return None


def _read_block(bench: BenchSnapshot) -> str | None:
    if bench.gate.permit is Permit.BLOCKED:
        return bench.gate.reason
    if bench.busy is not None:
        return REASON_BUSY
    if not bench.configured:
        return REASON_NOT_CONFIGURED
    return None


def _banner_lines(bench: BenchSnapshot, armed: ArmedView | None) -> list[str]:
    """At most three lines: the gate, why changes or reading are disabled, and the last known
    state. With an alarm the first line is the alarm, which the banner draws in its place."""
    change = _change_block(bench)
    read = _read_block(bench)
    alarm = not bench.log_ok
    if alarm and change == LOG_TEXT:
        change = None  # the alarm line says it
    if not bench.configured and read == REASON_NOT_CONFIGURED:
        read = None  # the not-configured lines say it
    blocks: list[str] = []
    if change is not None and change == read:
        blocks.append(f"Changes and reading disabled: {change}")
    else:
        if change is not None:
            blocks.append(f"Changes disabled: {change}")
        if read is not None:
            blocks.append(f"Reading disabled: {read}")
    if not bench.configured:
        head = list(NOT_CONFIGURED_LINES)
    elif bench.gate.reason and bench.gate.reason not in (change, read):
        head = [bench.gate.reason]
    else:
        head = []
    tail = [last_known_text(armed)]
    room = 2 if alarm else 3
    lines = head + blocks + tail
    if len(lines) > room:
        lines = head + blocks
    if len(lines) > room and len(blocks) == 2:
        blocks = [f"{blocks[0]}; {blocks[1][0].lower()}{blocks[1][1:]}"]
        lines = head + blocks
    if len(lines) > room:
        lines = head[:1] + blocks
    lines = lines[:room]
    return [LOG_TEXT, *lines] if alarm else lines


def _value_rows(files: AirFiles) -> list[tuple[str, str]]:
    keys = [*files.wfb.items(), *files.telemetry.items()]
    if len(keys) > _MAX_KEYS:
        kept = _MAX_KEYS - 1
        keys = [*keys[:kept], (f"+{len(keys) - kept} more keys", "")]
    return [
        *keys,
        ("other keys", f"{files.hidden} not shown"),
        ("panel backup", _backup_text(files)),
    ]


def _backup_text(files: AirFiles) -> str:
    if not files.has_backup:
        return "none"
    return f"channel {_number(files.backup_channel)}, index {_number(files.backup_power_index)}"


def _bind(slot: Callable[[BenchOp, int], None], op: BenchOp, value: int) -> Callable[[], None]:
    return lambda: slot(op, value)


def _bind_props_text(button: TouchButton) -> Callable[[bool], None]:
    return lambda checked: button.setText(PROPS_ON_TEXT if checked else PROPS_TEXT)


def _number(value: int | None) -> str:
    return theme.NO_VALUE if value is None else str(value)
