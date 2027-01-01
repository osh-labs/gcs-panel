from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from pytestqt.qtbot import QtBot

from gcspanel.config import Config, load_config
from gcspanel.engine import EngineSnapshot
from gcspanel.monitor import BASE_SERIES, LinkSnapshot, Marker, PlotData, StreamView
from gcspanel.wfb.history import WindowStats
from gcspanel.wfb.model import (
    AntennaEntry,
    RxMetrics,
    RxRecord,
    RxState,
    SessionInfo,
    antenna_views,
    best_antenna,
)
from gcspanel_app import theme
from gcspanel_app.pages.link import LinkPage
from gcspanel_app.widgets import PlotPanel, Tile, TouchButton

DASH = theme.NO_VALUE
NO_METRICS = RxMetrics(None, None, None, None, None, 1.0, False)


def antenna(ant: int, rssi: int) -> AntennaEntry:
    return AntennaEntry(ant, 5825, 1, 20, 100, rssi - 2, rssi, rssi + 2, 18, 20, 22)


def snapshot(
    state: RxState = RxState.OK,
    *,
    metrics: RxMetrics | None = None,
    interval: dict[str, int] | None = None,
    rssi: Sequence[int] = (-50, -60),
    age_s: float | None = 0.5,
    data_seq: int = 1,
    markers: Sequence[Marker] = (),
    t_mono: float = 100.0,
    window_min: int = 5,
    **link: Any,
) -> EngineSnapshot:
    entries = tuple(antenna(index << 8, value) for index, value in enumerate(rssi))
    record = RxRecord(
        stream_id="video rx",
        timestamp=1.0,
        interval=interval if interval is not None else {"all": 100, "out": 90},
        total={},
        antennas=entries,
        session=SessionInfo("VDM_RS", 8, 12),
        session_reported=True,
    )
    views = antenna_views(record)
    view = StreamView(
        stream_id="video rx",
        kind="rx",
        state=state.value,
        age_s=age_s,
        rx=record,
        tx=None,
        metrics=metrics or RxMetrics(0.05, 0.0, 7, 0, 8_250_000.0, 1.0, False),
        antennas=views,
        best=best_antenna(views),
    )
    names = [*BASE_SERIES, *(f"rssi:{index}:0" for index in range(len(rssi)))]
    window_s = window_min * 60.0
    plots = PlotData(
        window_s=window_s,
        data_seq=data_seq,
        series={name: ((-2.0, -1.0, 0.0), (1.0, None, float(data_seq))) for name in names},
        stats={name: WindowStats(1.0, -70.0, 12.5, 2.5, 2) for name in names},
        markers=tuple((marker.t_mono - t_mono, marker.number) for marker in markers),
    )
    values: dict[str, Any] = {
        "seq": 1,
        "t_mono": t_mono,
        "t_utc": 1000.0,
        "connected": state is not RxState.DISCONNECTED,
        "primary_id": "video rx",
        "primary": view,
        "streams": (view,),
        "wfb_version": None,
        "channel": 165,
        "region": None,
        "freq_mhz": 5825,
        "bw_mhz": 20,
        "mcs": 1,
        "channel_mismatch": False,
        "interval_s": 1.0,
        "interval_assumed": False,
        "last_record_age_s": age_s,
        "markers": tuple(markers),
        "plots": plots,
        "recording": False,
        "rec_elapsed_s": None,
        "rec_file": None,
        "parse_errors": 0,
    }
    return EngineSnapshot(
        link=LinkSnapshot(**(values | link)),
        preflight=(),
        preflight_active=False,
        manual={},
        host="",
    )


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    return load_config(env={"XDG_CONFIG_HOME": str(tmp_path)}, cwd=tmp_path).config


@pytest.fixture
def themed(qapp: QApplication) -> Iterator[None]:
    palette, font, sheet = qapp.palette(), qapp.font(), qapp.styleSheet()
    theme.apply_theme(qapp)
    yield
    qapp.setPalette(palette)
    qapp.setFont(font)
    qapp.setStyleSheet(sheet)


@pytest.fixture
def page(qtbot: QtBot, cfg: Config) -> LinkPage:
    widget = LinkPage(cfg)
    qtbot.addWidget(widget)
    return widget


def click(button: QWidget) -> None:
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


def overlay_texts(page: LinkPage) -> list[str]:
    return [label.text() if not label.isHidden() else "" for label in page._overlays]


def test_values(page: LinkPage) -> None:
    page.apply(snapshot())
    assert page.rssi_tile.value_text() == "-50"
    assert page.rssi_tile.lines_text() == "1:0  -60 dBm\nmin -70  avg 2  max 12"
    assert page.rssi_meter.text() == ""
    assert page.snr_tile.value_text() == "20"
    assert page.loss_after_tile.value_text() == "0.0 %"
    assert page.loss_before_tile.value_text() == "5.0 %"
    assert page.loss_before_tile.lines_text() == "peak 12.5 %\navg 2.5 %"
    assert page.fec_tile.value_text() == "7"
    assert page.bitrate_tile.value_text() == "8.25"
    session = page.session_label.text()
    for part in ("5825 MHz", "MCS 1", "20 MHz", "VDM_RS", "k 8", "n 12"):
        assert part in session
    assert "assumed" not in session
    page.apply(snapshot(interval_assumed=True))
    assert "interval assumed" in page.session_label.text()


def test_small_loss_is_not_rounded_to_zero(page: LinkPage) -> None:
    page.apply(snapshot(RxState.LOSS, metrics=replace(NO_METRICS, loss_after_fec=0.0001)))
    assert page.loss_after_tile.value_text() == "<0.1 %"


@pytest.mark.parametrize(
    ("state", "after", "before"),
    [
        (RxState.DISCONNECTED, DASH, DASH),
        (RxState.STALE, "0.0 %", "5.0 %"),
        (RxState.NO_SIGNAL, "no value", "no value"),
        (RxState.NO_SESSION, DASH, DASH),
        (RxState.ERRORS, DASH, DASH),
        (RxState.NO_OUTPUT, DASH, DASH),
        (RxState.LOSS, "0.0 %", "5.0 %"),
        (RxState.FEC_ACTIVE, "0.0 %", "5.0 %"),
        (RxState.OK, "0.0 %", "5.0 %"),
        (RxState.UNKNOWN, DASH, "5.0 %"),
    ],
)
def test_loss_text_per_state(page: LinkPage, state: RxState, after: str, before: str) -> None:
    page.apply(snapshot(state))
    assert page.loss_after_tile.value_text() == after
    assert page.loss_before_tile.value_text() == before


def test_missing_values_are_dashes(page: LinkPage) -> None:
    snap = snapshot(metrics=NO_METRICS, rssi=(), freq_mhz=None, mcs=None, bw_mhz=None)
    page.apply(snap)
    page.apply(replace(snap, link=replace(snap.link, primary=None)))
    for tile in (
        page.rssi_tile,
        page.snr_tile,
        page.loss_after_tile,
        page.loss_before_tile,
        page.fec_tile,
        page.bitrate_tile,
    ):
        assert tile.value_text() == DASH
    assert page.rssi_meter.text() == "no value"
    assert "0" not in page.session_label.text()


def test_error_count(page: LinkPage) -> None:
    page.apply(snapshot(RxState.ERRORS, metrics=replace(NO_METRICS, errors=12)))
    assert "12 errors" in page.loss_after_tile.lines_text()


def test_stale_values_are_dimmed_with_age(page: LinkPage) -> None:
    page.apply(snapshot(RxState.STALE, age_s=7.2))
    assert page.rssi_tile.value_text() == "-50"
    for tile in (page.rssi_tile, page.snr_tile, page.loss_after_tile, page.bitrate_tile):
        assert theme.TEXT_DIM in tile._value.styleSheet()
        assert "7 s old" in tile.lines_text()
    assert page.rssi_meter.isHidden()
    assert "7 s old" in page.session_label.text()
    assert theme.TEXT_DIM in page.session_label.styleSheet()
    assert overlay_texts(page) == ["STALE 7 s old"] * 2
    page.apply(snapshot())
    assert theme.TEXT_DIM not in page.rssi_tile._value.styleSheet()
    assert not page.rssi_meter.isHidden()
    assert overlay_texts(page) == ["", ""]


def test_disconnected_shows_no_last_values_but_keeps_the_plots(page: LinkPage) -> None:
    page.apply(snapshot(interval_assumed=True))
    page.apply(snapshot(RxState.DISCONNECTED, age_s=7.2, data_seq=2, interval_assumed=True))
    tiles = page.findChildren(Tile)
    assert len(tiles) == 6
    for tile in tiles:
        assert tile.value_text() == DASH
        assert not any(char.isdigit() for char in tile.lines_text())
    assert page.rssi_meter.isHidden() and page.rssi_meter.fraction() is None
    assert not any(char.isdigit() for char in page.session_label.text())
    assert "VDM_RS" not in page.session_label.text()
    assert "assumed" not in page.session_label.text()
    assert page.rssi_plot.series_names() == ("rssi:0:0", "rssi:1:0")
    assert set(page.loss_plot.series_names()) == {"loss_before", "loss_after", "fec_rec"}
    assert overlay_texts(page) == ["DISCONNECTED 7 s old"] * 2
    page.apply(snapshot())
    assert page.rssi_tile.value_text() == "-50"
    assert not page.rssi_meter.isHidden()


def test_old_record_without_output_has_no_loss(page: LinkPage) -> None:
    page.apply(snapshot(RxState.STALE, interval={"all": 100, "out": 0}, age_s=7.0))
    assert page.loss_after_tile.value_text() == DASH


@pytest.mark.parametrize("state", [RxState.DISCONNECTED, RxState.STALE])
@pytest.mark.parametrize("live", [RxState.UNKNOWN, RxState.NO_SESSION])
def test_old_record_without_live_loss_has_no_loss(
    page: LinkPage, state: RxState, live: RxState
) -> None:
    # A record without "all" is UNKNOWN; a reported but empty session is NO SESSION.
    snap = snapshot(state, interval={"out": 90} if live is RxState.UNKNOWN else None, age_s=7.0)
    primary = snap.link.primary
    assert primary is not None and primary.rx is not None
    if live is RxState.NO_SESSION:
        primary = replace(primary, rx=replace(primary.rx, session=None))
    page.apply(replace(snap, link=replace(snap.link, primary=primary)))
    assert page.loss_after_tile.value_text() == DASH
    assert page.loss_before_tile.value_text() == DASH


def test_series_and_markers(page: LinkPage) -> None:
    marker = Marker(4, 90.0, 990.0, None)
    page.apply(snapshot(markers=[marker]))
    assert page.rssi_plot.series_names() == ("rssi:0:0", "rssi:1:0")
    assert len(set(page._styles.values())) == 2
    assert set(page.loss_plot.series_names()) == {"loss_before", "loss_after", "fec_rec"}
    assert page.rssi_plot.marker_numbers() == (4,)
    assert page.loss_plot.marker_numbers() == (4,)
    page.apply(snapshot(rssi=(-50,), data_seq=2))
    assert page.rssi_plot.series_names() == ("rssi:0:0",)
    assert page.rssi_plot.marker_numbers() == ()


def test_remote_address_is_not_displayed(page: LinkPage) -> None:
    snap = snapshot()
    primary = snap.link.primary
    assert primary is not None
    remote = tuple(replace(view, remote_addr=987654) for view in primary.antennas)
    primary = replace(primary, antennas=remote, best=remote[0])
    samples = ((-1.0, 0.0), (-60.0, -60.0))
    plots = replace(snap.link.plots, series={**snap.link.plots.series, "rssi:1:0:987654": samples})
    page.apply(replace(snap, link=replace(snap.link, primary=primary, plots=plots)))
    assert "1:0 node 1  -60 dBm" in page.rssi_tile.lines_text()
    assert page.rssi_plot._series["rssi:1:0:987654"].label.toPlainText() == "1:0 node 1"
    texts = [label.text() for label in page.findChildren(QLabel)]
    assert not any("987654" in text for text in texts)


def test_draws_only_new_data(page: LinkPage, monkeypatch: pytest.MonkeyPatch) -> None:
    drawn: list[str] = []
    original = PlotPanel.set_series

    def spy(self: PlotPanel, name: str, *args: Any, **kwargs: Any) -> None:
        drawn.append(name)
        original(self, name, *args, **kwargs)

    monkeypatch.setattr(PlotPanel, "set_series", spy)
    page.apply(snapshot(data_seq=1))
    assert len(drawn) == 5
    page.apply(snapshot(data_seq=1))
    assert len(drawn) == 5
    page.apply(snapshot(data_seq=2))
    assert len(drawn) == 10


def test_pause(page: LinkPage) -> None:
    page.apply(snapshot(data_seq=1))
    click(page.pause_button)
    assert overlay_texts(page) == ["PAUSED", "PAUSED"]
    marker = Marker(1, 90.0, 990.0, None)
    page.apply(snapshot(data_seq=2, rssi=(-70,), markers=[marker], window_min=1))
    assert page.rssi_tile.value_text() == "-70"
    assert page.rssi_plot._series["rssi:0:0"].y[-1] == 1.0
    assert page.loss_plot.marker_numbers() == ()
    assert page.rssi_plot.x_range() == (-300, 0)
    click(page.pause_button)
    assert overlay_texts(page) == ["", ""]
    assert page.rssi_plot._series["rssi:0:0"].y[-1] == 2.0
    assert page.loss_plot.marker_numbers() == (1,)
    assert page.loss_plot.x_range() == (-60, 0)


def test_toolbar_signals(page: LinkPage) -> None:
    minutes: list[int] = []
    pressed: list[str] = []
    page.windowChanged.connect(minutes.append)
    page.markRequested.connect(lambda: pressed.append("mark"))
    page.exportRequested.connect(lambda: pressed.append("export"))
    for button in page.window_buttons.buttons():
        click(button)
    assert minutes == [1, 5, 15]
    click(page.mark_button)
    click(page.export_button)
    assert pressed == ["mark", "export"]
    # The snapshot decides which window is shown as selected.
    page.apply(snapshot(window_min=5))
    assert page.window_buttons.checkedId() == 5


def test_loss_scale(page: LinkPage) -> None:
    page.apply(snapshot(data_seq=1))
    assert page.loss_plot.y_range() == (0, 2)
    click(page.scale_button)
    assert page.loss_plot.y_range() == (0, 20)
    click(page.scale_button)
    assert page.loss_plot.y_range() == (0, 2)


def test_note_row(page: LinkPage) -> None:
    notes: list[tuple[int, str]] = []
    page.noteChosen.connect(lambda number, note: notes.append((number, note)))
    marker = Marker(3, 100.0, 1000.0, None)
    page.apply(snapshot())
    assert page.note_row.isHidden()
    page.apply(snapshot(markers=[marker], t_mono=109.9))
    assert not page.note_row.isHidden()
    page.apply(snapshot(markers=[marker], t_mono=110.0))
    assert page.note_row.isHidden()
    page.apply(snapshot(markers=[marker], t_mono=101.0))
    assert [button.text() for button in page.note_buttons] == [
        "flicker",
        "freeze",
        "artifact",
        "other",
    ]
    click(page.note_buttons[1])
    assert notes == [(3, "freeze")]
    assert page.note_row.isHidden()
    # The next snapshot may not hold the note yet.
    page.apply(snapshot(markers=[marker], t_mono=101.1))
    assert page.note_row.isHidden()


@pytest.mark.parametrize("state", [RxState.OK, RxState.NO_SIGNAL, RxState.STALE])
def test_fits_minimum_size(themed: None, page: LinkPage, cfg: Config, state: RxState) -> None:
    page.apply(
        snapshot(
            state,
            metrics=RxMetrics(1.0, 0.999, 12345, 99, 88_250_000.0, 1.0, True),
            rssi=(-50, -60, -70, -80, -90, -100),
            markers=[Marker(1000, 99.0, 999.0, None)],
            interval_assumed=True,
            age_s=1234.0 if state is RxState.STALE else 0.5,
        )
    )
    page.resize(cfg.ui.min_width, cfg.ui.min_height)
    page.show()
    QApplication.processEvents()
    assert (page.width(), page.height()) == (cfg.ui.min_width, cfg.ui.min_height)
    assert page.note_row.isVisible()
    for child in page.findChildren(QWidget):
        if child.isVisible():
            corner = child.mapTo(page, QPoint(0, 0))
            assert corner.x() >= 0 and corner.y() >= 0
            assert corner.x() + child.width() <= page.width()
            assert corner.y() + child.height() <= page.height()
    for label in page.findChildren(QLabel):
        if label.isVisible():
            assert label.width() >= label.sizeHint().width(), label.text()
            assert label.height() >= label.sizeHint().height(), label.text()
    for button in page.findChildren(TouchButton):
        assert button.width() >= 48 and button.height() >= 48
        assert button.width() >= button.sizeHint().width()
    for plot in (page.rssi_plot, page.loss_plot):
        assert plot.height() >= 120
