"""Plot panel. This is the only module that imports pyqtgraph."""

from __future__ import annotations

import math
import weakref
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFontMetrics
from PySide6.QtWidgets import QGraphicsSimpleTextItem, QVBoxLayout, QWidget

from gcspanel_app import theme

# Every panel of a kind has the same axis widths, so that the time axes of stacked panels line up.
_LEFT_AXIS_PX = 84
_RIGHT_AXIS_PX = 56
_STRIP_LEFT_AXIS_PX = 64
_STRIP_RIGHT_PX = 20
_BOTTOM_AXIS_EXTRA_PX = 12
_STRIP_BOTTOM_EXTRA_PX = 6
# Space between two y labels of a strip, beyond the text height.
_STRIP_Y_LABEL_GAP_PX = 4
# In the last part of the window a flag sits left of its line, so that it is never cut off.
_FLAG_FLIP_SHARE = 0.12
# Place of a flag along its line, from the bottom of the view; the flag hangs down from there.
_FLAG_POSITION = 1.0
_UNIT_INSET_PX = 4
_X_TICKS = 5
_HEADROOM = 1.05
# Extra room below and above the y range, so that a line at 0 is not cut in half.
_Y_PADDING = 0.03
# Opacity of a shaded span: low, so that the series and the grid stay readable through it.
_SPAN_ALPHA = 56
# Behind the series, the grid, and the marker lines.
_SPAN_Z = -20


class _Axis(pg.AxisItem):  # type: ignore[misc]  # pyqtgraph has no types
    """Axis that keeps the tick text at both of its ends.

    With the grid on, pyqtgraph drops every text that reaches past the end of the axis.
    """

    def __init__(self, orientation: str, extend_px: float) -> None:
        super().__init__(orientation)
        self._extend_px = extend_px

    def boundingRect(self) -> QRectF:
        rect = QRectF(super().boundingRect())
        extend = self._extend_px
        if self.orientation == "bottom":
            return rect.adjusted(-extend, 0, extend, 0)
        return rect.adjusted(0, -extend, 0, extend)


@dataclass
class _Series:
    line: Any
    dots: Any  # values with a gap on both sides, which a line cannot show
    label: Any
    x: tuple[float, ...]
    y: tuple[float, ...]  # NaN is a gap
    right_axis: bool


class _Flag(pg.InfLineLabel):  # type: ignore[misc]  # pyqtgraph has no types
    """Framed text at the top of a marker line, on the side the panel chooses."""

    left_of_line = False

    def valueChanged(self) -> None:
        # The base class writes its format text over the flag text whenever the line moves.
        if self.isVisible():
            self.updatePosition()

    def updatePosition(self) -> None:
        super().updatePosition()
        self.setAnchor((1, 0) if self.left_of_line else (0, 0))


@dataclass
class _Marker:
    number: int
    line: Any
    x: float = field(default=0.0)

    @property
    def flag(self) -> Any:
        """The flag, or None without flags."""
        # Only the line holds its flag, as pyqtgraph does.
        return getattr(self.line, "label", None)


class PlotPanel(QWidget):
    """Time plot without mouse or touch interaction. The x axis is seconds before now."""

    def __init__(
        self,
        title: str,
        y_label: str,
        parent: QWidget | None = None,
        *,
        strip: bool = False,
        flags: bool = True,
        time_axis: bool = True,
    ) -> None:
        """A strip has no title and no series labels, and fixed margins, so stacked strips line
        up. Without flags, markers are lines only. Without a time axis, the grid stays."""
        super().__init__(parent)
        self._strip = strip
        self._flags = flags
        self._series: dict[str, _Series] = {}
        self._markers: list[_Marker] = []
        # Marker lines are never removed or deleted, only hidden and used again. Removing them
        # coincided with a process crash while the scene painted; the cause is not confirmed. A
        # reference cycle between linked panels (fixed with weak references) gave the same crash.
        self._marker_pool: list[Any] = []
        self._marker_labels: dict[int, str] = {}
        # Spans are pooled as marker lines are, for the same reason.
        self._span_pool: list[Any] = []
        self._span_shown = 0
        self._window = 300.0
        self._y_fixed: tuple[float, float] | None = None
        self._y_floor = 1.0
        self._y_range = (0.0, 1.0)
        # Weak, so that a panel holds no reference to itself. A cycle would leave a panel without
        # a parent to the garbage collector, which may delete it while it paints.
        self._group: list[weakref.ref[PlotPanel]] = [weakref.ref(self)]

        tick_font = theme.small_font() if strip else theme.body_font()
        text_height = QFontMetrics(tick_font).height()
        self._tick_text_px = text_height
        left_px = _STRIP_LEFT_AXIS_PX if strip else _LEFT_AXIS_PX
        right_px = _STRIP_RIGHT_PX if strip else _RIGHT_AXIS_PX
        self._widget = pg.PlotWidget(
            background=theme.BACKGROUND,
            enableMenu=False,
            axisItems={
                "left": _Axis("left", text_height),
                "right": _Axis("right", text_height),
                "bottom": _Axis("bottom", left_px),
            },
        )
        self._widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._widget.viewport().setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._widget)

        self._plot = self._widget.getPlotItem()
        self._plot.hideButtons()
        if not strip:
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
            axis.setPen(theme.GRID)
            axis.setTextPen(theme.TEXT_DIM if strip else theme.TEXT)
            axis.setStyle(tickFont=tick_font)
        self._plot.getAxis("left").setWidth(left_px)
        self._plot.getAxis("right").setWidth(right_px)
        self._plot.getAxis("right").setStyle(showValues=False)
        bottom = self._plot.getAxis("bottom")
        half_text = text_height // 2 + 1
        if strip:
            # Room above the highest and below the lowest y label, so that neither is cut.
            self._plot.layout.setContentsMargins(0, half_text, 0, 0)
        # Automatic height is only right from the second paint on; the first has no tick text.
        if time_axis:
            extra = _STRIP_BOTTOM_EXTRA_PX if strip else _BOTTOM_AXIS_EXTRA_PX
            bottom.setHeight(text_height + extra)
        else:
            bottom.setStyle(showValues=False)
            bottom.setHeight(half_text)
        self._unit: QGraphicsSimpleTextItem | None = None
        if strip:
            self._unit = QGraphicsSimpleTextItem(y_label, self._left)
            self._unit.setFont(theme.small_font())
            self._unit.setBrush(QBrush(QColor(theme.TEXT_DIM)))
            self._unit.setPos(_UNIT_INSET_PX, 0)
            self._unit.setZValue(30)
        else:
            self._plot.setLabel(
                "left", y_label, **{"color": theme.TEXT, "font-size": f"{theme.BODY_PX}px"}
            )
        self._plot.showGrid(x=True, y=True, alpha=0.5)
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
        style: theme.SeriesStyle | None = None,
    ) -> None:
        """Add or replace a series. A None in y leaves a gap in the line.

        A style wins over style_index.
        """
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
        if style is None:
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
        if [number for _, number in markers] != [marker.number for marker in self._markers]:
            while len(self._marker_pool) < len(markers):
                self._marker_pool.append(self._create_marker_line())
            self._markers = []
            for (_, number), line in zip(markers, self._marker_pool, strict=False):
                self._markers.append(_Marker(number, line))
                if line.label is not None:
                    line.label.setText(self._flag_text(number), color=theme.MARKER)
                line.show()
            for line in self._marker_pool[len(markers) :]:
                line.hide()
        for (x, _), marker in zip(markers, self._markers, strict=True):
            marker.x = x
            marker.line.setValue(x)
        self._place_flags()

    def set_marker_labels(self, labels: Mapping[int, str]) -> None:
        """Set the flag text per marker number. A marker without one reads "M01"."""
        self._marker_labels = dict(labels)
        for marker in self._markers:
            if marker.flag is not None:
                marker.flag.setText(self._flag_text(marker.number), color=theme.MARKER)
        self._place_flags()

    def set_spans(self, spans: Sequence[tuple[float, float]]) -> None:
        """Show the given (start, end) x ranges as shaded bands, and no others.

        Bands sit behind the series and do not change the y range. Raises ValueError, and
        changes nothing, when a start is after its end or a value is not finite.
        """
        checked = [(float(start), float(end)) for start, end in spans]
        for start, end in checked:
            if not (math.isfinite(start) and math.isfinite(end)):
                raise ValueError("span ends must be finite")
            if start > end:
                raise ValueError("span start must not be after its end")
        while len(self._span_pool) < len(checked):
            self._span_pool.append(self._create_span())
        for (start, end), region in zip(checked, self._span_pool, strict=False):
            region.setRegion((start, end))
            region.show()
        for region in self._span_pool[len(checked) :]:
            region.hide()
        self._span_shown = len(checked)

    def span_count(self) -> int:
        """Number of bands shown."""
        return self._span_shown

    def set_window(self, seconds: float) -> None:
        """Show the last seconds, on this panel and on every linked one."""
        if not (math.isfinite(seconds) and seconds > 0):
            raise ValueError("window must be positive")
        for panel in self._linked():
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
        if other in self._linked():
            return
        group = [weakref.ref(panel) for panel in (*self._linked(), *other._linked())]
        for panel in self._linked() + other._linked():
            panel._group = group
        self.set_window(self._window)

    def _linked(self) -> list[PlotPanel]:
        return [panel for panel in (ref() for ref in self._group) if panel is not None]

    def series_names(self) -> tuple[str, ...]:
        return tuple(self._series)

    def marker_numbers(self) -> tuple[int, ...]:
        return tuple(marker.number for marker in self._markers)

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

    def _create_marker_line(self) -> Any:
        line = pg.InfiniteLine(
            angle=90,
            movable=False,
            pen=pg.mkPen(theme.MARKER, width=1, style=Qt.PenStyle.DashLine),
        )
        line.label = None
        if self._flags:
            # A child of the line, so that it goes with the line.
            flag = _Flag(
                line,
                text="",
                position=_FLAG_POSITION,
                color=theme.MARKER,
                border=pg.mkPen(theme.MARKER, width=1),
                fill=pg.mkBrush(theme.BACKGROUND),
            )
            flag.setFont(theme.small_font(bold=True))
            flag.setZValue(25)
            line.label = flag
        self._left.addItem(line, ignoreBounds=True)
        return line

    def _create_span(self) -> Any:
        color = QColor(theme.RED)
        color.setAlpha(_SPAN_ALPHA)
        brush = pg.mkBrush(color)
        no_pen = pg.mkPen(None)
        region = pg.LinearRegionItem(
            values=(0.0, 0.0),
            orientation="vertical",
            movable=False,
            brush=brush,
            hoverBrush=brush,
            pen=no_pen,
            hoverPen=no_pen,
        )
        region.setAcceptHoverEvents(False)
        region.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        for line in region.lines:
            line.setAcceptHoverEvents(False)
            line.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        region.setZValue(_SPAN_Z)
        region.hide()
        self._left.addItem(region, ignoreBounds=True)
        return region

    def _flag_text(self, number: int) -> str:
        return self._marker_labels.get(number) or f"M{number:02d}"

    def _place_flags(self) -> None:
        """Flags sit right of the line, or left of it near the end of the window."""
        for marker in self._markers:
            if marker.flag is not None:
                marker.flag.left_of_line = marker.x > -self._window * _FLAG_FLIP_SHARE
                marker.flag.updatePosition()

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
        self._plot.getAxis("right").setStyle(showValues=has_right and not self._strip)
        self._set_strip_y_ticks()
        self._place_labels()
        self._place_flags()

    def _on_resized(self) -> None:
        self._right.setGeometry(self._left.sceneBoundingRect())
        self._set_strip_y_ticks()
        self._place_labels()
        self._place_flags()

    def _set_strip_y_ticks(self) -> None:
        """A strip can be low, so it gets only as many y labels as fit without overlap."""
        if not self._strip:
            return
        low, high = self._y_range
        height = self._left.height()
        room = self._tick_text_px + _STRIP_Y_LABEL_GAP_PX
        # The view spans the range plus its padding; ticks lie in the range only.
        usable = height / (1 + 2 * _Y_PADDING) if height > 0 else 0.0
        intervals = max(1, int(usable // room))
        # The ends are always labeled; a round value between them only with room to both.
        margin = room * (high - low) / usable if usable > 0 else high - low
        inner = [
            value
            for value in _nice_ticks(low, high, intervals)
            if low + margin <= value <= high - margin
        ]
        ticks = [low, *inner, high]
        self._plot.getAxis("left").setTicks([[(value, f"{value:.4g}") for value in ticks]])

    def _place_labels(self) -> None:
        """Put each label at the right edge, at its last value, without overlaps."""
        if self._strip:
            for series in self._series.values():
                series.label.hide()
            return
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


def _nice_ticks(low: float, high: float, intervals: int) -> list[float]:
    """Round values from low to high, at most intervals + 1 of them, with low and high near."""
    span = high - low
    if not span > 0:
        return [low]
    raw = span / intervals
    magnitude = 10.0 ** math.floor(math.log10(raw))
    step = next(
        factor * magnitude for factor in (1.0, 2.0, 2.5, 5.0, 10.0) if factor * magnitude >= raw
    )
    first = math.ceil(low / step - 1e-9) * step
    values: list[float] = []
    value = first
    while value <= high + step * 1e-9:
        values.append(round(value, 9) + 0.0)
        value += step
    return values


def _ago(seconds: float) -> str:
    """Time text of the axis: "NOW", "-0:45", "-5:00"."""
    whole = round(seconds)
    if whole == 0:
        return "NOW"
    return f"-{whole // 60}:{whole % 60:02d}"
