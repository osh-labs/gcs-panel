"""Telemetry page: armed state, MAVLink sources, and the message inspector. Display only."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime
from typing import Literal

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontMetrics, QResizeEvent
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
        table.addSpacing(theme.SPACING_PX)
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
        self._filter_buttons = {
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
        for label, flag in ((self._lost, None), (self._jammed, None)):
            del flag
            label.setText(theme.NO_VALUE)
        if radio is not None:
            self._lost.setText(_flag(radio.link_lost))
            self._jammed.setText(_flag(radio.link_jammed))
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
        parts = list(_wrap(self.full_text, metrics, width, words=True))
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
        advance = QFontMetrics(theme.body_font()).horizontalAdvance
        # Fixed columns, so that the numbers do not move while they change.
        self.name.setFixedWidth(advance("0" * _NAME_CHARS))
        for label, widest in (
            (self.source, "255/255"),
            (self.rate, "9999.9 Hz"),
            (self.when, "22:13:26.000"),
        ):
            label.setFixedWidth(advance(widest))
            label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        for label in (self.name, self.source, self.rate, self.when):
            layout.addWidget(label)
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
        self.setFixedHeight(theme.lines_height(self.source.fontMetrics(), 1) + 4)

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


def click(button: QWidget) -> None:
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


def stream(name: str, state: str = "OK") -> StreamView:
    return StreamView(name, "rx", state, 0.5, None, None, None, (), None)


def with_streams(snap: EngineSnapshot, streams: Sequence[StreamView]) -> EngineSnapshot:
    return replace(snap, link=replace(snap.link, streams=tuple(streams)))


def antenna_texts(page: LinkPage) -> list[str]:
    return [line.text() for line in page.antenna_lines if not line.isHidden()]


def loss_cells(page: LinkPage, key: str) -> tuple[str, str, str]:
    now, peak, average = page.loss_cells[key]
    return now.text(), peak.text(), average.text()


def plot_areas(page: LinkPage) -> tuple[float, ...]:
    return tuple(
        plot._left.boundingRect().height()
        for plot in (page.rssi_plot, page.loss_plot, page.fec_plot)
    )


def test_values(page: LinkPage) -> None:
    page.apply(snapshot())
    assert page.rssi_value.value_text() == "-50 dBm"
    assert antenna_texts(page) == ["0:0  -50 dBm", "1:0  -60 dBm"]
    assert page.rssi_stats.text() == "MIN -70  AVG 2  MAX 12"
    assert page.rssi_meter.text() == ""
    assert page.loss_value.value_text() == "0.0 %"
    assert loss_cells(page, "loss_after") == ("0.0 %", "12.5 %", "2.5 %")
    assert loss_cells(page, "loss_before") == ("5.0 %", "12.5 %", "2.5 %")
    assert page.fec_value.value_text() == "7"
    assert page.fec_peak.text() == "PEAK 12"
    session = page.session_label.full_text
    for part in ("SESSION", "MCS 1", "FEC VDM_RS", "K 8", "N 12", "BEST 0:0"):
        assert part in session
    # Frequency, bandwidth, bitrate, and SNR are in the status line.
    assert "MHz" not in session and not hasattr(page, "snr_tile")
    assert "assumed" not in session
    page.apply(snapshot(interval_assumed=True))
    assert "interval assumed" in page.session_label.full_text
    assert page.note_label.full_text == "1 sample per second; shorter events may leave no trace"


def test_mark_and_note_left_the_page(page: LinkPage) -> None:
    for name in ("mark_button", "markRequested", "note_row", "noteChosen"):
        assert not hasattr(page, name)
    assert "MARK FLICKER" not in [button.text() for button in page.findChildren(TouchButton)]


def test_small_loss_is_not_rounded_to_zero(page: LinkPage) -> None:
    page.apply(snapshot(RxState.LOSS, metrics=replace(NO_METRICS, loss_after_fec=0.0001)))
    assert page.loss_value.value_text() == "<0.1 %"


LOSS_TEXTS = [
    (RxState.DISCONNECTED, DASH, DASH),
    (RxState.STALE, "0.0 %", "5.0 %"),
    (RxState.NO_SIGNAL, "no value", "no value"),
    (RxState.NO_SESSION, DASH, DASH),
    (RxState.ERRORS, DASH, DASH),
    (RxState.NO_OUTPUT, DASH, DASH),
    (RxState.LOSS, "0.0 %", "5.0 %"),
    (RxState.FEC_ACTIVE, "0.0 %", "5.0 %"),
    (RxState.OK, "0.0 %", "5.0 %"),
    (RxState.UNKNOWN, DASH, "5.0 %"),
]


def test_every_state_has_a_loss_case() -> None:
    assert {state for state, _, _ in LOSS_TEXTS} == set(RxState)


@pytest.mark.parametrize(("state", "after", "before"), LOSS_TEXTS)
def test_loss_text_per_state(page: LinkPage, state: RxState, after: str, before: str) -> None:
    page.apply(snapshot(state))
    assert page.loss_value.value_text() == after
    assert loss_cells(page, "loss_after")[0] == after
    assert loss_cells(page, "loss_before")[0] == before
    # Without a number the unit is hidden.
    assert page.loss_value.unit.isHidden() == (not after.endswith("%"))


def test_missing_values_are_dashes(page: LinkPage) -> None:
    snap = snapshot(metrics=NO_METRICS, rssi=(), freq_mhz=None, mcs=None, bw_mhz=None)
    page.apply(snap)
    page.apply(replace(snap, link=replace(snap.link, primary=None)))
    for value in (page.rssi_value, page.loss_value, page.fec_value):
        assert value.value_text() == DASH
        assert value.unit.isHidden()
    assert page.rssi_meter.text() == "no value"
    assert antenna_texts(page) == []
    assert "0" not in page.session_label.full_text


def test_error_count(page: LinkPage) -> None:
    page.apply(snapshot())
    assert page.errors_label.isHidden()
    page.apply(snapshot(RxState.ERRORS, metrics=replace(NO_METRICS, errors=12)))
    assert page.errors_label.text() == "12 errors"
    assert not page.errors_label.isHidden()
    assert theme.RED in page.errors_label.styleSheet()


def test_stale_values_are_dimmed_with_age(page: LinkPage) -> None:
    page.apply(snapshot(RxState.STALE, age_s=7.2))
    assert page.rssi_value.value_text() == "-50 dBm"
    for value in (page.rssi_value, page.loss_value, page.fec_value):
        assert theme.TEXT_DIM in value.value.styleSheet()
    assert page.rssi_meter.isHidden()
    assert page.session_label.full_text.endswith("7 s old")
    assert theme.TEXT_DIM in page.session_label.styleSheet()
    assert page.tag.text() == "STALE 7 s" and not page.tag.isHidden()
    page.apply(snapshot())
    assert theme.TEXT_DIM not in page.rssi_value.value.styleSheet()
    assert not page.rssi_meter.isHidden()
    assert page.tag.isHidden()


def test_disconnected_shows_no_last_values_but_keeps_the_plots(page: LinkPage) -> None:
    page.apply(snapshot(interval_assumed=True))
    page.apply(snapshot(RxState.DISCONNECTED, age_s=7.2, data_seq=2, interval_assumed=True))
    for value in (page.rssi_value, page.loss_value, page.fec_value):
        assert value.value_text() == DASH
    for key in ("loss_after", "loss_before"):
        assert loss_cells(page, key) == (DASH, DASH, DASH)
    assert antenna_texts(page) == []
    assert not any(char.isdigit() for char in page.rssi_stats.text())
    assert page.rssi_meter.isHidden() and page.rssi_meter.fraction() is None
    session = page.session_label.full_text
    assert not any(char.isdigit() for char in session)
    assert "VDM_RS" not in session and "assumed" not in session
    assert page.rssi_plot.series_names() == ("rssi:0:0", "rssi:1:0")
    assert set(page.loss_plot.series_names()) == {"loss_before", "loss_after"}
    assert page.fec_plot.series_names() == ("fec_rec",)
    assert page.tag.text() == "DISCONNECTED 7 s"
    page.apply(snapshot())
    assert page.rssi_value.value_text() == "-50 dBm"
    assert not page.rssi_meter.isHidden()


def test_old_record_without_output_has_no_loss(page: LinkPage) -> None:
    page.apply(snapshot(RxState.STALE, interval={"all": 100, "out": 0}, age_s=7.0))
    assert page.loss_value.value_text() == DASH


@pytest.mark.parametrize("state", [RxState.DISCONNECTED, RxState.STALE])
@pytest.mark.parametrize("live", [RxState.UNKNOWN, RxState.NO_SESSION])
def test_old_record_without_live_loss_has_no_loss(
    page: LinkPage, state: RxState, live: RxState
) -> None:
    # A record without "all" is UNKNOWN; a reported but empty session is NO SESSION.
    snap = snapshot(state, interval={"out": 90} if live is RxState.UNKNOWN else None, age_s=7.0)
    primary = snap.link.primary
    assert primary is not None and primary.rx is not None
    if live is RxState.NO_SESSION:
        primary = replace(primary, rx=replace(primary.rx, session=None))
    page.apply(replace(snap, link=replace(snap.link, primary=primary)))
    assert loss_cells(page, "loss_after")[0] == DASH
    assert loss_cells(page, "loss_before")[0] == DASH


def test_series_and_markers(page: LinkPage) -> None:
    marker = Marker(4, 90.0, 990.0, None)
    page.apply(snapshot(markers=[marker]))
    assert page.rssi_plot.series_names() == ("rssi:0:0", "rssi:1:0")
    assert len(set(page._styles.values())) == 2
    assert set(page.loss_plot.series_names()) == {"loss_before", "loss_after"}
    assert page.fec_plot.series_names() == ("fec_rec",)
    for plot in (page.rssi_plot, page.loss_plot, page.fec_plot):
        assert plot.marker_numbers() == (4,)
    # Only the first row shows flags.
    assert page.rssi_plot._flag_text(4) == "M04"
    page.apply(snapshot(markers=[replace(marker, note="flicker")], data_seq=2))
    assert page.rssi_plot._flag_text(4) == "M04 FLICKER"
    page.apply(snapshot(rssi=(-50,), data_seq=3))
    assert page.rssi_plot.series_names() == ("rssi:0:0",)
    assert page.rssi_plot.marker_numbers() == ()


def test_packet_series_use_their_roles(page: LinkPage) -> None:
    page.apply(snapshot())
    for plot, name in (
        (page.loss_plot, "loss_before"),
        (page.loss_plot, "loss_after"),
        (page.fec_plot, "fec_rec"),
    ):
        pen = plot._series[name].line.opts["pen"]
        assert pen.color().name() == theme.series_style(name).color  # type: ignore[arg-type]


def test_line_sample_equals_the_pen_of_its_series(page: LinkPage) -> None:
    page.apply(snapshot(rssi=(-50, -60, -40)))
    names = ["rssi:2:0", "rssi:0:0", "rssi:1:0"]  # the best first
    shown = [line for line in page.antenna_lines if not line.isHidden()]
    assert [line.text().split()[0] for line in shown] == ["2:0", "0:0", "1:0"]
    for line, name in zip(shown, names, strict=True):
        pen = page.rssi_plot._series[name].line.opts["pen"]
        style = line.sample.style_
        assert style is not None
        assert pen.color().name() == style.color
        assert tuple(pen.dashPattern()) == style.dash
        assert pen.widthF() == style.width


@pytest.mark.parametrize(
    ("rssi", "lines"),
    [
        ((), []),
        ((-50,), ["0:0  -50 dBm"]),
        ((-60, -50, -70), ["1:0  -50 dBm", "0:0  -60 dBm", "2:0  -70 dBm"]),
        (
            (-50, -51, -52, -53, -54, -55, -56, -57),
            ["0:0  -50 dBm", "1:0  -51 dBm", "+6 more antennas"],
        ),
    ],
)
def test_antenna_lines(page: LinkPage, rssi: Sequence[int], lines: list[str]) -> None:
    page.apply(snapshot(rssi=rssi))
    assert antenna_texts(page) == lines
    if lines and lines[-1].startswith("+"):
        assert page.antenna_lines[-1].sample.style_ is None


def test_weak_best_rssi_shows_its_number(page: LinkPage) -> None:
    page.apply(snapshot(rssi=(-97,)))
    assert page.rssi_value.value_text() == "-97 dBm"
    assert page.rssi_meter.text() == ""


def test_remote_address_is_not_displayed(page: LinkPage) -> None:
    snap = snapshot()
    primary = snap.link.primary
    assert primary is not None
    remote = tuple(replace(view, remote_addr=987654) for view in primary.antennas)
    primary = replace(primary, antennas=remote, best=remote[0])
    samples = ((-1.0, 0.0), (-60.0, -60.0))
    plots = replace(snap.link.plots, series={**snap.link.plots.series, "rssi:1:0:987654": samples})
    page.apply(replace(snap, link=replace(snap.link, primary=primary, plots=plots)))
    texts = antenna_texts(page)
    assert texts[0].startswith("0:0 node ") and texts[1].startswith("1:0 node ")
    assert "-60 dBm" in texts[1]
    assert "BEST 0:0 node " in page.session_label.full_text
    label = page.rssi_plot._series["rssi:1:0:987654"].label.toPlainText()
    assert label.startswith("1:0 node ")
    labels = [label.text() for label in page.findChildren(QLabel)]
    assert not any("987654" in text for text in labels)
    assert not any("987654" in text for text in texts)


def test_draws_only_new_data(page: LinkPage, monkeypatch: pytest.MonkeyPatch) -> None:
    drawn: list[str] = []
    original = PlotPanel.set_series

    def spy(self: PlotPanel, name: str, *args: Any, **kwargs: Any) -> None:
        drawn.append(name)
        original(self, name, *args, **kwargs)

    monkeypatch.setattr(PlotPanel, "set_series", spy)
    page.apply(snapshot(data_seq=1))
    assert len(drawn) == 5
    page.apply(snapshot(data_seq=1))
    assert len(drawn) == 5
    page.apply(snapshot(data_seq=2))
    assert len(drawn) == 10


def test_pause(page: LinkPage) -> None:
    page.apply(snapshot(data_seq=1))
    click(page.pause_button)
    assert page.tag.text() == "PAUSED" and not page.tag.isHidden()
    marker = Marker(1, 90.0, 990.0, None)
    page.apply(snapshot(data_seq=2, rssi=(-70,), markers=[marker], window_min=1))
    assert page.rssi_value.value_text() == "-70 dBm"
    assert page.rssi_plot._series["rssi:0:0"].y[-1] == 1.0
    assert page.loss_plot.marker_numbers() == ()
    assert page.rssi_plot.x_range() == (-300, 0)
    click(page.pause_button)
    assert page.tag.isHidden()
    assert page.rssi_plot._series["rssi:0:0"].y[-1] == 2.0
    assert page.fec_plot.marker_numbers() == (1,)
    assert page.loss_plot.x_range() == (-60, 0)
    assert page.fec_plot.x_range() == (-60, 0)


def test_toolbar_signals(page: LinkPage) -> None:
    minutes: list[int] = []
    pressed: list[str] = []
    page.windowChanged.connect(minutes.append)
    page.exportRequested.connect(lambda: pressed.append("export"))
    segments = page.window_segments
    assert [segments.button(i).text() for i in range(3)] == ["1 MIN", "5 MIN", "15 MIN"]
    for index in (0, 2, 1):
        click(segments.button(index))
    assert minutes == [1, 15, 5]
    click(page.export_button)
    assert pressed == ["export"]
    # The snapshot decides which window is shown as selected.
    click(segments.button(2))
    page.apply(snapshot(window_min=1))
    assert segments.current() == 0
    assert segments.button(0).isChecked()


def test_loss_scale(page: LinkPage) -> None:
    page.apply(snapshot(data_seq=1))
    assert page.scale_segments.button(1).text() == "0-20 %"
    assert page.loss_plot.y_range() == (0, 2)
    click(page.scale_segments.button(1))
    assert page.loss_plot.y_range() == (0, 20)
    click(page.scale_segments.button(0))
    assert page.loss_plot.y_range() == (0, 2)


def test_stream_band_follows_the_stream_list(page: LinkPage) -> None:
    """Moved from the shell tests with the stream row (plan ui-signal S6)."""
    snap = snapshot()
    page.apply(with_streams(snap, ()))
    assert page.stream_texts() == []
    assert not page.no_streams_label.isHidden()
    page.apply(with_streams(snap, (stream("video rx"), stream("tunnel rx", "NO SIGNAL"))))
    assert page.stream_texts() == [("video rx", "OK"), ("tunnel rx", "NO SIGNAL")]
    assert page.no_streams_label.isHidden()
    page.apply(with_streams(snap, [stream(f"s{n}") for n in range(5)]))
    assert [name for name, _ in page.stream_texts()] == [f"s{n}" for n in range(5)]
    assert page.stream_pager.isHidden()

    page.apply(with_streams(snap, [stream(f"s{n}") for n in range(6)]))
    assert not page.stream_pager.isHidden()
    assert [name for name, _ in page.stream_texts()] == ["s0", "s1", "s2", "s3"]
    click(page.stream_pager.next_button)
    assert [name for name, _ in page.stream_texts()] == ["s4", "s5"]
    page.apply(with_streams(snap, (stream("video rx"),)))
    assert page.stream_texts() == [("video rx", "OK")]
    assert page.stream_pager.isHidden()


def test_sixty_four_streams_and_long_ids(page: LinkPage) -> None:
    streams = [stream(f"stream number {n} with a long name") for n in range(64)]
    page.apply(with_streams(snapshot(), streams))
    assert page.stream_pager.text() == "1 / 16"
    for _ in range(15):
        click(page.stream_pager.next_button)
    shown = page.stream_texts()
    assert len(shown) == 4
    for name, _ in shown:
        assert name.endswith("\N{HORIZONTAL ELLIPSIS}") and len(name) <= 14


def test_disconnected_shows_disconnected_on_each_stream_badge(page: LinkPage) -> None:
    """Moved from the shell tests with the stream row (plan ui-signal S6)."""
    page.apply(snapshot())
    assert page.stream_texts() == [("video rx", "OK")]
    gone = snapshot(RxState.DISCONNECTED, age_s=7.2, data_seq=2)
    page.apply(with_streams(gone, (stream("video rx", "DISCONNECTED"),)))
    assert page.stream_texts() == [("video rx", "DISCONNECTED")]
    page.apply(snapshot(RxState.DISCONNECTED, age_s=7.2, data_seq=3))
    assert page.stream_texts() == [("video rx", "DISCONNECTED")]


def assert_fits(page: QWidget) -> None:
    for child in page.findChildren(QWidget):
        if child.isVisible():
            corner = child.mapTo(page, QPoint(0, 0))
            assert corner.x() >= 0 and corner.y() >= 0
            assert corner.x() + child.width() <= page.width(), child
            assert corner.y() + child.height() <= page.height(), child
    for label in page.findChildren(QLabel):
        if label.isVisible() and label.sizePolicy().horizontalPolicy() != Ignored:
            assert label.width() >= label.sizeHint().width(), label.text()
            assert label.height() >= label.sizeHint().height(), label.text()
    for button in page.findChildren(TouchButton):
        if button.isVisible():
            assert button.width() >= 48 and button.height() >= 48
            assert button.width() >= button.sizeHint().width(), button.text()


@pytest.mark.parametrize(
    ("state", "streams"),
    [
        (RxState.OK, 5),
        (RxState.NO_SIGNAL, 64),
        (RxState.STALE, 6),
        (RxState.DISCONNECTED, 0),
    ],
)
def test_fits_minimum_size(
    themed: None, page: LinkPage, cfg: Config, state: RxState, streams: int
) -> None:
    snap = snapshot(
        state,
        metrics=RxMetrics(1.0, 0.999, 12345, 99, 88_250_000.0, 1.0, True),
        rssi=(-50, -60, -70, -80, -90, -100, -101, -102),
        markers=[Marker(1000, 99.0, 999.0, "artifact")],
        interval_assumed=True,
        age_s=1234.0 if state in (RxState.STALE, RxState.DISCONNECTED) else 0.5,
    )
    states = list(RxState)
    views = [stream(f"stream {n} long id", states[n % len(states)]) for n in range(streams)]
    page.apply(with_streams(snap, views))
    page.resize(cfg.ui.min_width, PAGE_PX)
    page.show()
    QApplication.processEvents()
    assert (page.width(), page.height()) == (1280, PAGE_PX)
    assert_fits(page)
    rssi, loss, fec = plot_areas(page)
    assert rssi >= 150 and loss >= 125 and fec >= 60, (rssi, loss, fec)
    assert page.tag.isVisible() == (state in (RxState.STALE, RxState.DISCONNECTED))
    # Extra height goes to the plots.
    page.resize(1280, 900)
    QApplication.processEvents()
    bigger = plot_areas(page)
    assert all(new > old for new, old in zip(bigger, (rssi, loss, fec), strict=True))
