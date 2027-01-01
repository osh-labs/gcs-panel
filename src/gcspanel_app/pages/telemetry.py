"""Telemetry page: armed state, MAVLink sources, and the message inspector. Display only."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime
from typing import Literal

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontMetrics, QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gcspanel.config import Config
from gcspanel.mavlink.types import (
    ArmedState,
    ArmedView,
    InspectorRow,
    InspectorSnapshot,
    MavMessage,
    RadioStatusView,
    SourceRole,
    SourceStats,
    TelemetrySnapshot,
)
from gcspanel_app import theme
from gcspanel_app.widgets import Pager, StateBadge, TouchButton
from gcspanel_app.widgets.buttons import no_keyboard
from gcspanel_app.widgets.labels import ElidedLabel, text_label
from gcspanel_app.widgets.panel import Panel
from gcspanel_app.widgets.segments import Segments

ROWS_PER_PAGE = 7
DETAIL_ROWS = 10
CELL_PX = 104
ROW_PX = 50
DETAIL_ROW_PX = 34
DETAIL_PX = 380
_CELL_MARGINS = (10, 8, 10, 8)
_DETAIL_PADDING = 12
_NAME_CHARS = 22
_SUMMARY_FIELDS = 8
# Used only where the cell leaves no room, so that no digits are cut.
_ABBREVIATIONS = (("MAVLink gaps:", "gaps:"), (" events", " ev"), (" messages", " msg"))

NOT_AVAILABLE = "telemetry not available"
_PRESS_A_ROW = "Press a row to see its fields"

type _Filter = Literal["all", "vehicle", "radio", "other"]
type _Entry = InspectorRow | MavMessage

_FILTERS: tuple[tuple[str, _Filter], ...] = (
    ("ALL", "all"),
    ("VEHICLE", "vehicle"),
    ("RADIO", "radio"),
    ("OTHER", "other"),
)
_ROLE_TEXT: dict[SourceRole, str] = {
    "vehicle": "Vehicle",
    "radio": "WFB-ng injected",
    "other": "Other",
}
_ROLE_ORDER: dict[SourceRole, int] = {"vehicle": 0, "other": 1, "radio": 2}
# In the injected RADIO_STATUS these fields do not hold what their MAVLink names say (Ref E rule 4).
_INJECTED_NAMES = {
    "rssi": "rssi (raw byte)",
    "remrssi": "remrssi (raw byte)",
    "noise": "noise (raw byte)",
    "remnoise": "remnoise (flag bits)",
}


class TelemetryPage(QWidget):
    """Shows the last snapshot it was given. Pause freezes the table, the log, and the detail.

    The three cells at the top stay live while paused.
    """

    def __init__(self, cfg: Config) -> None:
        super().__init__()
        self._stale_s = cfg.wfb.stale_after_s
        self._radio_id = (cfg.mavlink.radio_sysid, cfg.mavlink.radio_compid)
        self._live: InspectorSnapshot | None = None
        self._shown: InspectorSnapshot | None = None
        self._filter: _Filter = "all"
        self._log_view = False
        self._entries: tuple[_Entry, ...] = ()
        # A types row is followed by its key. A log entry never changes, so it is kept itself.
        self._selected: tuple[int, int, str] | MavMessage | None = None
        self._source_page = 0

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
        cells = QHBoxLayout()
        cells.setSpacing(theme.SPACING_PX)
        cells.addWidget(self._build_vehicle(), 1)
        cells.addWidget(self._build_listener(), 1)
        cells.addWidget(self._build_radio(), 1)
        layout.addLayout(cells)
        layout.addWidget(self._build_inspector(), 1)
        self.apply_telemetry(None)

    # Construction

    def _build_vehicle(self) -> QFrame:
        frame, body, head = _cell("VEHICLE")
        self._armed = StateBadge()
        self._armed.set_small(True)
        self._vehicle_id = ElidedLabel(dim=True, font=theme.small_font())
        self._vehicle_id.setAlignment(Qt.AlignmentFlag.AlignRight)
        head.addWidget(self._armed)
        head.addWidget(self._vehicle_id, 1)
        self._armed_text = _LinesLabel(2, dim=True)
        self._vehicle_stats = _ShortLabel()
        body.addWidget(self._armed_text)
        body.addWidget(self._vehicle_stats)
        body.addStretch(1)
        return frame

    def _build_listener(self) -> QFrame:
        frame, body, head = _cell("LISTENER")
        self._listener = StateBadge()
        self._listener.set_small(True)
        self._listener_text = ElidedLabel(dim=True, font=theme.small_font())
        head.addWidget(self._listener)
        head.addWidget(self._listener_text, 1)
        self._source_title = ElidedLabel(font=theme.small_font())
        self._source_stats = _ShortLabel()
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(self._source_title)
        text.addWidget(self._source_stats)
        text.addStretch(1)
        self._source_button = TouchButton("NEXT")
        no_keyboard(self._source_button)
        _retain_size(self._source_button)
        self._source_button.clicked.connect(self._next_sources)
        row = QHBoxLayout()
        row.setSpacing(theme.SPACING_PX)
        row.addLayout(text, 1)
        row.addWidget(self._source_button, 0, Qt.AlignmentFlag.AlignBottom)
        body.addLayout(row, 1)
        return frame

    def _build_radio(self) -> QFrame:
        frame, body, head = _cell("WFB-NG RADIO")
        self._radio_title = ElidedLabel(dim=True, font=theme.small_font())
        head.addWidget(self._radio_title, 1)
        self._radio_stats = _ShortLabel()
        self._radio_signal = ElidedLabel(font=theme.small_font())
        flags = QHBoxLayout()
        flags.setSpacing(theme.SPACING_PX // 2)
        self._lost_key = text_label("link lost", font=theme.small_font())
        self._lost = text_label(font=theme.small_font(bold=True))
        self._jammed_key = text_label("jammed", font=theme.small_font())
        self._jammed = text_label(font=theme.small_font(bold=True))
        self._radio_counters = ElidedLabel(font=theme.small_font())
        for label in (self._lost_key, self._lost, self._jammed_key, self._jammed):
            flags.addWidget(label)
        flags.addSpacing(theme.SPACING_PX // 2)
        flags.addWidget(self._radio_counters, 1)
        for widget in (self._radio_stats, self._radio_signal):
            body.addWidget(widget)
        body.addLayout(flags)
        body.addStretch(1)
        return frame

    def _build_inspector(self) -> Panel:
        panel = Panel(1, "MAVLINK INSPECTOR", padding=theme.SPACING_PX)
        table = QVBoxLayout()
        table.setSpacing(0)
        table.addLayout(self._build_toolbar())
        table.addSpacing(theme.SPACING_PX)
        self._header = _TableHeader()
        table.addWidget(self._header)
        self._rows: list[_RowButton] = []
        for index in range(ROWS_PER_PAGE):
            row = _RowButton()
            # On press, not on release: the log may move between the two.
            row.pressed.connect(lambda i=index: self._select(i))
            self._rows.append(row)
            table.addWidget(row)
        table.addStretch(1)
        table.addSpacing(theme.SPACING_PX // 2)
        footer = QHBoxLayout()
        footer.setSpacing(theme.SPACING_PX)
        self._note = ElidedLabel(dim=True)
        self._pager = Pager()
        self._pager.pageChanged.connect(self._refresh_rows)
        footer.addWidget(self._note, 1)
        footer.addWidget(self._pager)
        table.addLayout(footer)

        self._detail = _DetailPanel()
        row_layout = QHBoxLayout()
        row_layout.setSpacing(theme.SPACING_PX)
        row_layout.addLayout(table, 1)
        row_layout.addWidget(self._detail)
        panel.body.addLayout(row_layout, 1)
        return panel

    def _build_toolbar(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        layout.setSpacing(theme.SPACING_PX)
        self._filter_segments = Segments([text for text, _ in _FILTERS])
        self._filter_segments.chosen.connect(lambda i: self._set_filter(_FILTERS[i][1]))
        self._filter_buttons: dict[str, TouchButton] = {
            value: self._filter_segments.button(i) for i, (_, value) in enumerate(_FILTERS)
        }
        self._view_segments = Segments(["TYPES", "LOG"])
        self._view_segments.chosen.connect(lambda i: self._set_log_view(i == 1))
        self._types_button = self._view_segments.button(0)
        self._log_button = self._view_segments.button(1)
        self._pause = TouchButton("PAUSE")
        self._pause.setCheckable(True)
        no_keyboard(self._pause)
        self._pause.toggled.connect(self._set_paused)
        self._paused_tag = text_label("PAUSED", bold=True)
        self._paused_tag.setStyleSheet(
            f"color: {theme.YELLOW}; border: 2px solid {theme.YELLOW};"
            f" border-radius: {theme.RADIUS_PX}px; padding: 2px 8px;"
        )
        _retain_size(self._paused_tag)
        self._paused_tag.setVisible(False)
        layout.addWidget(self._filter_segments)
        layout.addSpacing(theme.SPACING_PX)
        layout.addWidget(self._view_segments)
        layout.addSpacing(theme.SPACING_PX)
        layout.addWidget(self._pause)
        layout.addWidget(self._paused_tag, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)
        return layout

    # Input

    def apply_telemetry(self, tel: TelemetrySnapshot | None) -> None:
        self._unavailable.setVisible(tel is None)
        self._body.setVisible(tel is not None)
        if tel is None:
            return
        self._live = tel.inspector
        self._armed.set_state(tel.armed.state.value)
        self._armed_text.show_text(_armed_detail(tel.armed, self._stale_s))
        self._show_listener(tel)
        self._refresh_sources()
        self._show_radio(tel.inspector)
        if self._shown is None or not self._pause.isChecked():
            self._shown = tel.inspector
            self._refresh_table()

    def _set_filter(self, value: _Filter) -> None:
        self._filter = value
        self._pager.set_page(0)
        self._refresh_table()

    def _set_log_view(self, log_view: bool) -> None:
        self._log_view = log_view
        self._header.set_log_view(log_view)
        self._pager.set_page(0)
        self._refresh_table()

    def _set_paused(self, paused: bool) -> None:
        self._pause.setText("RESUME" if paused else "PAUSE")
        self._paused_tag.setVisible(paused)
        if not paused:
            self._shown = self._live
        self._refresh_table()

    def _next_sources(self) -> None:
        self._source_page += 1
        self._refresh_sources()

    def _select(self, index: int) -> None:
        position = self._pager.page() * ROWS_PER_PAGE + index
        if position < len(self._entries):
            entry = self._entries[position]
            self._selected = entry if isinstance(entry, MavMessage) else _key(entry)
            self._detail.reset_page()
            self._refresh_rows()
            self._refresh_detail()

    # Cells

    def _show_listener(self, tel: TelemetrySnapshot) -> None:
        self._listener.set_state("OK" if tel.listener_ok else "FAIL")
        parts = [f"{tel.datagrams} datagrams"]
        if tel.inspector.bad_bytes:
            parts.append(f"{tel.inspector.bad_bytes} bad bytes")
        if tel.listener_detail:
            parts.append(tel.listener_detail)  # last, because it is the part that may be cut
        self._listener_text.show_text(", ".join(parts))

    def _refresh_sources(self) -> None:
        if self._live is None:
            return
        sources = sorted(
            (s for s in self._live.sources if s.role != "radio"),
            key=lambda s: (_ROLE_ORDER[s.role], s.sysid, s.compid),
        )
        vehicle = next((s for s in sources if s.role == "vehicle"), None)
        if vehicle is None:
            self._vehicle_id.show_text("")
            self._vehicle_stats.show_text("nothing received")
        else:
            self._vehicle_id.show_text(_source(vehicle))
            self._vehicle_stats.show_text(_received(vehicle))
        others = [s for s in sources if s is not vehicle]
        pages = max(1, len(others))
        self._source_page %= pages
        if others:
            source = others[self._source_page]
            self._source_title.show_text(f"{_ROLE_TEXT[source.role]} {_source(source)}")
            self._source_stats.show_text(_received(source))
        else:
            self._source_title.show_text("no other MAVLink source")
            self._source_stats.show_text("")
        self._source_button.setText(f"NEXT {self._source_page + 1}/{pages}")
        self._source_button.setVisible(pages > 1)

    def _show_radio(self, snap: InspectorSnapshot) -> None:
        source = next((s for s in snap.sources if s.role == "radio"), None)
        radio = snap.radio
        parts = []
        if source is not None:
            parts.append(_source(source))
        if radio is not None:
            parts.append(_age(radio.age_s, self._stale_s))
        self._radio_title.show_text(", ".join(parts))
        self._radio_stats.show_text("nothing received" if source is None else _received(source))
        stale = radio is not None and radio.age_s > self._stale_s
        self._radio_signal.show_text("" if radio is None else _signal_text(radio))
        self._radio_counters.show_text("" if radio is None else _counters_text(radio))
        self._lost.setText(theme.NO_VALUE if radio is None else _flag(radio.link_lost))
        self._jammed.setText(theme.NO_VALUE if radio is None else _flag(radio.link_jammed))
        for label, raised in (
            (self._lost, radio is not None and radio.link_lost),
            (self._jammed, radio is not None and radio.link_jammed),
        ):
            color = theme.TEXT_DIM if stale else theme.ORANGE if raised else theme.TEXT
            _set_color(label, color)
        for label in (self._radio_signal, self._radio_counters, self._lost_key, self._jammed_key):
            _set_dim(label, stale)

    # Table, log, and detail

    def _refresh_table(self) -> None:
        snap = self._shown
        if snap is None:
            return
        roles = {(s.sysid, s.compid): s.role for s in snap.sources}

        def wanted(entry: _Entry) -> bool:
            role = roles.get((entry.sysid, entry.compid), "other")
            return self._filter in ("all", role)

        if self._log_view:
            self._entries = tuple(m for m in reversed(snap.log) if wanted(m))
        else:
            self._entries = tuple(sorted((r for r in snap.rows if wanted(r)), key=_key))
        self._pager.set_page_count(-(-len(self._entries) // ROWS_PER_PAGE))
        self._note.show_text(self._note_text(snap))
        self._refresh_rows()
        self._refresh_detail()

    def _note_text(self, snap: InspectorSnapshot) -> str:
        count = len(self._entries)
        if self._log_view:
            return f"Log, newest first: {count} messages"
        text = f"Message types: {count}"
        if snap.dropped_rows:
            text += f", {snap.dropped_rows} more not shown (row limit)"
        return text

    def _refresh_rows(self) -> None:
        first = self._pager.page() * ROWS_PER_PAGE
        shown = self._entries[first : first + ROWS_PER_PAGE]
        paused = self._pause.isChecked()
        for index, row in enumerate(self._rows):
            row.setVisible(index < len(shown))
            if index >= len(shown):
                continue
            entry = shown[index]
            fields = self._field_items(entry)
            if isinstance(entry, MavMessage):
                selected = entry == self._selected
                row.show_entry(entry, None, _clock(entry.t_utc), fields, paused, False, selected)
            else:
                stale = entry.age_s > self._stale_s
                row.show_entry(
                    entry,
                    f"{entry.rate_hz:.1f} Hz",
                    f"{_duration(entry.age_s)} ago",
                    fields,
                    paused or stale,
                    stale,
                    _key(entry) == self._selected,
                )

    def _refresh_detail(self) -> None:
        selected = self._selected
        entry: _Entry | None = None
        if isinstance(selected, MavMessage):
            entry = selected
        elif selected is not None and self._shown is not None:
            entry = next((r for r in self._shown.rows if _key(r) == selected), None)
        if entry is None:
            self._detail.show_fields(_PRESS_A_ROW, "", (), True)
            return
        if isinstance(entry, MavMessage):
            info = f"{_source(entry)}, logged {_clock(entry.t_utc)} UTC"
            dim = False
        else:
            info = f"{_source(entry)}, {_age(entry.age_s, self._stale_s)}"
            dim = self._pause.isChecked() or entry.age_s > self._stale_s
        self._detail.show_fields(entry.name, info, self._field_items(entry), dim)

    def _field_items(self, entry: _Entry) -> list[tuple[str, str]]:
        injected = entry.name == "RADIO_STATUS" and (entry.sysid, entry.compid) == self._radio_id
        names: Mapping[str, str] = _INJECTED_NAMES if injected else {}
        return [(names.get(k, k), _value(v)) for k, v in entry.fields.items()]


class _ShortLabel(ElidedLabel):
    """A line of counts in a cell. A line that does not fit is abbreviated first, then cut.

    Do not use it for received text, which must be shown as it came.
    """

    def __init__(self) -> None:
        super().__init__(font=theme.small_font())

    def _elide(self) -> None:
        line = self.full_text
        metrics = self.fontMetrics()
        if metrics.size(0, line).width() > self.width():
            for word, short in _ABBREVIATIONS:
                line = line.replace(word, short)
        self.setText(metrics.elidedText(line, Qt.TextElideMode.ElideRight, self.width()))


class _LinesLabel(QLabel):
    """Text wrapped to a fixed number of lines that never widens its parent. The last is cut."""

    def __init__(self, lines: int, *, dim: bool = False) -> None:
        super().__init__()
        self.full_text = ""
        self._lines = lines
        self.setFont(theme.small_font())
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(theme.lines_height(self.fontMetrics(), lines))
        _set_dim(self, dim)

    def show_text(self, text: str) -> None:
        self.full_text = " ".join(text.split())
        self.setAccessibleName(self.full_text)
        self._fit()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        metrics = self.fontMetrics()
        width = max(1, self.width() - 1)
        parts = list(_wrap(self.full_text, metrics, width))
        if len(parts) > self._lines:
            rest = " ".join(parts[self._lines - 1 :])
            parts = parts[: self._lines - 1]
            parts.append(metrics.elidedText(rest, Qt.TextElideMode.ElideRight, width))
        self.setText("\n".join(parts))


class _Columns(QWidget):
    """The columns of the table: MESSAGE, SOURCE, RATE, AGE or TIME, FIELDS."""

    def __init__(self, font: QFont, bold_name: QFont, *, dim: bool) -> None:
        super().__init__()
        self.name = ElidedLabel(dim=dim, font=bold_name)
        self.source = text_label(dim=dim, font=font)
        self.rate = text_label(dim=dim, font=font)
        self.when = text_label(dim=dim, font=font)
        self.fields = ElidedLabel(dim=dim, font=font)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(theme.SPACING_PX * 3 // 2, 0, theme.SPACING_PX * 3 // 2, 0)
        layout.setSpacing(theme.SPACING_PX)
        metrics = QFontMetrics(theme.body_font(bold=True))

        def advance(text: str) -> int:
            # As a label measures its text, with a pixel to spare for rounding.
            return metrics.size(0, text).width() + 2

        # Fixed columns, so that the numbers do not move while they change.
        self.name.setFixedWidth(advance("0" * _NAME_CHARS))
        # Fixed, not Ignored: a layout gives an Ignored item no width, whatever its minimum.
        self.name.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        for label, widest in (
            (self.source, "255/255"),
            (self.rate, "9999.9 Hz"),
            (self.when, "22:13:26.000"),
        ):
            label.setFixedWidth(advance(widest))
            label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        for label in (self.name, self.source, self.rate, self.when):
            layout.addWidget(label)
        # A wider gap: the right-aligned AGE or TIME column ends next to the left-aligned fields.
        layout.addSpacing(2 * theme.SPACING_PX)
        layout.addWidget(self.fields, 1)

    def labels(self) -> tuple[QLabel, ...]:
        return self.name, self.source, self.rate, self.when, self.fields


class _TableHeader(_Columns):
    def __init__(self) -> None:
        super().__init__(theme.small_font(bold=True), theme.small_font(bold=True), dim=True)
        self.name.show_text("MESSAGE")
        self.source.setText("SOURCE")
        self.rate.setText("RATE")
        self.fields.show_text("FIELDS")
        self.set_log_view(False)
        self.setFixedHeight(theme.lines_height(self.source.fontMetrics(), 1))

    def set_log_view(self, log_view: bool) -> None:
        self.when.setText("TIME" if log_view else "AGE")
        self.rate.setVisible(not log_view)


class _RowButton(TouchButton):
    """One message: name, source, rate, and age or time, then the first fields, on one line."""

    def __init__(self) -> None:
        super().__init__()
        no_keyboard(self)
        self.setFixedHeight(ROW_PX)
        self.columns = _Columns(theme.body_font(), theme.body_font(bold=True), dim=False)
        self.columns.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.name = self.columns.name
        self.source = self.columns.source
        self.rate = self.columns.rate
        self.when = self.columns.when
        self.fields = self.columns.fields
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.columns)
        self.selected = False
        self._sheet = ""
        self._set_selected(False)
        _retain_size(self)

    def show_entry(
        self,
        entry: _Entry,
        rate: str | None,
        when: str,
        fields: Sequence[tuple[str, str]],
        dim: bool,
        stale: bool,
        selected: bool,
    ) -> None:
        self.name.show_text(entry.name)
        self.source.setText(_source(entry))
        self.rate.setText(rate or "")
        self.rate.setVisible(rate is not None)
        self.when.setText(when)
        summary = " ".join(f"{k}={v}" for k, v in fields[:_SUMMARY_FIELDS])
        self.fields.show_text(f"STALE {summary}" if stale else summary)
        for label in self.columns.labels():
            _set_dim(label, dim)
        self._set_selected(selected)
        self.setAccessibleName(f"{entry.name} {_source(entry)} {rate or ''} {when}")

    def _set_selected(self, selected: bool) -> None:
        self.selected = selected
        background = theme.SELECTED_ROW if selected else theme.SURFACE
        sheet = (
            f"QPushButton {{ background: {background}; border: none;"
            f" border-bottom: 1px solid {theme.DIVIDER}; border-radius: 0; padding: 0; }}"
        )
        if sheet != self._sheet:  # restyling is slow, and most updates change nothing
            self._sheet = sheet
            self.setStyleSheet(sheet)


class _DetailRow(QFrame):
    """One field, or one more part of a long value, with a divider under it."""

    def __init__(self, width: int) -> None:
        super().__init__()
        self.setObjectName("detail_row")
        self.setStyleSheet(
            f"QFrame#detail_row {{ border: none; border-bottom: 1px solid {theme.DIVIDER}; }}"
        )
        self.setFixedSize(width, DETAIL_ROW_PX)
        self.key = ElidedLabel(dim=True)
        self.value = text_label()
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(theme.SPACING_PX)
        self._layout.addWidget(self.key, 1)
        self._layout.addWidget(self.value)
        _retain_size(self)

    def show_row(self, key: str, value: str, dim: bool) -> None:
        self.key.setVisible(bool(key))
        self.key.show_text(key)
        self.value.setText(value)
        self.value.setVisible(bool(value))
        beside = bool(key)
        self._layout.setStretchFactor(self.value, 0 if beside else 1)
        align = Qt.AlignmentFlag.AlignRight if beside else Qt.AlignmentFlag.AlignLeft
        self.value.setAlignment(align | Qt.AlignmentFlag.AlignVCenter)
        _set_dim(self.key, True)
        _set_dim(self.value, dim)


class _DetailPanel(QFrame):
    """All fields of one message, one row each, paged. A long value wraps into the next rows."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("tile")
        self.setFixedWidth(DETAIL_PX)
        self._width = DETAIL_PX - 2 - 2 * _DETAIL_PADDING
        self.title = ElidedLabel(bold=True)
        self.info = ElidedLabel(dim=True, font=theme.small_font())
        self.rows = [_DetailRow(self._width) for _ in range(DETAIL_ROWS)]
        self.pager = Pager()
        _retain_size(self.pager)
        self.pager.pageChanged.connect(self._refresh)
        self._items: tuple[tuple[str, str], ...] = ()
        self._dim = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*(_DETAIL_PADDING,) * 4)
        layout.setSpacing(0)
        layout.addWidget(self.title)
        layout.addWidget(self.info)
        layout.addSpacing(theme.SPACING_PX // 2)
        for row in self.rows:
            layout.addWidget(row)
        layout.addStretch(1)
        layout.addWidget(self.pager, 0, Qt.AlignmentFlag.AlignRight)

    def reset_page(self) -> None:
        self.pager.set_page(0)

    def show_fields(
        self, title: str, info: str, fields: Sequence[tuple[str, str]], dim: bool
    ) -> None:
        self.title.show_text(title)
        self.info.show_text(info)
        metrics = self.rows[0].value.fontMetrics()
        self._items = tuple(_detail_rows(fields, metrics, self._width - 2))
        self._dim = dim
        pages = -(-len(self._items) // DETAIL_ROWS)
        self.pager.set_page_count(pages)
        self.pager.setVisible(pages > 1)
        self._refresh()

    def shown_rows(self) -> list[tuple[str, str]]:
        """The key and value of each row on the current page."""
        return [(r.key.full_text, r.value.text()) for r in self.rows if r.isVisible()]

    def _refresh(self) -> None:
        first = self.pager.page() * DETAIL_ROWS
        shown = self._items[first : first + DETAIL_ROWS]
        for index, row in enumerate(self.rows):
            row.setVisible(index < len(shown))
            if index < len(shown):
                row.show_row(*shown[index], self._dim)


def _cell(title: str) -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
    frame = QFrame()
    frame.setObjectName("tile")
    frame.setFixedHeight(CELL_PX)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(*_CELL_MARGINS)
    layout.setSpacing(2)
    head = QHBoxLayout()
    head.setSpacing(theme.SPACING_PX)
    head.addWidget(text_label(title, dim=True, font=theme.small_font(bold=True)))
    layout.addLayout(head)
    return frame, layout, head


def _retain_size(widget: QWidget) -> None:
    policy = widget.sizePolicy()
    policy.setRetainSizeWhenHidden(True)
    widget.setSizePolicy(policy)


def _set_dim(label: QLabel, dim: bool) -> None:
    _set_color(label, theme.TEXT_DIM if dim else theme.TEXT)


def _set_color(label: QLabel, color: str) -> None:
    sheet = f"color: {color};"
    if label.styleSheet() != sheet:  # restyling is slow, and most updates change nothing
        label.setStyleSheet(sheet)


def _detail_rows(
    fields: Sequence[tuple[str, str]], metrics: QFontMetrics, width: int
) -> Iterator[tuple[str, str]]:
    """One row per field. A value that does not fit beside its name takes the next rows."""
    for name, value in fields:
        beside = metrics.size(0, name).width() + theme.SPACING_PX + metrics.size(0, value).width()
        if beside <= width:
            yield name, value
            continue
        yield name, ""
        for part in _wrap(value, metrics, width):
            yield "", part


def _key(row: InspectorRow) -> tuple[int, int, str]:
    return row.sysid, row.compid, row.name


def _source(item: _Entry | SourceStats) -> str:
    return f"{item.sysid}/{item.compid}"


def _received(source: SourceStats) -> str:
    return (
        f"received {source.received}, "
        f"MAVLink gaps: {source.gap_events} events, {source.gap_messages} messages"
    )


def _armed_detail(view: ArmedView, stale_s: float) -> str:
    last = view.last_known
    if view.state is not ArmedState.UNKNOWN:
        age = view.heartbeat_age_s
        text = "heartbeat age unknown" if age is None else f"heartbeat {_age(age, stale_s)}"
    elif last.store_error and last.t_utc is None:
        # The stored state was unreadable and the tracker assumes the worst. No heartbeat said this.
        return f"last known state unreadable, treated as {last.state.value}"
    elif last.state is ArmedState.UNKNOWN:
        text = "last heartbeat: never seen"
    else:
        age = view.last_known_age_s
        ago = "age unknown" if age is None else f"{_duration(age)} ago"
        text = f"last heartbeat: {last.state.value}, {ago}"
    if last.store_error:
        text += " (error: the state could not be saved)"
    return text


def _signal_text(radio: RadioStatusView) -> str:
    return (
        f"RSSI {_dbm(radio.rssi_dbm)}, remote {_dbm(radio.remrssi_dbm)}, "
        f"noise {_dbm(radio.noise_dbm)}"
    )


def _flag(value: bool) -> str:
    return "YES" if value else "no"


def _counters_text(radio: RadioStatusView) -> str:
    return f"rxerrors {radio.rxerrors}, fixed {radio.fixed}"


def _dbm(value: int | None) -> str:
    return theme.NO_VALUE if value is None else f"{value} dBm"


def _age(age_s: float, stale_s: float) -> str:
    return f"{'STALE, ' if age_s > stale_s else ''}{_duration(age_s)} ago"


def _duration(seconds: float) -> str:
    if seconds < 10:
        return f"{seconds:.1f} s"
    if seconds < 120:
        return f"{seconds:.0f} s"
    if seconds < 2 * 3600:
        return f"{seconds // 60:.0f} min"
    if seconds < 48 * 3600:
        return f"{seconds // 3600:.0f} h"
    return f"{seconds // 86400:.0f} days"


def _clock(t_utc: float) -> str:
    return datetime.fromtimestamp(t_utc, UTC).isoformat(timespec="milliseconds")[11:23]


def _value(value: object) -> str:
    if value is None:
        return theme.NO_VALUE
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, tuple | list):
        return ", ".join(_value(item) for item in value)
    return str(value)


def _wrap(text: str, metrics: QFontMetrics, width: int) -> Iterator[str]:
    """Split a line by width. Breaks after a space when the line has one."""
    text = " ".join(text.split())
    while metrics.horizontalAdvance(text) > width:
        end = 1
        while metrics.horizontalAdvance(text[: end + 1]) <= width:
            end += 1
        space = text.rfind(" ", 1, end + 1)
        if space > 0:
            end = space
        yield text[:end]
        text = text[end:].lstrip()
    yield text
