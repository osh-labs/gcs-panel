"""Link page: toolbar, value tiles, and two plots that share one time axis."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gcspanel.config import Config
from gcspanel.engine import EngineSnapshot
from gcspanel.monitor import LinkSnapshot, PlotData, StreamView, antenna_series
from gcspanel.wfb.history import WindowStats
from gcspanel.wfb.model import RxState, rx_state
from gcspanel_app import theme
from gcspanel_app.widgets import BarMeter, PlotPanel, Tile, TouchButton

NOTE_ROW_S = 10.0
RESOLUTION_NOTE = "Statistics arrive about once per second; a shorter event may leave no trace."
NO_SIGNAL_LOSS = "no value"
# More antennas than this are counted in one line, so that the tile keeps its height.
MAX_OTHER_ANTENNAS = 3

_NO_STATS = WindowStats(None, None, None, None, 0)
# PRD 6.2: these states show no loss value, whatever the record holds.
_NO_LOSS_STATES = (RxState.NO_SESSION, RxState.ERRORS, RxState.NO_OUTPUT)
_NO_OLD_LOSS_STATES = (*_NO_LOSS_STATES, RxState.NO_SIGNAL, RxState.UNKNOWN)


class LinkPage(QWidget):
    markRequested = Signal()
    noteChosen = Signal(int, str)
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
        self._note_number: int | None = None  # marker that the note row belongs to
        self._noted = 0  # last marker that got its note from this page

        layout = QVBoxLayout(self)
        layout.setSpacing(theme.SPACING_PX)
        layout.setContentsMargins(*(theme.SPACING_PX,) * 4)
        layout.addLayout(self._build_toolbar())
        layout.addLayout(self._build_tiles())
        self.session_label = _label()
        # Text from the link must not widen the page.
        self.session_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.session_label)

        self.rssi_plot = PlotPanel("RSSI per antenna", "dBm")
        self.rssi_plot.set_y_range(cfg.plots.rssi_min_dbm, cfg.plots.rssi_max_dbm)
        self.loss_plot = PlotPanel("Loss (left), FEC recovered (right)", "%")
        self.rssi_plot.link_x(self.loss_plot)
        self.rssi_plot.set_window(cfg.plots.default_window_min * 60.0)
        self._overlays = tuple(_overlay(plot) for plot in (self.rssi_plot, self.loss_plot))
        layout.addWidget(self.rssi_plot, 1)
        layout.addWidget(self.loss_plot, 1)

        self.note_row = self._build_note_row()
        layout.addWidget(self.note_row)
        layout.addWidget(_label(RESOLUTION_NOTE, dim=True))
        self._apply_scale(False)

    def apply(self, snap: EngineSnapshot) -> None:
        link = snap.link
        self._apply_tiles(link)
        self._apply_note_row(link)
        # The selected button is the window in use, not the window asked for.
        button = self.window_buttons.button(round(link.plots.window_s / 60))
        if button is not None:
            button.setChecked(True)
        self._plots = link.plots
        self._apply_overlays()
        self._draw()

    def _build_toolbar(self) -> QHBoxLayout:
        self.pause_button = TouchButton("Pause")
        self.pause_button.setCheckable(True)
        self.pause_button.toggled.connect(self._on_paused)
        self.mark_button = TouchButton("Mark Flicker")
        self.mark_button.clicked.connect(lambda: self.markRequested.emit())
        self.export_button = TouchButton("Export")
        self.export_button.clicked.connect(lambda: self.exportRequested.emit())
        self.scale_button = TouchButton()
        self.scale_button.setCheckable(True)
        self.scale_button.toggled.connect(self._apply_scale)

        row = QHBoxLayout()
        row.setSpacing(theme.SPACING_PX)
        for button in (self.pause_button, self.mark_button, self.export_button):
            row.addWidget(button)
        row.addStretch(1)
        row.addWidget(self.scale_button)
        row.addStretch(1)
        row.addWidget(_label("Window"))
        self.window_buttons = QButtonGroup(self)
        for minutes in self._cfg.plots.windows_min:
            button = TouchButton(f"{minutes} min")
            button.setCheckable(True)
            button.setChecked(minutes == self._cfg.plots.default_window_min)
            self.window_buttons.addButton(button, minutes)
            row.addWidget(button)
        self.window_buttons.idClicked.connect(self.windowChanged)
        return row

    def _build_tiles(self) -> QHBoxLayout:
        self.rssi_tile = Tile("RSSI", "dBm")
        self.rssi_meter = BarMeter(self._cfg.plots.rssi_min_dbm, self._cfg.plots.rssi_max_dbm)
        policy = self.rssi_meter.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.rssi_meter.setSizePolicy(policy)
        self.rssi_tile.add_widget(self.rssi_meter)
        self.snr_tile = Tile("SNR", "dB")
        # The unit is part of the text, because "no value" has none.
        self.loss_after_tile = Tile("Loss after FEC")
        self.loss_before_tile = Tile("Loss before FEC")
        self.fec_tile = Tile("FEC recovered")
        self.bitrate_tile = Tile("Bitrate", "Mbit/s")
        row = QHBoxLayout()
        row.setSpacing(theme.SPACING_PX)
        row.addWidget(self.rssi_tile, 2)
        for tile in (
            self.snr_tile,
            self.loss_after_tile,
            self.loss_before_tile,
            self.fec_tile,
            self.bitrate_tile,
        ):
            row.addWidget(tile, 1)
        return row

    def _build_note_row(self) -> QWidget:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.SPACING_PX)
        self.note_label = _label()
        row.addWidget(self.note_label)
        self.note_buttons: list[TouchButton] = []
        for note in self._cfg.ui.marker_notes:
            button = TouchButton(note)
            button.clicked.connect(lambda _checked=False, text=note: self._on_note(text))
            self.note_buttons.append(button)
            row.addWidget(button)
        row.addStretch(1)
        box.hide()
        return box

    def _apply_tiles(self, link: LinkSnapshot) -> None:
        view = link.primary
        gone = view is not None and view.state == RxState.DISCONNECTED
        old = view is None or gone or view.state == RxState.STALE
        age: list[str] = []
        if old and view is not None and (view.rx or view.tx) and view.age_s is not None:
            age = [f"{view.age_s:.0f} s old"]
        self._stale_text = " ".join([view.state, *age]) if old and view is not None else ""
        if gone:  # PRD 6.2: no last values. Only the plots keep the history, with its age.
            link = _without_values(link)
            view, age = None, []
        metrics = None if view is None else view.metrics
        best = None if view is None else view.best
        stats = link.plots.stats

        rssi = None if best is None else best.entry.rssi_avg
        self.rssi_tile.set_value(_number(rssi), dim=old)
        self.rssi_meter.set_value(rssi)
        self.rssi_meter.setVisible(not old)  # the meter cannot be dimmed
        window = stats["best_rssi"]
        self.rssi_tile.set_lines(
            [
                *self._other_antennas(view),
                f"min {_number(window.minimum)}  avg {_number(window.average)}"
                f"  max {_number(window.maximum)}",
                *age,
            ]
        )
        self.snr_tile.set_value(_number(None if best is None else best.entry.snr_avg), dim=old)
        self.snr_tile.set_lines(age)

        errors = [f"{metrics.errors} errors"] if metrics is not None and metrics.errors else []
        for tile, name, loss, extra in (
            (
                self.loss_after_tile,
                "loss_after",
                None if metrics is None else metrics.loss_after_fec,
                errors,
            ),
            (
                self.loss_before_tile,
                "loss_before",
                None if metrics is None else metrics.loss_before_fec,
                [],
            ),
        ):
            tile.set_value(_loss_text(view, loss), dim=old)
            window = stats[name]
            tile.set_lines(
                [
                    f"peak {_percent(window.maximum)}",
                    f"avg {_percent(window.average)}",
                    *extra,
                    *age,
                ]
            )

        self.fec_tile.set_value(
            _number(None if metrics is None else metrics.fec_recovered), dim=old
        )
        self.fec_tile.set_lines([f"peak {_number(stats['fec_rec'].maximum)}", *age])
        bitrate = None if metrics is None else metrics.out_bitrate_bps
        self.bitrate_tile.set_value(_number(None if bitrate is None else bitrate / 1e6, 2), dim=old)
        self.bitrate_tile.set_lines(age)
        self.session_label.setText("    ".join([*_session_parts(link), *age]))
        self.session_label.setStyleSheet(f"color: {theme.TEXT_DIM if old else theme.TEXT};")

    def _apply_note_row(self, link: LinkSnapshot) -> None:
        marker = link.markers[-1] if link.markers else None
        if (
            marker is None
            or marker.note is not None
            or marker.number <= self._noted
            or link.t_mono - marker.t_mono >= NOTE_ROW_S
        ):
            self._note_number = None
        else:
            self._note_number = marker.number
            self.note_label.setText(f"Marker {marker.number}:")
        self.note_row.setVisible(self._note_number is not None)

    def _on_note(self, note: str) -> None:
        number = self._note_number
        if number is None:
            return
        self._noted = number
        self._note_number = None
        self.note_row.hide()
        self.noteChosen.emit(number, note)

    def _on_paused(self) -> None:
        self._apply_overlays()
        self._draw()

    def _apply_scale(self, fixed: bool) -> None:
        plots = self._cfg.plots
        if fixed:
            self.loss_plot.set_y_range(0, plots.loss_fixed_pct)
            self.scale_button.setText(f"Loss scale: 0 to {plots.loss_fixed_pct:g} %")
        else:
            self.loss_plot.set_y_auto(plots.loss_floor_pct)
            self.scale_button.setText("Loss scale: auto")

    def _apply_overlays(self) -> None:
        # Without new records the right edge of the plots is no longer now, so they say so.
        paused = "PAUSED" if self.pause_button.isChecked() else ""
        text = "  ".join(part for part in (paused, self._stale_text) if part)
        for overlay in self._overlays:
            overlay.setText(text)
            overlay.adjustSize()
            overlay.setVisible(bool(text))

    def _draw(self) -> None:
        plots = self._plots
        if plots is None or self.pause_button.isChecked() or plots.data_seq == self._drawn_seq:
            return
        self._drawn_seq = plots.data_seq
        self.rssi_plot.set_window(plots.window_s)
        antennas = [name for name in plots.series if name.startswith("rssi:")]
        for name in antennas:
            x, y = plots.series[name]
            # An antenna keeps its style for as long as the page exists.
            index = self._styles.setdefault(name, len(self._styles))
            self.rssi_plot.set_series(
                name, x, y, label=self._antenna_label(name), style_index=index
            )
        self.rssi_plot.remove_missing(antennas)
        for index, (name, label) in enumerate(
            (("loss_before", "before FEC"), ("loss_after", "after FEC"), ("fec_rec", "recovered"))
        ):
            x, y = plots.series[name]
            self.loss_plot.set_series(
                name, x, y, label=label, style_index=index, right_axis=name == "fec_rec"
            )
        for plot in (self.rssi_plot, self.loss_plot):
            plot.set_markers(plots.markers)

    def _antenna_label(self, name: str) -> str:
        """Adapter and antenna of an RSSI series. A remote address is never displayed."""
        _, adapter, antenna, *remote = name.split(":")
        label = f"{adapter}:{antenna}"
        if remote:
            label += f" node {self._nodes.setdefault(remote[0], len(self._nodes) + 1)}"
        return label

    def _other_antennas(self, view: StreamView | None) -> list[str]:
        if view is None:
            return []
        others = [item for item in view.antennas if item != view.best]
        lines = [
            f"{self._antenna_label(antenna_series(item)[0])}  {_number(item.entry.rssi_avg)} dBm"
            for item in others[:MAX_OTHER_ANTENNAS]
        ]
        if len(others) > MAX_OTHER_ANTENNAS:
            lines[-1] = f"+{len(others) - MAX_OTHER_ANTENNAS + 1} more antennas"
        return lines


def _label(text: str = "", *, dim: bool = False) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setFont(theme.body_font())
    if dim:
        label.setStyleSheet(f"color: {theme.TEXT_DIM};")
    return label


def _overlay(plot: PlotPanel) -> QLabel:
    """Text in the title row of a plot, left of the title."""
    label = _label()
    label.setParent(plot)
    label.setFont(theme.body_font(bold=True))
    label.setStyleSheet(f"color: {theme.BACKGROUND}; background: {theme.YELLOW};")
    label.hide()
    return label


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


def _session_parts(link: LinkSnapshot) -> Sequence[str]:
    rx = None if link.primary is None else link.primary.rx
    session = None if rx is None else rx.session
    fec_type = None if session is None else session.fec_type
    parts = [
        f"Frequency {_with_unit(link.freq_mhz, 'MHz')}",
        f"MCS {_number(link.mcs)}",
        f"Bandwidth {_with_unit(link.bw_mhz, 'MHz')}",
        f"FEC {fec_type or theme.NO_VALUE}",
        f"k {_number(None if session is None else session.fec_k)}",
        f"n {_number(None if session is None else session.fec_n)}",
    ]
    if link.interval_assumed:
        parts.append("interval assumed")
    return parts


def _with_unit(value: float | None, unit: str) -> str:
    return theme.NO_VALUE if value is None else f"{_number(value)} {unit}"
