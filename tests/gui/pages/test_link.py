from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QSizePolicy, QWidget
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
from gcspanel_app.widgets import PlotPanel, TouchButton

DASH = theme.NO_VALUE
Ignored = QSizePolicy.Policy.Ignored
PAGE_PX = 676  # 800 less navigation 56, status line 36, and footer 32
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


def stream(name: str, state: str = "OK") -> StreamView:
    return StreamView(name, "rx", state, 0.5, None, None, None, (), None)


def with_streams(snap: EngineSnapshot, streams: Sequence[StreamView]) -> EngineSnapshot:
    return replace(snap, link=replace(snap.link, streams=tuple(streams)))


def antenna_texts(page: LinkPage) -> list[str]:
    return [line.text() for line in page.antenna_lines if not line.isHidden()]


def loss_cells(page: LinkPage, key: str) -> tuple[str, str, str]:
    now, peak, average = page.loss_cells[key]
    return now.text(), peak.text(), average.text()


def plot_areas(page: LinkPage) -> tuple[float, ...]:
    return tuple(
        plot._left.boundingRect().height()
        for plot in (page.rssi_plot, page.loss_plot, page.fec_plot)
    )


def test_values(page: LinkPage) -> None:
    page.apply(snapshot())
    assert page.rssi_value.value_text() == "-50 dBm"
    assert antenna_texts(page) == ["0:0  -50 dBm", "1:0  -60 dBm"]
    assert page.rssi_stats.text() == "MIN -70  AVG 2  MAX 12"
    assert page.rssi_meter.text() == ""
    assert page.loss_value.value_text() == "0.0 %"
    assert loss_cells(page, "loss_after") == ("0.0 %", "12.5 %", "2.5 %")
    assert loss_cells(page, "loss_before") == ("5.0 %", "12.5 %", "2.5 %")
    assert page.fec_value.value_text() == "7"
    assert page.fec_peak.text() == "PEAK 12"
    session = page.session_label.full_text
    for part in ("SESSION", "MCS 1", "FEC VDM_RS", "K 8", "N 12", "BEST 0:0"):
        assert part in session
    # Frequency, bandwidth, bitrate, and SNR are in the status line.
    assert "MHz" not in session and not hasattr(page, "snr_tile")
    assert "assumed" not in session
    page.apply(snapshot(interval_assumed=True))
    assert "interval assumed" in page.session_label.full_text
    assert page.note_label.full_text == "1 sample per second; shorter events may leave no trace"


def test_mark_and_note_left_the_page(page: LinkPage) -> None:
    for name in ("mark_button", "markRequested", "note_row", "noteChosen"):
        assert not hasattr(page, name)
    assert "MARK FLICKER" not in [button.text() for button in page.findChildren(TouchButton)]


def test_small_loss_is_not_rounded_to_zero(page: LinkPage) -> None:
    page.apply(snapshot(RxState.LOSS, metrics=replace(NO_METRICS, loss_after_fec=0.0001)))
    assert page.loss_value.value_text() == "<0.1 %"


LOSS_TEXTS = [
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
]


def test_every_state_has_a_loss_case() -> None:
    assert {state for state, _, _ in LOSS_TEXTS} == set(RxState)


@pytest.mark.parametrize(("state", "after", "before"), LOSS_TEXTS)
def test_loss_text_per_state(page: LinkPage, state: RxState, after: str, before: str) -> None:
    page.apply(snapshot(state))
    assert page.loss_value.value_text() == after
    assert loss_cells(page, "loss_after")[0] == after
    assert loss_cells(page, "loss_before")[0] == before
    # Without a number the unit is hidden.
    assert page.loss_value.unit.isHidden() == (not after.endswith("%"))


def test_missing_values_are_dashes(page: LinkPage) -> None:
    snap = snapshot(metrics=NO_METRICS, rssi=(), freq_mhz=None, mcs=None, bw_mhz=None)
    page.apply(snap)
    page.apply(replace(snap, link=replace(snap.link, primary=None)))
    for value in (page.rssi_value, page.loss_value, page.fec_value):
        assert value.value_text() == DASH
        assert value.unit.isHidden()
    assert page.rssi_meter.text() == "no value"
    assert antenna_texts(page) == []
    assert "0" not in page.session_label.full_text


def test_error_count(page: LinkPage) -> None:
    page.apply(snapshot())
    assert page.errors_label.isHidden()
    page.apply(snapshot(RxState.ERRORS, metrics=replace(NO_METRICS, errors=12)))
    assert page.errors_label.text() == "12 errors"
    assert not page.errors_label.isHidden()
    assert theme.RED in page.errors_label.styleSheet()


def test_stale_values_are_dimmed_with_age(page: LinkPage) -> None:
    page.apply(snapshot(RxState.STALE, age_s=7.2))
    assert page.rssi_value.value_text() == "-50 dBm"
    for value in (page.rssi_value, page.loss_value, page.fec_value):
        assert theme.TEXT_DIM in value.value.styleSheet()
    assert page.rssi_meter.isHidden()
    assert page.session_label.full_text.endswith("7 s old")
    assert theme.TEXT_DIM in page.session_label.styleSheet()
    assert page.tag.text() == "STALE 7 s" and not page.tag.isHidden()
    page.apply(snapshot())
    assert theme.TEXT_DIM not in page.rssi_value.value.styleSheet()
    assert not page.rssi_meter.isHidden()
    assert page.tag.isHidden()


def test_disconnected_shows_no_last_values_but_keeps_the_plots(page: LinkPage) -> None:
    page.apply(snapshot(interval_assumed=True))
    page.apply(snapshot(RxState.DISCONNECTED, age_s=7.2, data_seq=2, interval_assumed=True))
    for value in (page.rssi_value, page.loss_value, page.fec_value):
        assert value.value_text() == DASH
    for key in ("loss_after", "loss_before"):
        assert loss_cells(page, key) == (DASH, DASH, DASH)
    assert antenna_texts(page) == []
    assert not any(char.isdigit() for char in page.rssi_stats.text())
    assert page.rssi_meter.isHidden() and page.rssi_meter.fraction() is None
    session = page.session_label.full_text
    assert not any(char.isdigit() for char in session)
    assert "VDM_RS" not in session and "assumed" not in session
    assert page.rssi_plot.series_names() == ("rssi:0:0", "rssi:1:0")
    assert set(page.loss_plot.series_names()) == {"loss_before", "loss_after"}
    assert page.fec_plot.series_names() == ("fec_rec",)
    assert page.tag.text() == "DISCONNECTED 7 s"
    page.apply(snapshot())
    assert page.rssi_value.value_text() == "-50 dBm"
    assert not page.rssi_meter.isHidden()


def test_old_record_without_output_has_no_loss(page: LinkPage) -> None:
    page.apply(snapshot(RxState.STALE, interval={"all": 100, "out": 0}, age_s=7.0))
    assert page.loss_value.value_text() == DASH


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
    assert loss_cells(page, "loss_after")[0] == DASH
    assert loss_cells(page, "loss_before")[0] == DASH


def test_series_and_markers(page: LinkPage) -> None:
    marker = Marker(4, 90.0, 990.0, None)
    page.apply(snapshot(markers=[marker]))
    assert page.rssi_plot.series_names() == ("rssi:0:0", "rssi:1:0")
    assert len(set(page._styles.values())) == 2
    assert set(page.loss_plot.series_names()) == {"loss_before", "loss_after"}
    assert page.fec_plot.series_names() == ("fec_rec",)
    for plot in (page.rssi_plot, page.loss_plot, page.fec_plot):
        assert plot.marker_numbers() == (4,)
    # Only the first row shows flags.
    assert page.rssi_plot._flag_text(4) == "M04"
    page.apply(snapshot(markers=[replace(marker, note="flicker")], data_seq=2))
    assert page.rssi_plot._flag_text(4) == "M04 FLICKER"
    page.apply(snapshot(rssi=(-50,), data_seq=3))
    assert page.rssi_plot.series_names() == ("rssi:0:0",)
    assert page.rssi_plot.marker_numbers() == ()


def test_packet_series_use_their_roles(page: LinkPage) -> None:
    page.apply(snapshot())
    for plot, name in (
        (page.loss_plot, "loss_before"),
        (page.loss_plot, "loss_after"),
        (page.fec_plot, "fec_rec"),
    ):
        pen = plot._series[name].line.opts["pen"]
        assert pen.color().name() == theme.series_style(name).color  # type: ignore[arg-type]


def test_line_sample_equals_the_pen_of_its_series(page: LinkPage) -> None:
    page.apply(snapshot(rssi=(-50, -60, -40)))
    names = ["rssi:2:0", "rssi:0:0", "rssi:1:0"]  # the best first
    shown = [line for line in page.antenna_lines if not line.isHidden()]
    assert [line.text().split()[0] for line in shown] == ["2:0", "0:0", "1:0"]
    for line, name in zip(shown, names, strict=True):
        pen = page.rssi_plot._series[name].line.opts["pen"]
        style = line.sample.style_
        assert style is not None
        assert pen.color().name() == style.color
        assert tuple(pen.dashPattern()) == style.dash
        assert pen.widthF() == style.width


@pytest.mark.parametrize(
    ("rssi", "lines"),
    [
        ((), []),
        ((-50,), ["0:0  -50 dBm"]),
        ((-60, -50, -70), ["1:0  -50 dBm", "0:0  -60 dBm", "2:0  -70 dBm"]),
        (
            (-50, -51, -52, -53, -54, -55, -56, -57),
            ["0:0  -50 dBm", "1:0  -51 dBm", "+6 more antennas"],
        ),
    ],
)
def test_antenna_lines(page: LinkPage, rssi: Sequence[int], lines: list[str]) -> None:
    page.apply(snapshot(rssi=rssi))
    assert antenna_texts(page) == lines
    if lines and lines[-1].startswith("+"):
        assert page.antenna_lines[-1].sample.style_ is None


def test_weak_best_rssi_shows_its_number(page: LinkPage) -> None:
    page.apply(snapshot(rssi=(-97,)))
    assert page.rssi_value.value_text() == "-97 dBm"
    assert page.rssi_meter.text() == ""


def test_remote_address_is_not_displayed(page: LinkPage) -> None:
    snap = snapshot()
    primary = snap.link.primary
    assert primary is not None
    remote = tuple(replace(view, remote_addr=987654) for view in primary.antennas)
    primary = replace(primary, antennas=remote, best=remote[0])
    samples = ((-1.0, 0.0), (-60.0, -60.0))
    plots = replace(snap.link.plots, series={**snap.link.plots.series, "rssi:1:0:987654": samples})
    page.apply(replace(snap, link=replace(snap.link, primary=primary, plots=plots)))
    texts = antenna_texts(page)
    assert texts[0].startswith("0:0 node ") and texts[1].startswith("1:0 node ")
    assert "-60 dBm" in texts[1]
    assert "BEST 0:0 node " in page.session_label.full_text
    label = page.rssi_plot._series["rssi:1:0:987654"].label.toPlainText()
    assert label.startswith("1:0 node ")
    labels = [label.text() for label in page.findChildren(QLabel)]
    assert not any("987654" in text for text in labels)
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
    assert page.tag.text() == "PAUSED" and not page.tag.isHidden()
    marker = Marker(1, 90.0, 990.0, None)
    page.apply(snapshot(data_seq=2, rssi=(-70,), markers=[marker], window_min=1))
    assert page.rssi_value.value_text() == "-70 dBm"
    assert page.rssi_plot._series["rssi:0:0"].y[-1] == 1.0
    assert page.loss_plot.marker_numbers() == ()
    assert page.rssi_plot.x_range() == (-300, 0)
    click(page.pause_button)
    assert page.tag.isHidden()
    assert page.rssi_plot._series["rssi:0:0"].y[-1] == 2.0
    assert page.fec_plot.marker_numbers() == (1,)
    assert page.loss_plot.x_range() == (-60, 0)
    assert page.fec_plot.x_range() == (-60, 0)


def test_toolbar_signals(page: LinkPage) -> None:
    minutes: list[int] = []
    pressed: list[str] = []
    page.windowChanged.connect(minutes.append)
    page.exportRequested.connect(lambda: pressed.append("export"))
    segments = page.window_segments
    assert [segments.button(i).text() for i in range(3)] == ["1 MIN", "5 MIN", "15 MIN"]
    for index in (0, 2, 1):
        click(segments.button(index))
    assert minutes == [1, 15, 5]
    click(page.export_button)
    assert pressed == ["export"]
    # The snapshot decides which window is shown as selected.
    click(segments.button(2))
    page.apply(snapshot(window_min=1))
    assert segments.current() == 0
    assert segments.button(0).isChecked()


def test_loss_scale(page: LinkPage) -> None:
    page.apply(snapshot(data_seq=1))
    assert page.scale_segments.button(1).text() == "0-20 %"
    assert page.loss_plot.y_range() == (0, 2)
    click(page.scale_segments.button(1))
    assert page.loss_plot.y_range() == (0, 20)
    click(page.scale_segments.button(0))
    assert page.loss_plot.y_range() == (0, 2)


def test_stream_band_follows_the_stream_list(page: LinkPage) -> None:
    """Moved from the shell tests with the stream row (plan ui-signal S6)."""
    snap = snapshot()
    page.apply(with_streams(snap, ()))
    assert page.stream_texts() == []
    assert not page.no_streams_label.isHidden()
    page.apply(with_streams(snap, (stream("video rx"), stream("tunnel rx", "NO SIGNAL"))))
    assert page.stream_texts() == [("video rx", "OK"), ("tunnel rx", "NO SIGNAL")]
    assert page.no_streams_label.isHidden()
    page.apply(with_streams(snap, [stream(f"s{n}") for n in range(5)]))
    assert [name for name, _ in page.stream_texts()] == [f"s{n}" for n in range(5)]
    assert page.stream_pager.isHidden()

    page.apply(with_streams(snap, [stream(f"s{n}") for n in range(6)]))
    assert not page.stream_pager.isHidden()
    assert [name for name, _ in page.stream_texts()] == ["s0", "s1", "s2", "s3"]
    click(page.stream_pager.next_button)
    assert [name for name, _ in page.stream_texts()] == ["s4", "s5"]
    page.apply(with_streams(snap, (stream("video rx"),)))
    assert page.stream_texts() == [("video rx", "OK")]
    assert page.stream_pager.isHidden()


def test_sixty_four_streams_and_long_ids(page: LinkPage) -> None:
    streams = [stream(f"stream number {n} with a long name") for n in range(64)]
    page.apply(with_streams(snapshot(), streams))
    assert page.stream_pager.text() == "1 / 16"
    for _ in range(15):
        click(page.stream_pager.next_button)
    shown = page.stream_texts()
    assert len(shown) == 4
    for name, _ in shown:
        assert name.endswith("\N{HORIZONTAL ELLIPSIS}") and len(name) <= 14


def test_disconnected_shows_disconnected_on_each_stream_badge(page: LinkPage) -> None:
    """Moved from the shell tests with the stream row (plan ui-signal S6)."""
    page.apply(snapshot())
    assert page.stream_texts() == [("video rx", "OK")]
    gone = snapshot(RxState.DISCONNECTED, age_s=7.2, data_seq=2)
    page.apply(with_streams(gone, (stream("video rx", "DISCONNECTED"),)))
    assert page.stream_texts() == [("video rx", "DISCONNECTED")]
    page.apply(snapshot(RxState.DISCONNECTED, age_s=7.2, data_seq=3))
    assert page.stream_texts() == [("video rx", "DISCONNECTED")]


def assert_fits(page: QWidget) -> None:
    for child in page.findChildren(QWidget):
        if child.isVisible():
            corner = child.mapTo(page, QPoint(0, 0))
            assert corner.x() >= 0 and corner.y() >= 0
            assert corner.x() + child.width() <= page.width(), child
            assert corner.y() + child.height() <= page.height(), child
    for label in page.findChildren(QLabel):
        if label.isVisible() and label.sizePolicy().horizontalPolicy() != Ignored:
            assert label.width() >= label.sizeHint().width(), label.text()
            assert label.height() >= label.sizeHint().height(), label.text()
    for button in page.findChildren(TouchButton):
        if button.isVisible():
            assert button.width() >= 48 and button.height() >= 48
            assert button.width() >= button.sizeHint().width(), button.text()


@pytest.mark.parametrize(
    ("state", "streams"),
    [
        (RxState.OK, 5),
        (RxState.NO_SIGNAL, 64),
        (RxState.STALE, 6),
        (RxState.DISCONNECTED, 0),
    ],
)
def test_fits_minimum_size(
    themed: None, page: LinkPage, cfg: Config, state: RxState, streams: int
) -> None:
    snap = snapshot(
        state,
        metrics=RxMetrics(1.0, 0.999, 12345, 99, 88_250_000.0, 1.0, True),
        rssi=(-50, -60, -70, -80, -90, -100, -101, -102),
        markers=[Marker(1000, 99.0, 999.0, "artifact")],
        interval_assumed=True,
        age_s=1234.0 if state in (RxState.STALE, RxState.DISCONNECTED) else 0.5,
    )
    states = list(RxState)
    views = [stream(f"stream {n} long id", states[n % len(states)]) for n in range(streams)]
    page.apply(with_streams(snap, views))
    page.resize(cfg.ui.min_width, PAGE_PX)
    page.show()
    QApplication.processEvents()
    assert (page.width(), page.height()) == (1280, PAGE_PX)
    assert_fits(page)
    rssi, loss, fec = plot_areas(page)
    assert rssi >= 150 and loss >= 125 and fec >= 60, (rssi, loss, fec)
    assert page.tag.isVisible() == (state in (RxState.STALE, RxState.DISCONNECTED))
    # Extra height goes to the plots.
    page.resize(1280, 900)
    QApplication.processEvents()
    bigger = plot_areas(page)
    assert all(new > old for new, old in zip(bigger, (rssi, loss, fec), strict=True))
