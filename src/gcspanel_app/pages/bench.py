"""Bench page: the air unit connection, its file values, the fixed changes, and the last operation.

The page reads snapshots and emits signals. It starts no process and opens nothing. Every value it
shows as the state of the air unit is a value read from its files (rule 4). A requested value is
shown only while its operation runs, and it is labeled "requested". No address, host name, key
path, or file path is ever shown.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping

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

NOT_AVAILABLE = "not available"
DEMO_TEXT = "DEMO: simulated, nothing is changed"
LOG_TEXT = "action log cannot be written: actions are refused"
UNLOCK_TEXT = "unlocked by the M5 stage 4 validation"
NOT_CONFIGURED_TEXT = (
    "Air unit is not configured. Set the address, the key file, and the host key file in "
    "local configuration."
)
PROPS_TEXT = "Propellers are off"
READ_TEXT = "Read"
RESTORE_TEXT = "Restore backup"
POWER_NAME = "Air TX power index"
CHANNEL_NAME = "Channel"
NO_POWER_TEXT = "no power value is allowlisted"
NOT_READ = "not read yet"
DIALOG_TITLE = "Change air unit setting"
RESTART_TEXT = "The air unit restarts. Video and telemetry stop for about 20 s."
HOLD_TEXT = "Hold to apply"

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
_PER_PAGE = 6  # change buttons per row before the row is paged
_MAX_STEPS = 9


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
        self._change_reason: _ElidedLabel | None = None
        self._read_reason: _ElidedLabel | None = None
        self._restore_reason: _ElidedLabel | None = None
        self._power_read: QLabel | None = None
        self._channel_read: QLabel | None = None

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
        self._notice = _ElidedLabel()
        self._notice.setStyleSheet(f"color: {theme.ORANGE};")
        notice = QHBoxLayout()
        notice.setSpacing(2 * theme.SPACING_PX)
        notice.addWidget(self._lock_badge)
        notice.addWidget(self._notice, 1)
        layout.addLayout(notice)

        # 2. State line: connection, gate, and the propeller toggle (built with the controls)
        self._connection_badge = StateBadge()
        self._gate_badge = StateBadge()
        self._gate_reason = _ElidedLabel(dim=True)
        self._last_known = _ElidedLabel(dim=True)
        for badge in (self._connection_badge, self._gate_badge):
            badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self._state_line = QHBoxLayout()
        self._state_line.setSpacing(2 * theme.SPACING_PX)
        self._state_line.addWidget(self._connection_badge)
        self._state_line.addWidget(self._gate_badge)
        reasons = QVBoxLayout()
        reasons.setSpacing(0)
        reasons.addWidget(self._gate_reason)
        reasons.addWidget(self._last_known)
        self._state_line.addLayout(reasons, 1)
        self._props_slot = QHBoxLayout()
        self._props_slot.setContentsMargins(0, 0, 0, 0)
        self._state_line.addLayout(self._props_slot)
        layout.addLayout(self._state_line)

        # 3. Values panel
        values = QFrame()
        values.setObjectName("tile")
        values_layout = QHBoxLayout(values)
        values_layout.setContentsMargins(*(half,) * 4)
        values_layout.setSpacing(theme.SPACING_PX)
        text_column = QVBoxLayout()
        text_column.setSpacing(0)
        self._wfb_values = _ElidedLabel()
        self._telemetry_values = _ElidedLabel()
        self._values_info = _ElidedLabel(dim=True)
        self._backup = _ElidedLabel()
        for widget in (self._wfb_values, self._telemetry_values, self._values_info, self._backup):
            text_column.addWidget(widget)
        values_layout.addLayout(text_column, 1)
        self._read_slot = QVBoxLayout()
        self._read_slot.setContentsMargins(0, 0, 0, 0)
        values_layout.addLayout(self._read_slot)
        layout.addWidget(values)

        # 4 and 5. Change rows and restore: rebuilt when their structure changes.
        self._actions_slot = QVBoxLayout()
        self._actions_slot.setContentsMargins(0, 0, 0, 0)
        self._actions: QWidget | None = None
        layout.addLayout(self._actions_slot)

        # 6. Operation panel
        operation = QFrame()
        operation.setObjectName("tile")
        op_layout = QVBoxLayout(operation)
        op_layout.setContentsMargins(*(half,) * 4)
        op_layout.setSpacing(0)
        self._result_badge = StateBadge()
        self._result_badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self._result_detail = _ElidedLabel()
        first = QHBoxLayout()
        first.setSpacing(2 * theme.SPACING_PX)
        first.addWidget(self._result_badge)
        first.addWidget(self._result_detail, 1)
        op_layout.addLayout(first)
        steps = QGridLayout()
        steps.setContentsMargins(0, 0, 0, 0)
        steps.setHorizontalSpacing(theme.SPACING_PX)
        steps.setVerticalSpacing(0)
        self._steps: list[_ElidedLabel] = []
        for index in range(_MAX_STEPS):
            step = _ElidedLabel(dim=True)
            step.hide()
            self._steps.append(step)
            steps.addWidget(step, index // _STEP_COLUMNS, index % _STEP_COLUMNS)
        op_layout.addLayout(steps)
        self._result_file = _ElidedLabel(dim=True)
        self._result_ground = _ElidedLabel(dim=True)
        op_layout.addWidget(self._result_file)
        op_layout.addWidget(self._result_ground)
        layout.addWidget(operation)
        layout.addStretch(1)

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

        self._show_notice(bench)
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

    def _show_notice(self, bench: BenchSnapshot) -> None:
        if bench.locked:
            lock = "; ".join(part for part in (bench.lock_text, UNLOCK_TEXT) if part)
            self._lock_badge.set_state("LOCKED", lock)
        self._lock_badge.setVisible(bench.locked)
        shown = (
            (bench.demo, DEMO_TEXT),
            (not bench.configured, NOT_CONFIGURED_TEXT),
            (not bench.log_ok, LOG_TEXT),
        )
        notices = [text for on, text in shown if on]
        self._notice.show_text("  |  ".join(notices))
        self._notice.setVisible(bool(notices))

    def _show_state(self, bench: BenchSnapshot, armed: ArmedView | None) -> None:
        age = bench.connection_age_s
        detail = "not checked yet" if age is None else f"checked {_age_text(age)}"
        self._connection_badge.set_state(bench.connection.value, detail)
        self._gate_badge.set_state(bench.gate.permit.value)
        self._gate_reason.show_text(bench.gate.reason)
        self._last_known.show_text(last_known_text(armed))

    def _show_files(self, bench: BenchSnapshot) -> None:
        files = bench.files
        dim = bench.files_stale
        if files is None:
            self._wfb_values.show_text(NOT_READ)
            self._telemetry_values.show_text("")
            self._telemetry_values.hide()
            self._values_info.show_text("")
            self._backup.show_text("Panel backup: " + NOT_READ)
            for label in (self._wfb_values, self._backup):
                _set_dim(label, True)
        else:
            self._wfb_values.show_text(_pairs(files.wfb))
            self._telemetry_values.show_text(_pairs(files.telemetry))
            self._telemetry_values.setVisible(bool(files.telemetry))
            info = [f"{files.hidden} other keys not shown"]
            if bench.files_age_s is not None:
                info.append(f"read {_age_text(bench.files_age_s)}")
            if dim:
                info.append("STALE")
            self._values_info.show_text("  ".join(info))
            self._backup.show_text(_backup_text(files))
            for label in (self._wfb_values, self._telemetry_values, self._backup):
                _set_dim(label, dim)
        read_values = (
            (self._power_read, None if files is None else files.power_index),
            (self._channel_read, None if files is None else files.channel),
        )
        for read_label, value in read_values:
            if read_label is None:
                continue
            read_label.setText(_number(value))
            _set_dim(read_label, dim or value is None)

    def _show_result(self, last: BenchResult | None) -> None:
        if last is None:
            self._result_badge.set_state("", "no operation yet")
            self._result_detail.show_text("")
            for step_label in self._steps:
                step_label.hide()
            self._result_file.show_text("")
            self._result_ground.show_text("")
            return
        title = f"#{last.number} {_OP_NAMES[last.op]}"
        if last.value is not None:
            title += f" {last.value}"
        self._result_badge.set_state(last.outcome.value, title)
        self._result_detail.show_text(last.detail)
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

    # Controls

    def _rebuild_controls(self, bench: BenchSnapshot | None) -> None:
        structure = _structure(bench)
        if structure == self._structure:
            return
        self._structure = structure
        for slot, widget in (
            (self._props_slot, self._props_button),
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
        self._change_reason = None
        self._read_reason = None
        self._restore_reason = None
        self._power_read = None
        self._channel_read = None
        if bench is None or bench.locked:
            return

        props = TouchButton(PROPS_TEXT)
        props.setCheckable(True)
        props.clicked.connect(self._on_props_clicked)
        _no_keyboard(props)
        self._props_button = props
        self._props_slot.addWidget(props, 0, Qt.AlignmentFlag.AlignVCenter)

        read = TouchButton(READ_TEXT)
        read.clicked.connect(self._on_read)
        _no_keyboard(read)
        self._read_button = read
        self._read_slot.addWidget(read, 0, Qt.AlignmentFlag.AlignVCenter)

        self._actions = QWidget()
        grid = QGridLayout(self._actions)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(theme.SPACING_PX)
        grid.setVerticalSpacing(theme.SPACING_PX // 2)
        rows = (
            (POWER_NAME, BenchOp.SET_POWER, bench.power_allowlist, "index "),
            (CHANNEL_NAME, BenchOp.SET_CHANNEL, bench.channel_allowlist, ""),
        )
        for row, (name, op, allowlist, prefix) in enumerate(rows):
            title = _label(bold=True)
            title.setText(name)
            grid.addWidget(title, row, 0)
            read_value = _label()
            read_value.setFont(theme.value_font())
            grid.addWidget(read_value, row, 1)
            if op is BenchOp.SET_POWER:
                self._power_read = read_value
            else:
                self._channel_read = read_value
            buttons = QHBoxLayout()
            buttons.setSpacing(theme.SPACING_PX)
            if not allowlist:
                empty = _label(dim=True)
                empty.setText(NO_POWER_TEXT)
                buttons.addWidget(empty)
            row_buttons: list[TouchButton] = []
            for value in allowlist:
                button = TouchButton(f"{prefix}{value}")
                button.clicked.connect(_bind(self._open_change, op, value))
                _no_keyboard(button)
                self._change_buttons.append(button)
                row_buttons.append(button)
                buttons.addWidget(button)
            buttons.addStretch(1)
            if len(row_buttons) > _PER_PAGE:
                # No scrolling and no wrapping: a long allowlist is shown in pages.
                pager = Pager()
                pager.set_page_count(math.ceil(len(row_buttons) / _PER_PAGE))
                pager.pageChanged.connect(_bind_page(_show_page, row_buttons))
                for paging in (pager.prev_button, pager.next_button):
                    _no_keyboard(paging)
                _show_page(row_buttons, 0)
                buttons.addWidget(pager)
            grid.addLayout(buttons, row, 2)

        self._change_reason = _ElidedLabel(dim=True)
        grid.addWidget(self._change_reason, len(rows), 0, 1, 3)

        restore = TouchButton(RESTORE_TEXT)
        restore.clicked.connect(self._open_restore)
        _no_keyboard(restore)
        self._restore_button = restore
        self._restore_reason = _ElidedLabel(dim=True)
        restore_row = QHBoxLayout()
        restore_row.setSpacing(2 * theme.SPACING_PX)
        restore_row.addWidget(restore)
        restore_row.addWidget(self._restore_reason, 1)
        grid.addLayout(restore_row, len(rows) + 1, 0, 1, 3)

        self._read_reason = _ElidedLabel(dim=True)
        grid.addWidget(self._read_reason, len(rows) + 2, 0, 1, 3)
        grid.setColumnStretch(2, 1)
        self._actions_slot.addWidget(self._actions)

    def _update_controls(self, bench: BenchSnapshot) -> None:
        if self._props_button is not None:
            self._props_button.setChecked(bench.props_off)
            self._props_button.setEnabled(bench.gate.permit is not Permit.BLOCKED)
        change = _change_block(bench)
        for button in self._change_buttons:
            button.setEnabled(change is None)
        if self._change_reason is not None:
            self._change_reason.show_text(f"Changes disabled: {change}" if change else "")
            self._change_reason.setVisible(change is not None)
        restore = _restore_block(bench)
        if self._restore_button is not None:
            self._restore_button.setEnabled(restore is None)
        if self._restore_reason is not None:
            self._restore_reason.show_text(restore or "")
        read = _read_block(bench)
        if self._read_button is not None:
            self._read_button.setEnabled(read is None)
        if self._read_reason is not None:
            self._read_reason.show_text(f"Read disabled: {read}" if read else "")
            self._read_reason.setVisible(read is not None)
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


def _pairs(values: Mapping[str, str]) -> str:
    return "   ".join(f"{key}: {value}" for key, value in values.items())


def _backup_text(files: AirFiles) -> str:
    if not files.has_backup:
        return "Panel backup: none"
    channel = _number(files.backup_channel)
    power = _number(files.backup_power_index)
    return f"Panel backup: channel {channel}, power index {power}"


def _bind(slot: Callable[[BenchOp, int], None], op: BenchOp, value: int) -> Callable[[], None]:
    return lambda: slot(op, value)


def _number(value: int | None) -> str:
    return theme.NO_VALUE if value is None else str(value)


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
