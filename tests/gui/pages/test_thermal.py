"""Thermal page, with hand-built snapshots. Tested against simulator values (offscreen)."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget
from pytestqt.qtbot import QtBot

from gcspanel.config import load_config
from gcspanel.thermal.types import (
    SERIES,
    RunStats,
    RunView,
    ThermalPlot,
    ThermalSample,
    ThermalSnapshot,
)
from gcspanel_app import theme
from gcspanel_app.pages import thermal as thermal_page
from gcspanel_app.pages.thermal import NOT_AVAILABLE, ThermalPage
from gcspanel_app.widgets import PlotPanel

CONFIG = load_config(env={"HOME": "/nonexistent"}).config


def sample(**changes: Any) -> ThermalSample:
    base: dict[str, Any] = {}
    for field in dataclasses.fields(ThermalSample):
        base[field.name] = None
    base.update(
        t_utc=1_800_000_000.0,
        t0_source="fc_boot",
        since_up_s=125.0,
        air_temp_c=52.0,
        air_temp_src="page",
        air_temp_page_c=52.0,
        radio_temp_c=61.0,
        fc_hb_age_s=0.4,
        fc_hb_count=1,
        air_msg_age_s=0.6,
        air_msg_count=3,
        link_state="CONNECTED",
        loss_after_pct=0.5,
        fc_vcc_v=5.02,
        batt_v=16.2,
        armed="DISARMED",
        dropout=False,
        events=(),
    )
    base.update(changes)
    return ThermalSample(**base)


def plot(seq: int = 1, dropouts: tuple[tuple[float, float], ...] = ()) -> ThermalPlot:
    x = (-3.0, -2.0, -1.0)
    series = {name: (x, (40.0, None, 41.0)) for name in SERIES}
    return ThermalPlot(window_s=600.0, data_seq=seq, series=series, dropouts=dropouts)


def run(**changes: Any) -> RunView:
    base: dict[str, Any] = dict(
        active=False, label="", file=None, elapsed_s=None, rows=0, stats=None, error=""
    )
    base.update(changes)
    return RunView(**base)


def snap(
    smp: ThermalSample | None = None,
    *,
    age: float | None = 0.5,
    pl: ThermalPlot | None = None,
    rv: RunView | None = None,
    detail: str = "answering",
    no_sample: bool = False,
) -> ThermalSnapshot:
    return ThermalSnapshot(
        sample=None if no_sample else (smp if smp is not None else sample()),
        sample_age_s=age,
        plot=pl if pl is not None else plot(),
        run=rv if rv is not None else run(),
        page_ok=True,
        page_detail=detail,
    )


@pytest.fixture
def page(qtbot: QtBot) -> ThermalPage:
    widget = ThermalPage(CONFIG)
    qtbot.addWidget(widget)
    widget.resize(1280, 676)
    widget.show()
    return widget


def test_builds_unavailable_first(page: ThermalPage) -> None:
    assert page._unavailable.isVisible()
    assert page._unavailable.full_text == NOT_AVAILABLE
    assert not page.run_button.isVisible()
    assert [page.cells[key].label_text() for key, _ in thermal_page.COLUMNS] == [
        "AIR TEMP",
        "RADIO TEMP",
        "POWER-ON",
        "FC HEARTBEAT",
        "AIR-UNIT MSG",
        "5 V RAIL",
        "BATTERY",
        "LINK LOSS",
    ]


def test_values_shown(page: ThermalPage) -> None:
    page.apply_thermal(snap())
    assert page.cells["air_temp"].value_text() == "52.0 °C"
    assert page.cells["radio_temp"].value_text() == "61.0 °C"
    assert page.cells["power_on"].value_text() == "0:02:05"
    assert page.cells["fc_hb"].value_text() == "0.4 s"
    assert page.cells["vcc"].value_text() == "5.02 V"
    assert page.cells["loss"].value_text() == "0.5 %"
    assert page.details["loss"].full_text == "CONNECTED"
    assert page.page_state.full_text == "temperature page: answering"


def test_none_temperature_is_em_dash(page: ThermalPage) -> None:
    page.apply_thermal(snap(sample(air_temp_c=None, air_temp_src="", radio_temp_c=None)))
    for key in ("air_temp", "radio_temp"):
        text = page.cells[key].value_text()
        assert text == theme.NO_VALUE
        assert "0" not in text


@pytest.mark.parametrize(
    ("source", "text"),
    [("page", "from temperature page"), ("mavlink", "from MAVLink"), ("", "no source")],
)
def test_source_text(page: ThermalPage, source: str, text: str) -> None:
    page.apply_thermal(snap(sample(air_temp_src=source)))
    assert page.details["air_temp"].full_text == text


def test_blank_battery_and_loss_show_no_value_detail(page: ThermalPage) -> None:
    page.apply_thermal(snap(sample(batt_v=None, loss_after_pct=None)))
    assert page.cells["battery"].value_text() == theme.NO_VALUE
    assert page.cells["loss"].value_text() == theme.NO_VALUE
    assert page.details["battery"].full_text == "no value"
    assert page.details["loss"].full_text == "no value"


def test_battery_detail_names_source_when_set(page: ThermalPage) -> None:
    page.apply_thermal(snap())
    assert page.details["battery"].full_text == "flight controller"


@pytest.mark.parametrize("dropout", [None, False, True])
def test_dropout_only_when_true(page: ThermalPage, dropout: bool | None) -> None:
    page.apply_thermal(snap(sample(dropout=dropout)))
    detail = page.details["fc_hb"]
    assert (detail.full_text == "DROPOUT") is (dropout is True)
    assert (theme.RED in detail.styleSheet()) is (dropout is True)


def test_spans_reach_both_plots(page: ThermalPage) -> None:
    page.apply_thermal(snap(pl=plot(1, ((-50.0, -40.0), (-10.0, 0.0)))))
    assert page.temp_plot.span_count() == 2
    assert page.link_plot.span_count() == 2
    assert set(page.temp_plot.series_names()) == {
        "air_temp",
        "radio_temp",
        "fc_imu_temp",
        "fc_mcu_temp",
    }
    assert set(page.link_plot.series_names()) == {"fc_hb_age", "air_msg_age", "loss_after"}


def test_unchanged_data_seq_does_not_redraw(
    page: ThermalPage, monkeypatch: pytest.MonkeyPatch
) -> None:
    page.apply_thermal(snap(pl=plot(4)))
    calls: list[str] = []
    original = PlotPanel.set_series

    def spy(self: PlotPanel, name: str, *args: Any, **kwargs: Any) -> None:
        calls.append(name)
        original(self, name, *args, **kwargs)

    monkeypatch.setattr(PlotPanel, "set_series", spy)
    page.apply_thermal(snap(pl=plot(4), age=1.0))
    assert calls == []
    page.apply_thermal(snap(pl=plot(5)))
    assert len(calls) == 7


@pytest.mark.parametrize("age", [3.5, None])
def test_stale_dims_and_shows_age(page: ThermalPage, age: float | None) -> None:
    page.apply_thermal(snap(age=age))
    cell = page.cells["air_temp"]
    assert cell.value_text() == "52.0 °C"
    assert theme.TEXT_DIM in cell.value.styleSheet()
    expected = "3.5 s ago" if age is not None else "no sample"
    assert page.details["air_temp"].full_text == expected
    page.apply_thermal(snap(sample(dropout=True), age=age))
    assert page.details["fc_hb"].full_text == expected


def test_fresh_not_dim(page: ThermalPage) -> None:
    page.apply_thermal(snap(age=2.9))
    assert theme.TEXT_DIM not in page.cells["air_temp"].value.styleSheet()


def test_no_sample(page: ThermalPage) -> None:
    page.apply_thermal(snap(no_sample=True, age=None))
    for key, _ in thermal_page.COLUMNS:
        assert page.cells[key].value_text() == theme.NO_VALUE
        assert page.details[key].full_text == "no sample"


def test_none_then_snapshot(page: ThermalPage) -> None:
    page.apply_thermal(snap())
    page.apply_thermal(None)
    assert page._unavailable.isVisible()
    assert not page.run_button.isVisible()
    page.apply_thermal(snap(pl=plot(1, ((-5.0, 0.0),))))
    assert not page._unavailable.isVisible()
    assert page.run_button.isVisible()
    assert page.temp_plot.span_count() == 1


def test_run_status_texts(page: ThermalPage) -> None:
    page.apply_thermal(snap())
    assert page.run_status.full_text == "not recording"
    page.apply_thermal(snap(rv=run(active=True, label="bench", elapsed_s=3725.0, rows=12)))
    assert page.run_status.full_text == "recording bench 1:02:05, 12 rows"
    page.apply_thermal(snap(rv=run(error="cannot create the run file")))
    assert page.run_status.full_text == "cannot create the run file"


def test_stats_text(page: ThermalPage) -> None:
    page.apply_thermal(snap())
    assert page.stats_label.full_text == "no run statistics yet"
    stats = RunStats(
        samples=100,
        duration_s=100.0,
        peak_temp_c=88.0,
        peak_at_s=90.0,
        first_dropout_at_s=60.0,
        temp_at_first_dropout_c=None,
        dropout_count=2,
        dropout_total_s=12.5,
        min_vcc_v=4.81,
        fc_reboots=0,
    )
    page.apply_thermal(snap(rv=run(stats=stats)))
    assert page.stats_label.full_text == (
        "last run: peak 88.0 °C at 0:01:30 | first dropout at 0:01:00, —"
        " | dropouts 2, 12.5 s in all | lowest 5 V 4.81 V"
    )


def test_button_follows_snapshot(page: ThermalPage, qtbot: QtBot) -> None:
    page.apply_thermal(snap())
    assert page.run_button.text() == "START RUN"
    with qtbot.waitSignal(page.startRequested, timeout=500):
        page.run_button.click()
    # The tap alone does not change the text (rule 4).
    assert page.run_button.text() == "START RUN"
    page.apply_thermal(snap(rv=run(active=True, elapsed_s=1.0, rows=1)))
    assert page.run_button.text() == "STOP RUN"
    with qtbot.waitSignal(page.stopRequested, timeout=500):
        page.run_button.click()
    assert page.run_button.text() == "STOP RUN"


def test_ages_only_do_no_style_work(page: ThermalPage, monkeypatch: pytest.MonkeyPatch) -> None:
    first = sample(dropout=True)
    page.apply_thermal(snap(first, age=0.5))
    QApplication.processEvents()
    calls: list[QWidget] = []
    original = QWidget.setStyleSheet

    def counting(self: QWidget, sheet: str) -> None:
        calls.append(self)
        original(self, sheet)

    monkeypatch.setattr(QWidget, "setStyleSheet", counting)
    later = dataclasses.replace(
        first, fc_hb_age_s=4.5, air_msg_age_s=1.6, since_up_s=126.0, page_age_s=1.0
    )
    page.apply_thermal(snap(later, age=0.6))
    assert calls == []


def test_button_is_touch_sized(page: ThermalPage) -> None:
    page.apply_thermal(snap())
    QApplication.processEvents()
    assert page.run_button.width() >= 48 and page.run_button.height() >= 48


def test_fits_with_widest_values(page: ThermalPage) -> None:
    widest = sample(
        air_temp_c=105.0,
        radio_temp_c=105.0,
        since_up_s=99 * 3600 + 59 * 60 + 59.0,
        fc_hb_age_s=999.9,
        air_msg_age_s=999.9,
        fc_vcc_v=14.99,
        batt_v=25.99,
        loss_after_pct=100.0,
        dropout=True,
    )
    stats = RunStats(
        samples=1,
        duration_s=1.0,
        peak_temp_c=105.0,
        peak_at_s=1.0,
        first_dropout_at_s=1.0,
        temp_at_first_dropout_c=105.0,
        dropout_count=99,
        dropout_total_s=999.9,
        min_vcc_v=4.5,
        fc_reboots=0,
    )
    page.apply_thermal(
        snap(widest, rv=run(active=True, label="x" * 20, elapsed_s=3600.0, rows=3600, stats=stats))
    )
    QApplication.processEvents()
    assert page.cells["power_on"].value_text() == "99:59:59"
    assert page.cells["fc_hb"].value_text() == "999.9 s"
    for child in page.findChildren(QWidget):
        if not child.isVisible():
            continue
        name = f"{type(child).__name__} {child.accessibleName()}"
        if type(child).__module__.startswith("gcspanel_app") or isinstance(
            child, QLabel | QPushButton
        ):
            corner = child.mapTo(page, QPoint(0, 0))
            assert corner.x() >= 0 and corner.y() >= 0, name
            assert corner.x() + child.width() <= page.width(), name
            assert corner.y() + child.height() <= page.height(), name
        if isinstance(child, QLabel):
            assert child.sizeHint().height() <= child.height(), child.text()
    for cell in page.cells.values():
        assert cell.value.text() == cell.value.full_text, cell.value_text()
        assert cell.value.sizeHint().height() <= cell.value.height()
    assert page.stats_label.text() == page.stats_label.full_text
    bottom = page.stats_label.mapTo(page, QPoint(0, page.stats_label.height())).y()
    assert bottom <= page.height() - theme.SPACING_PX
