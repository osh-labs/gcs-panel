from __future__ import annotations

import pytest
from pytestqt.qtbot import QtBot

from gcspanel_app import theme
from gcspanel_app.widgets.meter import NO_VALUE_TEXT, SEGMENTS, SegmentMeter


@pytest.fixture
def meter(qtbot: QtBot) -> SegmentMeter:
    meter = SegmentMeter(-100.0, -40.0)
    qtbot.addWidget(meter)
    meter.resize(240, 10)
    meter.show()
    qtbot.waitExposed(meter)
    return meter


def test_segments_at_the_ends_and_clamped(meter: SegmentMeter) -> None:
    assert SEGMENTS == 20
    meter.set_value(-100.0)
    assert meter.lit() == 0 and meter.fraction() == 0
    meter.set_value(-40.0)
    assert meter.lit() == 20 and meter.fraction() == 1
    meter.set_value(-70.0)
    assert meter.lit() == 10
    meter.set_value(-130.0)
    assert meter.lit() == 0
    meter.set_value(0.0)
    assert meter.lit() == 20
    assert meter.text() == ""


def test_no_value(meter: SegmentMeter) -> None:
    for value in (None, float("nan"), float("inf")):
        meter.set_value(value)
        assert meter.fraction() is None
        assert meter.lit() == 0
        assert meter.text() == NO_VALUE_TEXT


def test_height_and_paint(meter: SegmentMeter) -> None:
    assert meter.height() == 10
    rects = meter.segment_rects()
    assert len(rects) == 20
    assert all(a.right() < b.left() for a, b in zip(rects, rects[1:], strict=False))
    meter.set_value(-40.0)
    image = meter.grab().toImage()
    centre = rects[-1].center().toPoint()
    assert image.pixelColor(centre).name() == theme.GREEN
    meter.set_value(-100.0)
    image = meter.grab().toImage()
    assert image.pixelColor(rects[0].center().toPoint()).name() == theme.SURFACE_RAISED


def test_range_must_be_ordered() -> None:
    with pytest.raises(ValueError):
        SegmentMeter(1.0, 1.0)
