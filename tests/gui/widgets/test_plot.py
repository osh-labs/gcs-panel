from __future__ import annotations

import re
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QPainterPath
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QVBoxLayout, QWidget
from pytestqt.qtbot import QtBot

import gcspanel_app
from gcspanel_app import theme
from gcspanel_app.widgets import PlotPanel
from gcspanel_app.widgets.plot import _ago


@pytest.fixture
def panel(qtbot: QtBot) -> PlotPanel:
    panel = PlotPanel("Loss", "%")
    qtbot.addWidget(panel)
    panel.resize(800, 300)
    panel.show()
    qtbot.waitExposed(panel)
    return panel


def segments(path: QPainterPath) -> int:
    """Count the connected runs that have at least one line."""
    kinds = [path.elementAt(i).isMoveTo() for i in range(path.elementCount())]
    return sum(a and not b for a, b in zip(kinds, kinds[1:], strict=False))


def test_series_added_updated_removed(panel: PlotPanel) -> None:
    panel.set_series("a", [-2, -1, 0], [1, 2, 3], label="A", style_index=0)
    panel.set_series("b", [-2, -1, 0], [5, 6, 7], label="B", style_index=1, right_axis=True)
    assert panel.series_names() == ("a", "b")
    panel.set_series("a", [-1, 0], [8, 9], label="A2", style_index=0)
    assert panel.series_names() == ("a", "b")
    assert list(panel._series["a"].line.getData()[1]) == [8, 9]
    assert panel._series["a"].label.toPlainText() == "A2"
    panel.remove_missing({"b", "other"})
    assert panel.series_names() == ("b",)
    # A series may move to the other axis.
    panel.set_series("b", [0], [1], label="B", style_index=1)
    assert panel._series["b"].line.getViewBox() is panel._left
    with pytest.raises(ValueError):
        panel.set_series("c", [0], [], label="C", style_index=0)


def test_none_leaves_a_gap(panel: PlotPanel) -> None:
    x = [-5.0, -4.0, -3.0, -2.0, -1.0]
    panel.set_series("a", x, [1, 2, 3, 2, 1], label="A", style_index=0)
    assert segments(panel._series["a"].line.curve.getPath()) == 1
    panel.set_series("a", x, [1, 2, None, 2, 1], label="A", style_index=0)
    assert segments(panel._series["a"].line.curve.getPath()) == 2
    assert not panel.grab().isNull()


def test_value_between_gaps_is_a_dot(panel: PlotPanel) -> None:
    panel.set_series("a", [-4, -3, -2, -1], [None, 7, None, None], label="A", style_index=0)
    x, y = panel._series["a"].dots.getData()
    assert (list(x), list(y)) == ([-3], [7])


def test_series_without_values(panel: PlotPanel) -> None:
    panel.set_series("a", [-1, 0], [None, None], label="A", style_index=0)
    panel.set_series("b", [], [], label="B", style_index=1)
    assert not panel._series["a"].label.isVisible()
    assert not panel._series["b"].label.isVisible()
    assert not panel.grab().isNull()


def test_labels_do_not_overlap(panel: PlotPanel) -> None:
    for i in range(3):
        panel.set_series(f"s{i}", [-1, 0], [0, 0], label=f"S{i}", style_index=i)
    boxes = [s.label.mapRectToScene(s.label.boundingRect()) for s in panel._series.values()]
    boxes.sort(key=lambda box: box.top())
    assert all(a.bottom() <= b.top() + 1 for a, b in zip(boxes, boxes[1:], strict=False))
    view = panel._left.sceneBoundingRect()
    assert all(view.adjusted(-1, -1, 1, 1).contains(box) for box in boxes)


def test_markers(panel: PlotPanel) -> None:
    panel.set_markers([(-10, 1), (-5, 2)])
    assert panel.marker_numbers() == (1, 2)
    panel.set_markers([(-12, 1), (-7, 2)])
    assert [marker.line.value() for marker in panel._markers] == [-12, -7]
    assert panel._markers[1].flag.toPlainText() == "M02"
    panel.set_markers([(-7, 2)])
    assert panel.marker_numbers() == (2,)
    panel.set_markers([])
    assert panel.marker_numbers() == ()


def test_link_x(qtbot: QtBot, panel: PlotPanel) -> None:
    other = PlotPanel("RSSI", "dBm")
    third = PlotPanel("SNR", "dB")
    qtbot.addWidget(other)
    qtbot.addWidget(third)
    panel.link_x(other)
    other.link_x(third)
    panel.set_window(60)
    assert panel.x_range() == other.x_range() == third.x_range() == (-60, 0)
    third.set_window(900)
    assert panel.x_range() == other.x_range() == third.x_range() == (-900, 0)


def test_y_auto_never_below_floor(panel: PlotPanel) -> None:
    panel.set_window(60)
    panel.set_y_auto(2.0)

    def assert_covers(high: float) -> None:
        view_low, view_high = panel._left.viewRange()[1]
        assert view_low <= 0
        assert view_high >= high

    assert panel.y_range() == (0, 2)
    panel.set_series("a", [-1, 0], [0.1, 0.2], label="A", style_index=0)
    assert panel.y_range() == (0, 2)
    assert_covers(2)
    panel.set_series("a", [-1, 0], [0.1, 40], label="A", style_index=0)
    assert panel.y_range()[1] >= 40
    assert_covers(40)
    # Values outside the window and on the right axis do not count.
    panel.set_series("a", [-100, 0], [40, 0.2], label="A", style_index=0)
    panel.set_series("r", [-1, 0], [90, 90], label="R", style_index=1, right_axis=True)
    assert panel.y_range() == (0, 2)
    panel.set_y_range(0, 20)
    assert panel.y_range() == (0, 20)


def test_no_mouse_interaction(qtbot: QtBot, panel: PlotPanel) -> None:
    for view in (panel._left, panel._right):
        assert view.state["mouseEnabled"] == [False, False]
        assert not view.menuEnabled()
    # Events go to the panel, not to the plot under it.
    assert panel.childAt(QPoint(400, 150)) is None
    before = panel.x_range(), panel.y_range()
    QTest.mouseClick(panel, Qt.MouseButton.RightButton, pos=QPoint(400, 150))
    assert (panel.x_range(), panel.y_range()) == before


def test_only_plot_module_imports_pyqtgraph() -> None:
    assert gcspanel_app.__file__ is not None
    root = Path(gcspanel_app.__file__).parent
    pattern = re.compile(r"^\s*(import|from)\s+pyqtgraph\b", re.MULTILINE)
    users = [
        path.relative_to(root).as_posix()
        for path in root.rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert users == ["widgets/plot.py"]


def strip(qtbot: QtBot, height: int, *, flags: bool = True, time_axis: bool = True) -> PlotPanel:
    panel = PlotPanel("RSSI", "dBm", strip=True, flags=flags, time_axis=time_axis)
    qtbot.addWidget(panel)
    panel.resize(800, height)
    panel.show()
    qtbot.waitExposed(panel)
    return panel


def in_panel(panel: PlotPanel, scene_rect: QRectF) -> QRectF:
    """A scene rectangle in the coordinates of the panel."""
    view = panel._widget
    polygon = view.mapFromScene(scene_rect)
    return QRectF(
        view.mapTo(panel, polygon.boundingRect().topLeft()), polygon.boundingRect().size()
    )


def test_time_texts(panel: PlotPanel) -> None:
    ticks = panel._plot.getAxis("bottom")._tickLevels[0]
    assert [text for _, text in ticks] == ["NOW", "-1:00", "-2:00", "-3:00", "-4:00", "-5:00"]
    panel.set_window(60)
    ticks = panel._plot.getAxis("bottom")._tickLevels[0]
    assert [text for _, text in ticks] == ["NOW", "-0:12", "-0:24", "-0:36", "-0:48", "-1:00"]
    assert _ago(0) == "NOW"
    assert _ago(900) == "-15:00"


def test_style_wins_over_index(panel: PlotPanel) -> None:
    style = theme.series_style("loss_after")
    panel.set_series("a", [-1, 0], [1, 2], label="A", style_index=1, style=style)
    pen = panel._series["a"].line.opts["pen"]
    assert pen.color().name() == style.color
    assert panel._series["a"].label.color.name() == style.color


def test_stacked_strips_line_up(qtbot: QtBot) -> None:
    window = QWidget()
    qtbot.addWidget(window)
    layout = QVBoxLayout(window)
    strips = [
        PlotPanel("RSSI", "dBm", strip=True, time_axis=False),
        PlotPanel("Loss", "%", strip=True, flags=False, time_axis=False),
        PlotPanel("FEC", "pkt/s", strip=True, flags=False),
    ]
    for panel, stretch in zip(strips, (200, 176, 104), strict=True):
        layout.addWidget(panel, stretch)
    strips[1].set_series("r", [-1, 0], [1, 2], label="R", style_index=0, right_axis=True)
    window.resize(900, 480)
    window.show()
    qtbot.waitExposed(window)
    assert len({panel.height() for panel in strips}) == 3
    edges = set()
    for panel in strips:
        area = in_panel(panel, panel._left.sceneBoundingRect())
        origin = panel.mapTo(window, QPoint(0, 0)).x()
        edges.add((round(area.left()) + origin, round(area.right()) + origin))
    assert len(edges) == 1
    left, right = edges.pop()
    assert left == 64 + layout.contentsMargins().left()
    # A fixed right margin of 20 px; the plot item keeps a pixel or two of its own.
    assert 16 <= window.width() - layout.contentsMargins().right() - right <= 20


def test_strip_has_no_title_or_series_labels(qtbot: QtBot) -> None:
    panel = strip(qtbot, 150)
    panel.set_series("a", [-1, 0], [-60, -50], label="A", style_index=0)
    assert not panel._series["a"].label.isVisible()
    assert not panel._plot.titleLabel.isVisible() or panel._plot.titleLabel.text == ""
    assert panel._unit is not None and panel._unit.text() == "dBm"
    unit = in_panel(panel, panel._unit.mapRectToScene(panel._unit.boundingRect()))
    assert unit.left() < 100 and unit.top() < 30


def test_strip_without_time_axis_keeps_grid(qtbot: QtBot) -> None:
    panel = strip(qtbot, 120, time_axis=False)
    bottom = panel._plot.getAxis("bottom")
    assert not bottom.style["showValues"]
    assert bottom.grid


def test_marker_flag_at_now_inside_panel(qtbot: QtBot) -> None:
    panel = strip(qtbot, 200)
    panel.set_markers([(0.0, 7), (-280.0, 3)])
    panel.set_marker_labels({3: "M03 FLICKER"})
    flags = {marker.number: marker.flag for marker in panel._markers}
    panel.grab()  # a text item places itself when it is painted
    assert flags[7].toPlainText() == "M07"
    assert flags[3].toPlainText() == "M03 FLICKER"
    bounds = QRectF(panel.rect()).adjusted(-1, -1, 1, 1)
    for number, flag in flags.items():
        box = in_panel(panel, flag.mapRectToScene(flag.boundingRect()))
        assert bounds.contains(box), number
    # Right of the line early in the window, left of it near now.
    line_x = in_panel(panel, panel._markers[0].line.mapRectToScene(QRectF(0, 0, 0, 0))).left()
    assert in_panel(panel, flags[7].mapRectToScene(flags[7].boundingRect())).right() <= line_x + 1


def test_markers_without_flags(qtbot: QtBot) -> None:
    panel = strip(qtbot, 120, flags=False)
    panel.set_markers([(-5.0, 1)])
    assert panel.marker_numbers() == (1,)
    assert panel._markers[0].flag is None
    assert panel._markers[0].line.pen.style() == Qt.PenStyle.DashLine


def test_strip_gap_stays_a_gap(qtbot: QtBot) -> None:
    panel = strip(qtbot, 104)
    x = [-5.0, -4.0, -3.0, -2.0, -1.0]
    panel.set_series("a", x, [1, 2, None, 2, 1], label="A", style_index=0)
    assert segments(panel._series["a"].line.curve.getPath()) == 2


def test_low_strip_shows_end_labels_without_overlap(qtbot: QtBot) -> None:
    for time_axis in (True, False):
        panel = strip(qtbot, 70, time_axis=time_axis)
        panel.set_y_range(-100, -40)
        axis = panel._plot.getAxis("left")
        image = QImage(10, 10, QImage.Format.Format_ARGB32)
        painter = QPainter(image)
        painter.setFont(axis.style["tickFont"])
        _, _, texts = axis.generateDrawSpecs(painter)
        painter.end()
        assert len(texts) >= 2
        boxes = sorted(
            (in_panel(panel, axis.mapRectToScene(rect)) for rect, _, _ in texts),
            key=lambda box: box.top(),
        )
        assert all(a.bottom() <= b.top() for a, b in zip(boxes, boxes[1:], strict=False))
        bounds = QRectF(panel.rect()).adjusted(-1, -1, 1, 1)
        assert all(bounds.contains(box) for box in boxes)
        values = [float(text) for _, _, text in texts]
        low, high = min(values), max(values)
        # The lowest and highest labels are near the ends of the range.
        assert low <= -80 and high >= -60


def test_markers_replaced_many_times(qtbot: QtBot) -> None:
    """Replacing markers while the plot paints must never crash, with or without flags."""
    panels = [strip(qtbot, 150), strip(qtbot, 150, flags=False), PlotPanel("Loss", "%")]
    qtbot.addWidget(panels[2])
    panels[2].show()
    for panel in panels:
        for i in range(60):
            count = i % 5
            panel.set_markers([(-10.0 * (k + 1) - i, i + k) for k in range(count)])
            if i % 7 == 0:
                panel.set_marker_labels({i: f"M{i:02d} FLICKER"})
            qtbot.wait(1)
            assert not panel.grab().isNull()
            assert panel.marker_numbers() == tuple(i + k for k in range(count))
        shown = [line for line in panel._marker_pool if line.isVisible()]
        assert len(shown) == len(panel.marker_numbers())
        assert len(panel._marker_pool) <= 4
    flagged = panels[0]
    flagged.set_markers([(-5.0, 9)])
    assert flagged._markers[0].flag.toPlainText() == "M09"


def test_panel_without_reference_is_freed_at_once(qtbot: QtBot) -> None:
    # A panel in a reference cycle is left to the garbage collector, which may free it while
    # it paints; that ended the test process.
    import weakref

    from PySide6.QtWidgets import QApplication

    panel = PlotPanel("Loss", "%")
    other = PlotPanel("RSSI", "dBm")
    panel.link_x(other)
    panel.show()
    ref = weakref.ref(panel)
    del panel
    assert ref() is None
    other.set_window(60)
    QApplication.processEvents()


def test_spans_shown_and_cleared(panel: PlotPanel) -> None:
    panel.set_spans([(-40.0, -30.0), (-10.0, -5.0)])
    assert panel.span_count() == 2
    shown = [region for region in panel._span_pool if region.isVisible()]
    assert sorted(region.getRegion() for region in shown) == [(-40.0, -30.0), (-10.0, -5.0)]
    panel.set_spans([])
    assert panel.span_count() == 0
    assert not any(region.isVisible() for region in panel._span_pool)


def test_span_of_zero_length_is_allowed(panel: PlotPanel) -> None:
    panel.set_spans([(-3.0, -3.0)])
    assert panel.span_count() == 1


@pytest.mark.parametrize(
    "bad", [(-5.0, -10.0), (float("nan"), 0.0), (-1.0, float("inf"))]
)
def test_bad_span_is_refused(panel: PlotPanel, bad: tuple[float, float]) -> None:
    panel.set_spans([(-20.0, -15.0)])
    with pytest.raises(ValueError):
        panel.set_spans([(-2.0, -1.0), bad])
    assert panel.span_count() == 1


def test_spans_sit_behind_series(panel: PlotPanel) -> None:
    panel.set_series("a", [-2, -1, 0], [1, 2, 3], label="A", style_index=0)
    panel.set_spans([(-2.0, -1.0)])
    region = panel._span_pool[0]
    assert region.zValue() < panel._series["a"].line.zValue()
    assert region.brush.color().alpha() < 128


def test_spans_do_not_change_ranges(panel: PlotPanel) -> None:
    panel.set_series("a", [-20, -10, 0], [1, 5, 3], label="A", style_index=0)
    x_before, y_before = panel.x_range(), panel.y_range()
    panel.set_spans([(-1000.0, 500.0), (-30.0, -20.0)])
    assert panel.x_range() == x_before
    assert panel.y_range() == y_before


def test_spans_replaced_many_times(qtbot: QtBot) -> None:
    """Replacing spans while the plot paints reuses items, with and without a strip."""
    panels = [strip(qtbot, 150), PlotPanel("Temp", "C")]
    qtbot.addWidget(panels[1])
    panels[1].show()
    for panel in panels:
        largest = 0
        for i in range(100):
            count = (i * 3) % 7
            largest = max(largest, count)
            panel.set_spans([(-20.0 * (k + 1) - i % 5, -20.0 * k - i % 5) for k in range(count)])
            if i % 10 == 0:
                assert not panel.grab().isNull()
            assert panel.span_count() == count
            shown = [region for region in panel._span_pool if region.isVisible()]
            assert len(shown) == count
        assert len(panel._span_pool) <= largest
