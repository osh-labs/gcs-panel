"""Plot panel. This is the only module that imports pyqtgraph."""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFontMetrics
from PySide6.QtWidgets import QVBoxLayout, QWidget

from gcspanel_app import theme

# Every panel has the same axis widths, so that the time axes of stacked panels line up.
_LEFT_AXIS_PX = 84
_RIGHT_AXIS_PX = 56
_BOTTOM_AXIS_EXTRA_PX = 12
_X_TICKS = 5
_HEADROOM = 1.05
# Extra room below and above the y range, so that a line at 0 is not cut in half.
_Y_PADDING = 0.03


class _Axis(pg.AxisItem):  # type: ignore[misc]  # pyqtgraph has no types
    """Axis that keeps the tick text at both of its ends.

    With the grid on, pyqtgraph drops every text that reaches past the end of the axis.
    """

    def boundingRect(self) -> QRectF:
        rect = QRectF(super().boundingRect())
        if self.orientation == "bottom":
            return rect.adjusted(-_RIGHT_AXIS_PX, 0, _RIGHT_AXIS_PX, 0)
        return rect.adjusted(0, -theme.BODY_PX, 0, theme.BODY_PX)


@dataclass
class _Series:
    line: Any
    dots: Any  # values with a gap on both sides, which a line cannot show
    label: Any
    x: tuple[float, ...]
    y: tuple[float, ...]  # NaN is a gap
    right_axis: bool


class PlotPanel(QWidget):
    """Time plot without mouse or touch interaction. The x axis is seconds before now."""

    def __init__(self, title: str, y_label: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._series: dict[str, _Series] = {}
        self._markers: list[tuple[int, Any]] = []
        self._window = 300.0
        self._y_fixed: tuple[float, float] | None = None
        self._y_floor = 1.0
        self._y_range = (0.0, 1.0)
        self._group: list[PlotPanel] = [self]

        self._widget = pg.PlotWidget(
            background=theme.BACKGROUND,
            enableMenu=False,
            axisItems={name: _Axis(name) for name in ("left", "right", "bottom")},
        )
        self._widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._widget.viewport().setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._widget)

        self._plot = self._widget.getPlotItem()
        self._plot.hideButtons()
        self._plot.setTitle(title, color=theme.TEXT, size=f"{theme.BODY_PX}px")
        self._left = self._plot.getViewBox()
        self._right = pg.ViewBox(enableMenu=False)
        self._plot.scene().addItem(self._right)
        for view in (self._left, self._right):
            view.setMouseEnabled(x=False, y=False)
            view.disableAutoRange()
        self._plot.showAxis("right")
        self._plot.getAxis("right").linkToView(self._right)
        for name in ("left", "right", "bottom"):
            axis = self._plot.getAxis(name)
            axis.enableAutoSIPrefix(False)
            axis.setPen(theme.BORDER)
            axis.setTextPen(theme.TEXT)
            axis.setStyle(tickFont=theme.body_font())
        self._plot.getAxis("left").setWidth(_LEFT_AXIS_PX)
        self._plot.getAxis("right").setWidth(_RIGHT_AXIS_PX)
        self._plot.getAxis("right").setStyle(showValues=False)
        # Automatic height is only right from the second paint on; the first has no tick text.
        text_height = QFontMetrics(theme.body_font()).height()
        self._plot.getAxis("bottom").setHeight(text_height + _BOTTOM_AXIS_EXTRA_PX)
        self._plot.setLabel(
            "left", y_label, **{"color": theme.TEXT, "font-size": f"{theme.BODY_PX}px"}
        )
        self._plot.showGrid(x=True, y=True, alpha=0.25)
        self._left.sigResized.connect(self._on_resized)
        self._apply_window(self._window)

    def set_series(
        self,
        name: str,
        x: Sequence[float],
        y: Sequence[float | None],
        *,
        label: str,
        style_index: int,
        right_axis: bool = False,
    ) -> None:
        """Add or replace a series. A None in y leaves a gap in the line."""
        if len(x) != len(y):
            raise ValueError("x and y must have the same length")
        series = self._series.get(name)
        if series is not None and series.right_axis != right_axis:
            self._remove(name)
            series = None
        if series is None:
            series = self._create(right_axis)
            self._series[name] = series
        series.x = tuple(x)
        series.y = tuple(
            value if value is not None and math.isfinite(value) else math.nan for value in y
        )
        style = theme.series_pen(style_index)
        pen = pg.mkPen(style.color, width=style.width, dash=list(style.dash) or None)
        series.line.setData(list(series.x), list(series.y), pen=pen, connect="finite")
        alone = _isolated(series.y)
        series.dots.setData(
            [series.x[i] for i in alone],
            [series.y[i] for i in alone],
            brush=pg.mkBrush(style.color),
        )
        series.label.setText(label, color=style.color)
        self._update_y()

    def remove_missing(self, keep: Collection[str]) -> None:
        """Remove every series whose name is not in keep."""
        for name in [name for name in self._series if name not in keep]:
            self._remove(name)
        self._update_y()

    def set_markers(self, markers: Sequence[tuple[float, int]]) -> None:
        """Show the given (x, number) markers and no others."""
        if [number for _, number in markers] != [number for number, _ in self._markers]:
            for _, line in self._markers:
                self._left.removeItem(line)
            self._markers = [(number, self._create_marker(number)) for _, number in markers]
        for (x, _), (_, line) in zip(markers, self._markers, strict=True):
            line.setValue(x)

    def set_window(self, seconds: float) -> None:
        """Show the last seconds, on this panel and on every linked one."""
        if not (math.isfinite(seconds) and seconds > 0):
            raise ValueError("window must be positive")
        for panel in self._group:
            panel._apply_window(seconds)

    def set_y_range(self, low: float, high: float) -> None:
        if not low < high:
            raise ValueError("low must be below high")
        self._y_fixed = (low, high)
        self._update_y()

    def set_y_auto(self, floor_high: float) -> None:
        """Follow the visible data, but always show at least 0 to floor_high."""
        if not floor_high > 0:
            raise ValueError("floor_high must be positive")
        self._y_fixed = None
        self._y_floor = floor_high
        self._update_y()

    def link_x(self, other: PlotPanel) -> None:
        """Share one time window between both panels. The other one takes this window."""
        # Not setXLink: pyqtgraph shifts a linked range by the pixel offset of the two views.
        if other in self._group:
            return
        group = self._group + other._group
        for panel in group:
            panel._group = group
        self.set_window(self._window)

    def series_names(self) -> tuple[str, ...]:
        return tuple(self._series)

    def marker_numbers(self) -> tuple[int, ...]:
        return tuple(number for number, _ in self._markers)

    def x_range(self) -> tuple[float, float]:
        low, high = self._left.viewRange()[0]
        return float(low), float(high)

    def y_range(self) -> tuple[float, float]:
        """Left axis range, without the small padding around it."""
        return self._y_range

    def _create(self, right_axis: bool) -> _Series:
        view = self._right if right_axis else self._left
        line = pg.PlotDataItem(antialias=True)
        dots = pg.ScatterPlotItem(size=6, pen=None)
        fill = QColor(theme.BACKGROUND)
        fill.setAlpha(150)
        label = pg.TextItem(anchor=(1, 0), fill=fill)
        label.setFont(theme.body_font(bold=True))
        label.setZValue(20)
        label.hide()
        view.addItem(line)
        view.addItem(dots, ignoreBounds=True)
        self._left.addItem(label, ignoreBounds=True)
        return _Series(line, dots, label, (), (), right_axis)

    def _remove(self, name: str) -> None:
        series = self._series.pop(name)
        view = self._right if series.right_axis else self._left
        view.removeItem(series.line)
        view.removeItem(series.dots)
        self._left.removeItem(series.label)

    def _create_marker(self, number: int) -> Any:
        line = pg.InfiniteLine(
            angle=90,
            movable=False,
            pen=pg.mkPen(theme.MARKER, width=1),
            label=str(number),
            labelOpts={"position": 0.92, "color": theme.BACKGROUND, "fill": theme.MARKER},
        )
        line.label.setFont(theme.body_font(bold=True))
        self._left.addItem(line, ignoreBounds=True)
        return line

    def _apply_window(self, seconds: float) -> None:
        self._window = seconds
        for view in (self._left, self._right):
            view.setXRange(-seconds, 0, padding=0)
        step = seconds / _X_TICKS
        ticks = [(-step * i, _ago(step * i)) for i in range(_X_TICKS + 1)]
        self._plot.getAxis("bottom").setTicks([ticks])
        self._update_y()

    def _visible(self, *, right_axis: bool) -> Iterable[float]:
        for series in self._series.values():
            if series.right_axis == right_axis:
                for x, y in zip(series.x, series.y, strict=True):
                    if -self._window <= x <= 0 and not math.isnan(y):
                        yield y

    def _update_y(self) -> None:
        self._y_range = self._y_fixed or _span(self._visible(right_axis=False), self._y_floor)
        self._left.setYRange(*self._y_range, padding=_Y_PADDING)
        right = _span(self._visible(right_axis=True), 1.0)
        self._right.setYRange(*right, padding=_Y_PADDING)
        has_right = any(series.right_axis for series in self._series.values())
        self._plot.getAxis("right").setStyle(showValues=has_right)
        self._place_labels()

    def _on_resized(self) -> None:
        self._right.setGeometry(self._left.sceneBoundingRect())
        self._place_labels()

    def _place_labels(self) -> None:
        """Put each label at the right edge, at its last value, without overlaps."""
        height = self._left.height()
        if height <= 0:
            return
        placed: list[tuple[float, _Series]] = []
        for series in self._series.values():
            last = next((y for y in reversed(series.y) if not math.isnan(y)), None)
            series.label.setVisible(last is not None)
            if last is not None:
                low, high = (self._right if series.right_axis else self._left).viewRange()[1]
                placed.append((height * (high - last) / (high - low), series))
        if not placed:
            return
        placed.sort(key=lambda item: item[0])
        step = max(series.label.boundingRect().height() for _, series in placed)
        tops: list[float] = []
        for center, _ in placed:
            top = max(0.0, center - step / 2)
            tops.append(max(top, tops[-1] + step) if tops else top)
        # Push back up from the bottom edge.
        limit = height - step
        for i in reversed(range(len(tops))):
            tops[i] = min(tops[i], limit)
            limit = tops[i] - step
        low, high = self._left.viewRange()[1]
        for top, (_, series) in zip(tops, placed, strict=True):
            series.label.setPos(0, high - top / height * (high - low))


def _isolated(values: Sequence[float]) -> list[int]:
    """Indexes of the values that have no neighbor to draw a line to."""
    padded = (math.nan, *values, math.nan)
    return [
        i
        for i, value in enumerate(values)
        if not math.isnan(value) and math.isnan(padded[i]) and math.isnan(padded[i + 2])
    ]


def _span(values: Iterable[float], floor_high: float) -> tuple[float, float]:
    found = tuple(values)
    low = min(found, default=0.0)
    high = max(found, default=0.0)
    return min(0.0, low * _HEADROOM), max(floor_high, high * _HEADROOM)


def _ago(seconds: float) -> str:
    if seconds == 0:
        return "now"
    if seconds >= 60 and seconds % 60 == 0:
        return f"-{seconds / 60:g} min"
    return f"-{seconds:g} s"
