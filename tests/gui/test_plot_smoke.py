"""Gap G3: pyqtgraph draws under the pinned PySide6, with gaps where data is missing."""

from __future__ import annotations

import math

import pyqtgraph as pg
from pytestqt.qtbot import QtBot


def test_plot_with_nan_renders(qtbot: QtBot) -> None:
    widget = pg.PlotWidget(background="k")
    qtbot.addWidget(widget)
    widget.resize(400, 300)
    widget.hideAxis("left")
    widget.hideAxis("bottom")
    widget.setXRange(0, 6)
    widget.setYRange(0, 4)
    widget.show()
    qtbot.waitExposed(widget)

    def lit_columns() -> set[int]:
        image = widget.grab().toImage()
        assert not image.isNull()
        return {
            x
            for x in range(image.width())
            for y in range(image.height())
            if image.pixelColor(x, y).lightness() > 100
        }

    assert lit_columns() == set()
    widget.plot(
        [0, 1, 2, 3, 4, 5, 6], [1, 2, 1, math.nan, 1, 2, 1], pen=pg.mkPen("w"), connect="finite"
    )
    columns = lit_columns()
    assert columns
    # The missing point leaves a gap in the middle, with a line on both sides.
    assert 200 not in columns
    assert min(columns) < 100
    assert max(columns) > 300
