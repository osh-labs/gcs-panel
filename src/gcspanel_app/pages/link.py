"""Link page: toolbar, one panel with three plot rows that share one time axis, and a band below.

Each plot row has a rail of 264 px at its left, which holds the values and is the legend of
the plot. The band holds the state of each stream and the session line.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Literal

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPaintEvent, QPen, QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from gcspanel.config import Config
from gcspanel.engine import EngineSnapshot
from gcspanel.monitor import LinkSnapshot, PlotData, StreamView, antenna_series
from gcspanel.wfb.history import WindowStats
from gcspanel.wfb.model import RxState, rx_state
from gcspanel_app import theme
from gcspanel_app.widgets import PlotPanel, StateBadge, TouchButton
from gcspanel_app.widgets.labels import ElidedLabel, set_dim, text_label
from gcspanel_app.widgets.meter import SegmentMeter
from gcspanel_app.widgets.pager import Pager
from gcspanel_app.widgets.segments import Segments

RESOLUTION_NOTE = "1 sample per second; shorter events may leave no trace"
NO_SIGNAL_LOSS = "no value"
NO_STREAMS = "No stream has sent a record."
# At most this many antenna lines in the rail, so that it keeps its height.
MAX_ANTENNA_LINES = 3
STREAMS_PER_PAGE = 5
STREAMS_PER_PAGE_WITH_PAGER = 4

TOOLBAR_PX = 56
RAIL_PX = 264
BAND_PX = 74
BAND_UPPER_PX = 40
BAND_LOWER_PX = 32
# Height ratio of the three rows. The last one also holds the time labels, in a row of 30 px.
ROW_RATIOS = (200, 176, 104 + 30)
_RAIL_PADDING_PX = 12
_RAIL_GAP_PX = 4
_SAMPLE_PX = 24
_STREAM_ID_CHARS = 10

type Role = Literal["loss_before", "loss_after", "fec_rec"]

_NO_STATS = WindowStats(None, None, None, None, 0)
# PRD 6.2: these states show no loss value, whatever the record holds.
_NO_LOSS_STATES = (RxState.NO_SESSION, RxState.ERRORS, RxState.NO_OUTPUT)
_NO_OLD_LOSS_STATES = (*_NO_LOSS_STATES, RxState.NO_SIGNAL, RxState.UNKNOWN)


class LineSample(QWidget):
    """A short line in the style of a plot series, so that the rail is the legend."""

    def __init__(self) -> None:
        super().__init__()
        self.style_: theme.SeriesStyle | None = None
        self.setFixedSize(_SAMPLE_PX, 12)

    def set_style(self, style: theme.SeriesStyle | None) -> None:
        self.style_ = style
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        if self.style_ is None:
            return
        painter = QPainter(self)
        pen = QPen(QColor(self.style_.color), self.style_.width)
        if self.style_.dash:
            pen.setDashPattern(list(self.style_.dash))
        painter.setPen(pen)
        y = self.height() / 2
        painter.drawLine(QPointF(0, y), QPointF(self.width(), y))
        painter.end()


class RailValue(QWidget):
    """The large value of a rail with its unit. The unit is hidden without a value."""

    def __init__(self, unit: str = "") -> None:
        super().__init__()
        self.value = text_label(theme.NO_VALUE, font=theme.value_mid_font())
        self.unit = text_label(unit, dim=True, font=theme.label_font())
        self._unit = unit
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.SPACING_PX)
        row.addWidget(self.value, 0, Qt.AlignmentFlag.AlignBottom)
        row.addWidget(self.unit, 0, Qt.AlignmentFlag.AlignBottom)
        row.addStretch(1)
        self.unit.hide()

    def set_text(self, text: str, *, dim: bool = False) -> None:
        """A text that ends with the unit shows the number large and the unit beside it."""
        suffix = f" {self._unit}"
        number = text[: -len(suffix)] if self._unit and text.endswith(suffix) else text
        self.value.setText(number)
        self.unit.setVisible(bool(self._unit) and number != text)
        set_dim(self.value, dim or number == theme.NO_VALUE)

    def value_text(self) -> str:
        """The value as one text, with the unit when it is shown."""
        if self.unit.isHidden():
            return self.value.text()
        return f"{self.value.text()} {self._unit}"


class _Rail(QFrame):
    def __init__(self, number: int, title: str) -> None:
        super().__init__()
        self.setFixedWidth(RAIL_PX)
        self.setObjectName("rail")
        self.setStyleSheet(
            f"QFrame#rail {{ background: {theme.SURFACE}; border: none;"
            f" border-right: 1px solid {theme.DIVIDER}; }}"
        )
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(
            _RAIL_PADDING_PX, theme.SPACING_PX, _RAIL_PADDING_PX, theme.SPACING_PX
        )
        self.body.setSpacing(_RAIL_GAP_PX)
        head = QHBoxLayout()
        head.setSpacing(theme.SPACING_PX)
        badge = text_label(f"{number:02d}", font=theme.small_font(bold=True))
        badge.setStyleSheet(
            f"background: {theme.BADGE}; color: {theme.BACKGROUND};"
            f" border-radius: {theme.RADIUS_PX}px; padding: 0px 6px;"
        )
        head.addWidget(badge)
        self.title_label = text_label(title, font=theme.title_font())
        head.addWidget(self.title_label)
        head.addStretch(1)
        self.body.addLayout(head)


class _AntennaLine(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.sample = LineSample()
        self.label = ElidedLabel(font=theme.small_font())
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.SPACING_PX)
        row.addWidget(self.sample, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.label, 1)

    def text(self) -> str:
        return self.label.full_text


class _LowerRow(QWidget):
    """The session line and the resolution note. The note is elided first."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(BAND_LOWER_PX)
        self.session = ElidedLabel(font=theme.label_font())
        self.note = ElidedLabel(dim=True, font=theme.small_font())
        self.note.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.note.show_text(RESOLUTION_NOTE)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.SPACING_PX * 2)
        row.addWidget(self.session, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.note, 1, Qt.AlignmentFlag.AlignVCenter)
        self._text = ""

    def set_session(self, text: str) -> None:
        self._text = text
        self._fit()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        needed = self.session.fontMetrics().horizontalAdvance(" ".join(self._text.split())) + 2
        self.session.setFixedWidth(max(1, min(needed, self.width())))
        self.session.show_text(self._text)


class LinkPage(QWidget):
    windowChanged = Signal(int)
    exportRequested = Signal()

    def __init__(self, cfg: Config, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cfg = cfg
        self._plots: PlotData | None = None
        self._drawn_seq: int | None = None
        self._styles: dict[str, int] = {}
        self._nodes: dict[str, int] = {}  # remote receiver address: number shown instead of it
        self._stale_text = ""
        self._streams: tuple[StreamView, ...] = ()

        layout = QVBoxLayout(self)
        layout.setSpacing(theme.SPACING_PX)
        layout.setContentsMargins(*(theme.SPACING_PX,) * 4)
        layout.addWidget(self._build_toolbar())
        layout.addWidget(self._build_plots(), 1)
        layout.addWidget(self._build_band())
        self._apply_scale(0)

    def apply(self, snap: EngineSnapshot) -> None:
        link = snap.link
        self._apply_values(link)
        self._apply_streams(link.streams)
        # The selected segment is the window in use, not the window asked for.
        minutes = round(link.plots.window_s / 60)
        if minutes in self._windows:
            self.window_segments.set_current(self._windows.index(minutes))
        labels = {
            marker.number: f"M{marker.number:02d}"
            + (f" {marker.note.upper()}" if marker.note else "")
            for marker in link.markers
        }
        self.rssi_plot.set_marker_labels(labels)
        self._plots = link.plots
        self._apply_tag()
        self._draw()

    # Build

    def _build_toolbar(self) -> QWidget:
        bar = QWidget()
        bar.setFixedHeight(TOOLBAR_PX)
        self.pause_button = TouchButton("PAUSE")
        self.pause_button.setCheckable(True)
        self.pause_button.toggled.connect(self._on_paused)
        self.export_button = TouchButton("EXPORT")
        self.export_button.clicked.connect(lambda: self.exportRequested.emit())
        self.tag = text_label(font=theme.label_font(bold=True))
        self.tag.setStyleSheet(
            f"color: {theme.BACKGROUND}; background: {theme.YELLOW};"
            f" border-radius: {theme.RADIUS_PX}px; padding: 4px 8px;"
        )
        self.tag.hide()
        plots = self._cfg.plots
        self.scale_segments = Segments(["AUTO", f"0-{plots.loss_fixed_pct:g} %"])
        self.scale_segments.chosen.connect(self._apply_scale)
        self._windows = tuple(plots.windows_min)
        self.window_segments = Segments([f"{minutes} MIN" for minutes in self._windows])
        if plots.default_window_min in self._windows:
            self.window_segments.set_current(self._windows.index(plots.default_window_min))
        self.window_segments.chosen.connect(
            lambda index: self.windowChanged.emit(self._windows[index])
        )

        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.SPACING_PX)
        row.addWidget(self.pause_button)
        row.addWidget(self.export_button)
        row.addWidget(self.tag)
        row.addStretch(1)
        row.addWidget(text_label("LOSS SCALE", dim=True, font=theme.label_font(bold=True)))
        row.addWidget(self.scale_segments)
        row.addSpacing(theme.SPACING_PX)
        row.addWidget(text_label("WINDOW", dim=True, font=theme.label_font(bold=True)))
        row.addWidget(self.window_segments)
        return bar

    def _build_plots(self) -> QWidget:
        frame = QFrame()
        frame.setObjectName("plots")
        frame.setStyleSheet(
            f"QFrame#plots {{ background: {theme.BACKGROUND}; border: 1px solid {theme.BORDER};"
            f" border-radius: {theme.RADIUS_PX}px; }}"
        )
        plots = self._cfg.plots
        self.rssi_plot = PlotPanel("RSSI", "dBm", strip=True, flags=True, time_axis=False)
        self.rssi_plot.set_y_range(plots.rssi_min_dbm, plots.rssi_max_dbm)
        self.loss_plot = PlotPanel("PACKET LOSS", "%", strip=True, flags=False, time_axis=False)
        self.fec_plot = PlotPanel("FEC RECOVERED", "pkt", strip=True, flags=False)
        self.fec_plot.set_y_auto(1.0)
        self.rssi_plot.link_x(self.loss_plot)
        self.rssi_plot.link_x(self.fec_plot)
        self.rssi_plot.set_window(plots.default_window_min * 60.0)

        column = QVBoxLayout(frame)
        column.setContentsMargins(1, 1, 1, 1)
        column.setSpacing(0)
        for rail, plot, ratio in zip(
            (self._build_rssi_rail(), self._build_loss_rail(), self._build_fec_rail()),
            (self.rssi_plot, self.loss_plot, self.fec_plot),
            ROW_RATIOS,
            strict=True,
        ):
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(0)
            row.addWidget(rail)
            row.addWidget(plot, 1)
            column.addLayout(row, ratio)
        return frame

    def _build_rssi_rail(self) -> QWidget:
        rail = _Rail(1, "RSSI")
        self.rssi_value = RailValue("dBm")
        plots = self._cfg.plots
        self.rssi_meter = SegmentMeter(plots.rssi_min_dbm, plots.rssi_max_dbm)
        policy = self.rssi_meter.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.rssi_meter.setSizePolicy(policy)
        rail.body.addWidget(self.rssi_value)
        rail.body.addWidget(self.rssi_meter)
        lines = QVBoxLayout()
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(0)
        self.antenna_lines = [_AntennaLine() for _ in range(MAX_ANTENNA_LINES)]
        for line in self.antenna_lines:
            policy = line.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            line.setSizePolicy(policy)
            line.hide()
            lines.addWidget(line)
        rail.body.addLayout(lines)
        self.rssi_stats = text_label(font=theme.small_font())
        set_dim(self.rssi_stats, True)
        rail.body.addWidget(self.rssi_stats)
        rail.body.addStretch(1)
        return rail

    def _build_loss_rail(self) -> QWidget:
        rail = _Rail(2, "PACKET LOSS")
        self.loss_value = RailValue("%")
        rail.body.addWidget(self.loss_value)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(theme.SPACING_PX)
        grid.setVerticalSpacing(0)
        for column, text in enumerate(("", "NOW", "PEAK", "AVG")):
            grid.addWidget(text_label(text, dim=True, font=theme.small_font(bold=True)), 0, column)
        self.loss_cells: dict[str, tuple[QLabel, QLabel, QLabel]] = {}
        for row, (name, key) in enumerate((("POST", "loss_after"), ("PRE", "loss_before")), 1):
            grid.addWidget(text_label(name, dim=True, font=theme.small_font(bold=True)), row, 0)
            cells = tuple(text_label(font=theme.small_font()) for _ in range(3))
            for column, cell in enumerate(cells, 1):
                grid.addWidget(cell, row, column)
            self.loss_cells[key] = (cells[0], cells[1], cells[2])
        grid.setColumnStretch(4, 1)
        rail.body.addLayout(grid)
        self.errors_label = text_label(font=theme.small_font(bold=True))
        self.errors_label.setStyleSheet(f"color: {theme.RED};")
        policy = self.errors_label.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.errors_label.setSizePolicy(policy)
        self.errors_label.hide()
        rail.body.addWidget(self.errors_label)
        rail.body.addStretch(1)
        return rail

    def _build_fec_rail(self) -> QWidget:
        rail = _Rail(3, "FEC RECOVERED")
        self.fec_value = RailValue()
        self.fec_peak = text_label(font=theme.small_font())
        set_dim(self.fec_peak, True)
        rail.body.addWidget(self.fec_value)
        rail.body.addWidget(self.fec_peak)
        rail.body.addStretch(1)
        return rail

    def _build_band(self) -> QWidget:
        band = QFrame()
        band.setObjectName("band")
        band.setFixedHeight(BAND_PX)
        band.setStyleSheet(
            f"QFrame#band {{ background: {theme.SURFACE}; border: 1px solid {theme.BORDER};"
            f" border-radius: {theme.RADIUS_PX}px; }}"
        )
        upper = QWidget()
        upper.setFixedHeight(BAND_UPPER_PX)
        self._streams_row = QHBoxLayout(upper)
        self._streams_row.setContentsMargins(0, 0, 0, 0)
        self._streams_row.setSpacing(theme.SPACING_PX)
        self.stream_badges: list[StateBadge] = []
        for _ in range(STREAMS_PER_PAGE):
            badge = StateBadge()
            badge.set_small(True)
            badge.hide()
            self.stream_badges.append(badge)
            self._streams_row.addWidget(badge, 1)
        self.no_streams_label = text_label(NO_STREAMS, dim=True, font=theme.label_font())
        self._streams_row.addWidget(self.no_streams_label, 1)
        self._lower = _LowerRow()
        self.session_label = self._lower.session
        self.note_label = self._lower.note
        self.stream_pager = Pager()
        self.stream_pager.hide()
        self.stream_pager.pageChanged.connect(lambda _page: self._draw_streams())

        rows = QVBoxLayout()
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(0)
        rows.addWidget(upper)
        rows.addWidget(self._lower)
        outer = QHBoxLayout(band)
        outer.setContentsMargins(_RAIL_PADDING_PX, 1, _RAIL_PADDING_PX, 1)
        outer.setSpacing(theme.SPACING_PX)
        outer.addLayout(rows, 1)
        outer.addWidget(self.stream_pager, 0, Qt.AlignmentFlag.AlignVCenter)
        return band

    # Values

    def _apply_values(self, link: LinkSnapshot) -> None:
        view = link.primary
        gone = view is not None and view.state == RxState.DISCONNECTED
        old = view is None or gone or view.state == RxState.STALE
        age: list[str] = []
        if old and view is not None and (view.rx or view.tx) and view.age_s is not None:
            age = [f"{view.age_s:.0f} s"]
        self._stale_text = " ".join([view.state, *age]) if old and view is not None else ""
        if gone:  # PRD 6.2: no last values. Only the plots keep the history, with its age.
            link = _without_values(link)
            view, age = None, []
        metrics = None if view is None else view.metrics
        best = None if view is None else view.best
        stats = link.plots.stats

        rssi = None if best is None else best.entry.rssi_avg
        self.rssi_value.set_text(_with_unit(rssi, "dBm"), dim=old)
        self.rssi_meter.set_value(rssi)
        self.rssi_meter.setVisible(not old)  # the meter cannot be dimmed
        self._apply_antennas(view, old)
        window = stats["best_rssi"]
        self.rssi_stats.setText(
            f"MIN {_number(window.minimum)}  AVG {_number(window.average)}"
            f"  MAX {_number(window.maximum)}"
        )

        self.loss_value.set_text(
            _loss_text(view, None if metrics is None else metrics.loss_after_fec), dim=old
        )
        for key, loss in (
            ("loss_after", None if metrics is None else metrics.loss_after_fec),
            ("loss_before", None if metrics is None else metrics.loss_before_fec),
        ):
            now, peak, average = self.loss_cells[key]
            now.setText(_loss_text(view, loss))
            peak.setText(_percent(stats[key].maximum))
            average.setText(_percent(stats[key].average))
            for cell in (now, peak, average):
                set_dim(cell, old)
        errors = 0 if metrics is None else metrics.errors
        self.errors_label.setText(f"{errors} errors" if errors else "")
        self.errors_label.setVisible(bool(errors))

        self.fec_value.set_text(
            _number(None if metrics is None else metrics.fec_recovered), dim=old
        )
        self.fec_peak.setText(f"PEAK {_number(stats['fec_rec'].maximum)}")

        age_text = [f"{view_age} old" for view_age in age]
        self._lower.set_session("   ".join([*self._session_parts(link), *age_text]))
        set_dim(self.session_label, old)

    def _apply_antennas(self, view: StreamView | None, old: bool) -> None:
        antennas = [] if view is None else list(view.antennas)
        if view is not None and view.best in antennas:
            antennas.remove(view.best)
            antennas.insert(0, view.best)
        shown = antennas[:MAX_ANTENNA_LINES]
        rows: list[tuple[str, theme.SeriesStyle | None]] = []
        for item in shown:
            name = antenna_series(item)[0]
            rows.append(
                (
                    f"{self._antenna_label(name)}  {_number(item.entry.rssi_avg)} dBm",
                    theme.series_pen(self._style_index(name)),
                )
            )
        if len(antennas) > MAX_ANTENNA_LINES:
            more = len(antennas) - MAX_ANTENNA_LINES + 1
            rows[-1] = (f"+{more} more antennas", None)
        for index, line in enumerate(self.antenna_lines):
            if index < len(rows):
                text, style = rows[index]
                line.label.show_text(text)
                set_dim(line.label, old)
                line.sample.set_style(style)
                line.show()
            else:
                line.label.show_text("")
                line.sample.set_style(None)
                line.hide()

    def _apply_streams(self, streams: tuple[StreamView, ...]) -> None:
        self._streams = streams
        self._draw_streams()

    def _draw_streams(self) -> None:
        paged = len(self._streams) > STREAMS_PER_PAGE
        size = STREAMS_PER_PAGE_WITH_PAGER if paged else STREAMS_PER_PAGE
        self.stream_pager.setVisible(paged)
        # May emit pageChanged, which draws once more with the page that exists.
        self.stream_pager.set_page_count(-(-len(self._streams) // size))
        first = self.stream_pager.page() * size
        views = self._streams[first : first + size]
        font_metrics = QFontMetrics(theme.small_font())
        id_px = font_metrics.horizontalAdvance("M" * _STREAM_ID_CHARS)
        for index, badge in enumerate(self.stream_badges):
            if index < len(views):
                stream_id = font_metrics.elidedText(
                    views[index].stream_id, Qt.TextElideMode.ElideRight, id_px
                )
                badge.set_state(views[index].state, stream_id)
                badge.show()
            else:
                badge.hide()
            # The empty places keep their width, so that the badges do not move.
            self._streams_row.setStretch(index, 1 if index < size else 0)
        self.no_streams_label.setVisible(not self._streams)

    def stream_texts(self) -> list[tuple[str, str]]:
        """Stream id and state of each badge shown, the id as displayed."""
        return [
            (badge.detail_text(), badge.state_text())
            for badge in self.stream_badges
            if not badge.isHidden()
        ]

    # Plots

    def _on_paused(self) -> None:
        self._apply_tag()
        self._draw()

    def _apply_scale(self, index: int) -> None:
        plots = self._cfg.plots
        if index == 1:
            self.loss_plot.set_y_range(0, plots.loss_fixed_pct)
        else:
            self.loss_plot.set_y_auto(plots.loss_floor_pct)

    def _apply_tag(self) -> None:
        # Without new records the right edge of the plots is no longer now, so the page says so.
        paused = "PAUSED" if self.pause_button.isChecked() else ""
        text = "  ".join(part for part in (paused, self._stale_text) if part)
        self.tag.setText(text)
        self.tag.setVisible(bool(text))

    def _draw(self) -> None:
        plots = self._plots
        if plots is None or self.pause_button.isChecked() or plots.data_seq == self._drawn_seq:
            return
        self._drawn_seq = plots.data_seq
        self.rssi_plot.set_window(plots.window_s)
        antennas = [name for name in plots.series if name.startswith("rssi:")]
        for name in antennas:
            x, y = plots.series[name]
            self.rssi_plot.set_series(
                name, x, y, label=self._antenna_label(name), style_index=self._style_index(name)
            )
        self.rssi_plot.remove_missing(antennas)
        roles: tuple[tuple[PlotPanel, Role], ...] = (
            (self.loss_plot, "loss_before"),
            (self.loss_plot, "loss_after"),
            (self.fec_plot, "fec_rec"),
        )
        for plot, role in roles:
            x, y = plots.series[role]
            plot.set_series(role, x, y, label=role, style_index=0, style=theme.series_style(role))
        for plot in (self.rssi_plot, self.loss_plot, self.fec_plot):
            plot.set_markers(plots.markers)

    def _style_index(self, name: str) -> int:
        # An antenna keeps its style for as long as the page exists.
        return self._styles.setdefault(name, len(self._styles))

    def _antenna_label(self, name: str) -> str:
        """Adapter and antenna of an RSSI series. A remote address is never displayed."""
        _, adapter, antenna, *remote = name.split(":")
        label = f"{adapter}:{antenna}"
        if remote:
            label += f" node {self._nodes.setdefault(remote[0], len(self._nodes) + 1)}"
        return label

    def _session_parts(self, link: LinkSnapshot) -> Sequence[str]:
        view = link.primary
        rx = None if view is None else view.rx
        session = None if rx is None else rx.session
        fec_type = None if session is None else session.fec_type
        best = None if view is None else view.best
        antenna = theme.NO_VALUE if best is None else self._antenna_label(antenna_series(best)[0])
        parts = [
            "SESSION",
            f"MCS {_number(link.mcs)}",
            f"FEC {fec_type or theme.NO_VALUE}",
            f"K {_number(None if session is None else session.fec_k)}",
            f"N {_number(None if session is None else session.fec_n)}",
            f"BEST {antenna}",
        ]
        if link.interval_assumed:
            parts.append("interval assumed")
        return parts


def _number(value: float | None, decimals: int = 0) -> str:
    """A small value above 0 is not rounded to 0."""
    if value is None:
        return theme.NO_VALUE
    text = f"{value:.{decimals}f}"
    if value > 0 and float(text) == 0:
        return f"<{10**-decimals:.{decimals}f}"
    return text


def _percent(value: float | None) -> str:
    return theme.NO_VALUE if value is None else f"{_number(value, 1)} %"


def _with_unit(value: float | None, unit: str) -> str:
    return theme.NO_VALUE if value is None else f"{_number(value)} {unit}"


def _loss_text(view: StreamView | None, loss: float | None) -> str:
    if view is None or view.state in _NO_LOSS_STATES:
        return theme.NO_VALUE
    if view.state == RxState.NO_SIGNAL:
        return NO_SIGNAL_LOSS
    # An old record must not show a loss that its state while live did not support.
    if view.state == RxState.STALE and _state_while_live(view) in _NO_OLD_LOSS_STATES:
        return theme.NO_VALUE
    # Without a known state, a computed 0 is not evidence of a link without loss.
    if view.state == RxState.UNKNOWN and not loss:
        return theme.NO_VALUE
    return _percent(None if loss is None else loss * 100)


def _without_values(link: LinkSnapshot) -> LinkSnapshot:
    stats = dict.fromkeys(link.plots.stats, _NO_STATS)
    return replace(
        link,
        primary=None,
        freq_mhz=None,
        mcs=None,
        bw_mhz=None,
        interval_assumed=False,
        plots=replace(link.plots, stats=stats),
    )


def _state_while_live(view: StreamView) -> RxState:
    return rx_state(
        connected=True, record=view.rx, age_s=0.0, stale_after_s=1.0, metrics=view.metrics
    )
