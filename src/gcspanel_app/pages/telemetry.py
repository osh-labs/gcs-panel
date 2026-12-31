"""Telemetry page: armed state, MAVLink sources, and the message inspector. Display only."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime
from typing import Literal

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics, QResizeEvent
from PySide6.QtWidgets import (
    QButtonGroup,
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

ROWS_PER_PAGE = 5
SOURCES_PER_PAGE = 2  # two lines each, as high as the radio panel
DETAIL_LINES = 8
_DETAIL_CHARS = 38
_SUMMARY_FIELDS = 8
# Used only where a wide font leaves no room, so that no digits are cut.
_ABBREVIATIONS = ((" events", " ev"), (" messages", " msg"))

NOT_AVAILABLE = "telemetry not available"
_PRESS_A_ROW = "Press a row to see its fields"

type _Filter = Literal["all", "vehicle", "radio", "other"]
type _Entry = InspectorRow | MavMessage

_FILTERS: tuple[tuple[str, _Filter], ...] = (
    ("All", "all"),
    ("Vehicle", "vehicle"),
    ("Radio", "radio"),
    ("Other", "other"),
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
    """Shows the last snapshot it was given. Pause freezes the table, the log, and the detail."""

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

        self._unavailable = _label()
        self._unavailable.setText(NOT_AVAILABLE)
        self._unavailable.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._body = QWidget()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._unavailable)
        outer.addWidget(self._body)

        layout = QVBoxLayout(self._body)
        layout.setContentsMargins(*(theme.SPACING_PX,) * 4)
        layout.setSpacing(theme.SPACING_PX)
        self._armed = StateBadge()
        self._listener = StateBadge()
        layout.addWidget(self._armed)
        self._listener_text = _ElidedLabel()
        _set_dim(self._listener_text, True)
        listener = QHBoxLayout()
        listener.setSpacing(theme.SPACING_PX)
        self._listener.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        listener.addWidget(self._listener)
        listener.addWidget(self._listener_text, 1)
        layout.addLayout(listener)
        layout.addLayout(self._build_sources())
        layout.addLayout(self._build_controls())
        self._note = _label(dim=True)
        layout.addWidget(self._note)
        layout.addLayout(self._build_table(), 1)
        self.apply_telemetry(None)

    # Construction

    def _build_sources(self) -> QHBoxLayout:
        sources, sources_layout = _panel()
        self._source_labels = [_ElidedLabel(abbreviate=True) for _ in range(SOURCES_PER_PAGE)]
        text = QVBoxLayout()
        text.setSpacing(0)
        for label in self._source_labels:
            text.addWidget(label)
        text.addStretch(1)
        self._source_button = TouchButton()
        self._source_button.clicked.connect(self._next_sources)
        row = QHBoxLayout()
        row.addLayout(text, 1)
        row.addWidget(self._source_button)
        sources_layout.addLayout(row)

        radio, radio_layout = _panel()
        self._radio_title = _ElidedLabel(bold=True)
        self._radio_stats = _ElidedLabel(abbreviate=True)
        self._radio_signal = _ElidedLabel()
        self._radio_flags = _ElidedLabel()
        for label in (
            self._radio_title,
            self._radio_stats,
            self._radio_signal,
            self._radio_flags,
        ):
            radio_layout.addWidget(label)

        layout = QHBoxLayout()
        layout.setSpacing(theme.SPACING_PX)
        layout.addWidget(sources, 1)
        layout.addWidget(radio, 1)
        return layout

    def _build_controls(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        layout.setSpacing(theme.SPACING_PX)
        self._filter_group = QButtonGroup(self)
        self._filter_buttons: dict[str, TouchButton] = {}
        for text, value in _FILTERS:
            button = _toggle(text, self._filter_group)
            button.clicked.connect(lambda _=False, v=value: self._set_filter(v))
            self._filter_buttons[value] = button
            layout.addWidget(button)
        self._filter_buttons["all"].setChecked(True)
        layout.addStretch(1)

        self._view_group = QButtonGroup(self)
        self._types_button = _toggle("Types", self._view_group)
        self._log_button = _toggle("Log", self._view_group)
        self._types_button.setChecked(True)
        self._types_button.clicked.connect(lambda: self._set_log_view(False))
        self._log_button.clicked.connect(lambda: self._set_log_view(True))
        layout.addWidget(self._types_button)
        layout.addWidget(self._log_button)
        layout.addStretch(1)

        self._pause = TouchButton("Pause")
        self._pause.setCheckable(True)
        self._pause.toggled.connect(self._set_paused)
        layout.addWidget(self._pause)
        layout.addStretch(1)

        self._pager = Pager()
        self._pager.pageChanged.connect(self._refresh_rows)
        layout.addWidget(self._pager)
        return layout

    def _build_table(self) -> QHBoxLayout:
        rows = QVBoxLayout()
        rows.setSpacing(theme.SPACING_PX // 2)
        self._rows: list[_RowButton] = []
        for index in range(ROWS_PER_PAGE):
            row = _RowButton()
            # On press, not on release: the log may move between the two.
            row.pressed.connect(lambda i=index: self._select(i))
            self._rows.append(row)
            rows.addWidget(row)
        rows.addStretch(1)
        self._detail = _DetailPanel()
        layout = QHBoxLayout()
        layout.setSpacing(theme.SPACING_PX)
        layout.addLayout(rows, 1)
        layout.addWidget(self._detail)
        return layout

    # Input

    def apply_telemetry(self, tel: TelemetrySnapshot | None) -> None:
        self._unavailable.setVisible(tel is None)
        self._body.setVisible(tel is not None)
        if tel is None:
            return
        self._live = tel.inspector
        self._armed.set_state(tel.armed.state.value, _armed_detail(tel.armed, self._stale_s))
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
        self._pager.set_page(0)
        self._refresh_table()

    def _set_paused(self, paused: bool) -> None:
        self._pause.setText("Resume" if paused else "Pause")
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
            self._refresh_detail()

    # Header and sources

    def _show_listener(self, tel: TelemetrySnapshot) -> None:
        self._listener.set_state("OK" if tel.listener_ok else "FAIL")
        parts = [f"MAVLink listener: {tel.datagrams} datagrams"]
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
        pages = max(1, -(-len(sources) // SOURCES_PER_PAGE))
        self._source_page %= pages
        first = self._source_page * SOURCES_PER_PAGE
        shown = sources[first : first + SOURCES_PER_PAGE]
        for index, label in enumerate(self._source_labels):
            if index < len(shown):
                source = shown[index]
                title = f"{_ROLE_TEXT[source.role]} {_source(source)}"
                label.show_lines(f"{title}: received {source.received}", _gaps(source))
            else:
                label.show_text("" if sources or index else "no MAVLink source received")
        self._source_button.setText(f"More {self._source_page + 1} / {pages}")
        self._source_button.setVisible(pages > 1)

    def _show_radio(self, snap: InspectorSnapshot) -> None:
        source = next((s for s in snap.sources if s.role == "radio"), None)
        radio = snap.radio
        title = _ROLE_TEXT["radio"]
        if source is not None:
            title += f" {_source(source)}"
        if radio is not None:
            title += f": {_age(radio.age_s, self._stale_s)}"
        self._radio_title.show_text(title)
        self._radio_stats.show_text(
            "nothing received" if source is None else f"received {source.received}, {_gaps(source)}"
        )
        self._radio_signal.show_text("" if radio is None else _signal_text(radio))
        self._radio_flags.show_text("" if radio is None else _flags_text(radio))
        stale = radio is not None and radio.age_s > self._stale_s
        for label in (self._radio_signal, self._radio_flags):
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
        self._note.setText(self._note_text(snap))
        self._refresh_rows()
        self._refresh_detail()

    def _note_text(self, snap: InspectorSnapshot) -> str:
        count = len(self._entries)
        if self._log_view:
            text = f"Log, newest first: {count} messages"
        else:
            text = f"Message types: {count}"
            if snap.dropped_rows:
                text += f", {snap.dropped_rows} more not shown (row limit)"
        if self._pause.isChecked():
            text = f"PAUSED, values are frozen and not current. {text}"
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
            if isinstance(entry, MavMessage):
                row.show_entry(entry, "", _clock(entry.t_utc), self._field_items(entry), paused)
            else:
                row.show_entry(
                    entry,
                    f"{entry.rate_hz:.1f} Hz",
                    _age(entry.age_s, self._stale_s),
                    self._field_items(entry),
                    paused or entry.age_s > self._stale_s,
                )

    def _refresh_detail(self) -> None:
        selected = self._selected
        entry: _Entry | None = None
        if isinstance(selected, MavMessage):
            entry = selected
        elif selected is not None and self._shown is not None:
            entry = next((r for r in self._shown.rows if _key(r) == selected), None)
        if entry is None:
            self._detail.show_text(_PRESS_A_ROW, "", (), True)
            return
        if isinstance(entry, MavMessage):
            info = f"{_source(entry)}, logged {_clock(entry.t_utc)} UTC"
            dim = False
        else:
            info = f"{_source(entry)}, {_age(entry.age_s, self._stale_s)}"
            dim = self._pause.isChecked() or entry.age_s > self._stale_s
        lines = [f"{name}: {value}" for name, value in self._field_items(entry)]
        self._detail.show_text(entry.name, info, lines, dim)

    def _field_items(self, entry: _Entry) -> list[tuple[str, str]]:
        injected = entry.name == "RADIO_STATUS" and (entry.sysid, entry.compid) == self._radio_id
        names: Mapping[str, str] = _INJECTED_NAMES if injected else {}
        return [(names.get(k, k), _value(v)) for k, v in entry.fields.items()]


class _ElidedLabel(QLabel):
    """Text that never widens its parent, whatever the font. The full text is kept.

    With `abbreviate`, a line that does not fit is abbreviated first, and cut only after that.
    Do not use it for received text, which must be shown as it came.
    """

    def __init__(self, *, bold: bool = False, abbreviate: bool = False) -> None:
        super().__init__()
        self.full_text = ""
        self._abbreviations = _ABBREVIATIONS if abbreviate else ()
        self.setFont(theme.body_font(bold=bold))
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        # An empty label can be lower than one with text.
        self.setMinimumHeight(theme.lines_height(self.fontMetrics(), 1))

    def show_text(self, text: str) -> None:
        self.show_lines(text)

    def show_lines(self, *lines: str) -> None:
        self.full_text = "\n".join(" ".join(line.split()) for line in lines)
        self._elide()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        self.setText("\n".join(self._fit(line) for line in self.full_text.split("\n")))

    def _fit(self, line: str) -> str:
        metrics = self.fontMetrics()
        if metrics.size(0, line).width() > self.width():
            for word, short in self._abbreviations:
                line = line.replace(word, short)
        return metrics.elidedText(line, Qt.TextElideMode.ElideRight, self.width())


class _RowButton(TouchButton):
    """One message: name, source, rate, and age or time, with the first fields below."""

    def __init__(self) -> None:
        super().__init__()
        self.name = _ElidedLabel(bold=True)
        self.source = _label()
        self.rate = _label()
        self.when = _label()
        self.fields = _ElidedLabel()
        layout = QGridLayout(self)
        margin = theme.SPACING_PX
        layout.setContentsMargins(margin, margin // 2, margin, margin // 2)
        layout.setHorizontalSpacing(margin)
        layout.setVerticalSpacing(0)
        layout.setColumnStretch(0, 1)
        layout.addWidget(self.name, 0, 0)
        for column, (label, widest) in enumerate(
            ((self.source, "255/255"), (self.rate, "9999.9 Hz"), (self.when, "STALE, 999 min ago")),
            start=1,
        ):
            # Fixed columns, so that the numbers do not move while they change.
            label.setMinimumWidth(label.fontMetrics().horizontalAdvance(widest))
            label.setAlignment(Qt.AlignmentFlag.AlignRight)
            layout.addWidget(label, 0, column)
        layout.addWidget(self.fields, 1, 0, 1, 4)
        for child in (self.name, self.source, self.rate, self.when, self.fields):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setMinimumSize(self.minimumSize().expandedTo(layout.minimumSize()))
        policy = self.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.setSizePolicy(policy)

    def show_entry(
        self,
        entry: _Entry,
        rate: str,
        when: str,
        fields: Sequence[tuple[str, str]],
        dim: bool,
    ) -> None:
        self.name.show_text(entry.name)
        self.source.setText(_source(entry))
        self.rate.setText(rate)
        self.when.setText(when)
        self.fields.show_text(" ".join(f"{k}={v}" for k, v in fields[:_SUMMARY_FIELDS]))
        for label in (self.name, self.source, self.rate, self.when, self.fields):
            _set_dim(label, dim)
        self.setAccessibleName(f"{entry.name} {_source(entry)} {rate} {when}")


class _DetailPanel(QFrame):
    """All fields of one message, wrapped and paged."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("tile")
        self.title = _ElidedLabel(bold=True)
        self.info = _label(dim=True)
        self.text = _label()
        self.text.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.pager = Pager()
        self.pager.pageChanged.connect(self._refresh)
        self._lines: tuple[str, ...] = ()
        metrics = self.text.fontMetrics()
        self._text_width = metrics.horizontalAdvance("0" * _DETAIL_CHARS)
        self.text.setFixedWidth(self._text_width)
        self.text.setMinimumHeight(theme.lines_height(metrics, DETAIL_LINES))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*(theme.SPACING_PX,) * 4)
        layout.setSpacing(0)
        layout.addWidget(self.title)
        layout.addWidget(self.info)
        layout.addWidget(self.text, 1)
        layout.addWidget(self.pager)

    def reset_page(self) -> None:
        self.pager.set_page(0)

    def show_text(self, title: str, info: str, lines: Sequence[str], dim: bool) -> None:
        self.title.show_text(title)
        self.info.setText(info)
        metrics = self.text.fontMetrics()
        self._lines = tuple(p for line in lines for p in _wrap(line, metrics, self._text_width))
        _set_dim(self.text, dim)
        self.pager.set_page_count(-(-len(self._lines) // DETAIL_LINES))
        self._refresh()

    def _refresh(self) -> None:
        first = self.pager.page() * DETAIL_LINES
        self.text.setText("\n".join(self._lines[first : first + DETAIL_LINES]))


def _label(*, bold: bool = False, dim: bool = False) -> QLabel:
    label = QLabel()
    label.setFont(theme.body_font(bold=bold))
    label.setTextFormat(Qt.TextFormat.PlainText)
    _set_dim(label, dim)
    return label


def _panel() -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("tile")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(*(theme.SPACING_PX,) * 4)
    layout.setSpacing(0)
    return frame, layout


def _toggle(text: str, group: QButtonGroup) -> TouchButton:
    button = TouchButton(text)
    button.setCheckable(True)
    group.addButton(button)
    return button


def _set_dim(label: QLabel, dim: bool) -> None:
    sheet = f"color: {theme.TEXT_DIM if dim else theme.TEXT};"
    if label.styleSheet() != sheet:  # restyling is slow, and most updates change nothing
        label.setStyleSheet(sheet)


def _key(row: InspectorRow) -> tuple[int, int, str]:
    return row.sysid, row.compid, row.name


def _source(item: _Entry | SourceStats) -> str:
    return f"{item.sysid}/{item.compid}"


def _gaps(source: SourceStats) -> str:
    return f"MAVLink gaps: {source.gap_events} events, {source.gap_messages} messages"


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
        f"RSSI {_dbm(radio.rssi_dbm)}, remote RSSI {_dbm(radio.remrssi_dbm)}, "
        f"noise {_dbm(radio.noise_dbm)}"
    )


def _flags_text(radio: RadioStatusView) -> str:
    lost = "YES" if radio.link_lost else "no"
    jammed = "YES" if radio.link_jammed else "no"
    return (
        f"link lost: {lost}, link jammed: {jammed}, rxerrors {radio.rxerrors}, fixed {radio.fixed}"
    )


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
