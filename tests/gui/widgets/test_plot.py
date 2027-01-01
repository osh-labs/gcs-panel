from __future__ import annotations

import re
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPainterPath
from PySide6.QtTest import QTest
from pytestqt.qtbot import QtBot

import gcspanel_app
from gcspanel_app.widgets import PlotPanel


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
    assert [line.value() for _, line in panel._markers] == [-12, -7]
    assert panel._markers[1][1].label.toPlainText() == "2"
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
