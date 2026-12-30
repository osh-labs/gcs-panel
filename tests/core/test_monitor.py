from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from gcspanel.clock import FakeClock
from gcspanel.config import Config, load_config
from gcspanel.monitor import MAX_MARKERS, LinkMonitor, StreamView
from gcspanel.recorder import SessionRecorder
from gcspanel.wfb.client import Connected, Disconnected, Line, Overflow

VIDEO = "video rx"
T0 = 1_800_000_000.0


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    return load_config(env={"HOME": str(tmp_path)}, cwd=tmp_path).config


class Link:
    """A monitor fed by hand. Records carry the fake UTC time unless told otherwise."""

    def __init__(
        self, cfg: Config, clock: FakeClock, recorder: SessionRecorder | None = None
    ) -> None:
        self.clock = clock
        self.monitor = LinkMonitor(cfg, clock=clock, recorder=recorder)

    def connect(self) -> None:
        self.monitor.handle(Connected(self.clock.monotonic(), self.clock.utc()))

    def disconnect(self) -> None:
        self.monitor.handle(Disconnected(self.clock.monotonic(), self.clock.utc(), "test"))

    def send(self, record: object) -> None:
        data = record if isinstance(record, bytes) else json.dumps(record).encode()
        self.monitor.handle(Line(self.clock.monotonic(), self.clock.utc(), data))

    def rx(self, stream: str = VIDEO, **options: Any) -> None:
        self.send(rx(stream, timestamp=self.clock.utc(), **options))


@pytest.fixture
def link(cfg: Config, fake_clock: FakeClock) -> Link:
    return Link(cfg, fake_clock)


def antenna(ant: int = 0, *, rssi: int = -50, freq: int = 5825) -> dict[str, int]:
    return {
        "ant": ant,
        "freq": freq,
        "mcs": 1,
        "bw": 20,
        "pkt_recv": 100,
        "rssi_avg": rssi,
        "snr_avg": 30,
    }


def rx(
    stream: str = VIDEO,
    *,
    timestamp: float = T0,
    antennas: list[dict[str, int]] | None = None,
    **counts: int,
) -> dict[str, object]:
    values = {"all": 100, "out": 80, "lost": 0, "fec_rec": 0, "dec_err": 0, "bad": 0}
    values |= {"out_bytes": 1000, "frags": 100, "frags_lost": 0} | counts
    return {
        "type": "rx",
        "id": stream,
        "timestamp": timestamp,
        "packets": {key: [n, n] for key, n in values.items()},
        "rx_ant_stats": [antenna()] if antennas is None else antennas,
        "session": {"fec_type": "VDM_RS", "fec_k": 8, "fec_n": 12},
    }


def tx(stream: str = "mavlink tx") -> dict[str, object]:
    return {"type": "tx", "id": stream, "timestamp": T0, "packets": {"injected": [5, 5]}}


def settings(**common: object) -> dict[str, object]:
    return {"type": "settings", "settings": {"common": common}}


def primary(link: Link) -> StreamView:
    view = link.monitor.tick().primary
    assert view is not None
    return view


def ys(link: Link, name: str) -> tuple[float | None, ...]:
    return link.monitor.tick().plots.series[name][1]


def test_primary_view_before_any_record(link: Link) -> None:
    view = primary(link)
    assert (view.state, view.age_s, view.rx) == ("DISCONNECTED", None, None)
    link.connect()
    link.clock.advance(1.0)
    view = primary(link)
    assert (view.state, view.age_s, view.kind) == ("UNKNOWN", 1.0, "rx")
    assert link.monitor.tick().streams == ()
    link.clock.advance(2.5)
    assert primary(link).state == "STALE"


def test_closed_socket_is_disconnected_at_once(link: Link) -> None:
    link.connect()
    link.rx()
    link.send(tx() | {"packets": {"injected": [5, 5], "dropped": [0, 0]}})
    assert [view.state for view in link.monitor.tick().streams] == ["OK", "OK"]
    link.disconnect()
    snapshot = link.monitor.tick()
    assert not snapshot.connected
    assert [view.state for view in snapshot.streams] == ["DISCONNECTED", "DISCONNECTED"]


def test_silent_socket_is_stale_only_after_the_limit(link: Link) -> None:
    link.connect()
    link.rx()
    link.clock.advance(3.0)
    assert primary(link).state == "OK"
    link.clock.advance(0.01)
    snapshot = link.monitor.tick()
    assert snapshot.primary is not None and snapshot.primary.state == "STALE"
    assert snapshot.connected
    assert snapshot.last_record_age_s == pytest.approx(3.01)


def test_zero_packets_is_no_signal_without_a_loss_value(link: Link) -> None:
    link.connect()
    link.rx(antennas=[], all=0, out=0, frags=0, out_bytes=0)
    view = primary(link)
    assert view.state == "NO SIGNAL"
    assert view.metrics is not None
    assert view.metrics.loss_before_fec is None and view.metrics.loss_after_fec is None
    assert ys(link, "loss_after") == (None,)
    assert ys(link, "best_rssi") == (None,)
    assert ys(link, "bitrate") == (0.0,)


def test_streams_update_independently(link: Link) -> None:
    link.connect()
    link.rx()
    link.clock.advance(2.0)
    link.rx("tunnel rx", lost=20)
    link.send(tx())
    link.clock.advance(1.5)
    views = {view.stream_id: view for view in link.monitor.tick().streams}
    assert [(v.kind, v.age_s, v.state) for v in views.values()] == [
        ("rx", 3.5, "STALE"),
        ("rx", 1.5, "LOSS"),
        ("tx", 1.5, "UNKNOWN"),
    ]
    assert views["mavlink tx"].tx is not None and views["mavlink tx"].metrics is None


def test_stream_count_is_bounded_and_keeps_room_for_the_primary(link: Link) -> None:
    link.connect()
    for number in range(100):
        link.rx(f"stream {number}")
    link.rx()
    snapshot = link.monitor.tick()
    assert len(snapshot.streams) == 64
    assert snapshot.primary is not None and snapshot.primary.state == "OK"


def test_series_values_and_stats(link: Link) -> None:
    link.connect()
    link.rx(out=75, lost=25, frags=200, frags_lost=10, fec_rec=3)
    link.clock.advance(1.0)
    link.rx(antennas=[antenna(rssi=-60)])
    plots = link.monitor.tick().plots
    assert plots.series["loss_after"] == ((-1.0, 0.0), (25.0, 0.0))
    assert plots.series["loss_before"][1] == (5.0, 0.0)
    assert plots.series["fec_rec"][1] == (3, 0)
    assert plots.series["bitrate"][1] == (8000.0, 8000.0)
    assert plots.stats["loss_after"].average == 12.5
    # The mean power of -50 and -60 dBm, not -55.
    for name in ("best_rssi", "rssi:0:0"):
        assert plots.stats[name].average == pytest.approx(-52.596, abs=0.001)


def test_an_antenna_that_disappears_leaves_a_gap(link: Link) -> None:
    link.connect()
    link.rx(antennas=[antenna(0), antenna(1)])
    link.rx(antennas=[antenna(0)])
    link.rx(antennas=[antenna(0), antenna(1)])
    assert ys(link, "rssi:0:1") == (-50, None, -50)


def test_remote_antennas_have_their_own_series(link: Link) -> None:
    link.connect()
    link.rx(antennas=[antenna(0x101, rssi=-40), antenna((7 << 32) | 0x101, rssi=-70)])
    assert ys(link, "rssi:1:1") == (-40,)
    assert ys(link, "rssi:1:1:7") == (-70,)
    assert ys(link, "snr:1:1:7") == (30,)


def test_timestamp_gap_and_disconnect_insert_a_gap(link: Link) -> None:
    link.connect()
    link.send(rx(timestamp=T0))
    link.send(rx(timestamp=T0 + 1.5))
    link.send(rx(timestamp=T0 + 3.1))
    assert ys(link, "loss_after") == (0.0, 0.0, None, 0.0)
    link.disconnect()
    link.connect()
    link.send(rx(timestamp=T0 + 3.2))
    assert ys(link, "loss_after") == (0.0, 0.0, None, 0.0, None, 0.0)


def test_plot_data_is_reused_until_its_input_changes(link: Link) -> None:
    link.connect()
    plots = link.monitor.tick().plots

    def changed() -> bool:
        nonlocal plots
        previous, plots = plots, link.monitor.tick().plots
        assert (plots is previous) == (plots.data_seq == previous.data_seq)
        assert plots.data_seq - previous.data_seq in (0, 1)
        return plots is not previous

    link.clock.advance(1.0)
    assert not changed()
    link.rx("tunnel rx")
    assert not changed()
    link.rx()
    assert changed()
    link.monitor.mark()
    assert changed()
    link.monitor.set_window(5)  # already selected
    link.monitor.set_window(7)  # not configured
    assert not changed()
    link.monitor.set_window(1)
    assert changed()
    assert plots.window_s == 60.0


def test_markers(link: Link) -> None:
    first = link.monitor.mark()
    link.clock.advance(10.0)
    link.monitor.mark()
    link.monitor.set_note(1, "flicker")
    link.monitor.set_note(99, "ignored")
    snapshot = link.monitor.tick()
    assert [(m.number, m.note) for m in snapshot.markers] == [(1, "flicker"), (2, None)]
    assert snapshot.markers[0].t_mono == first.t_mono
    assert snapshot.plots.markers == ((-10.0, 1), (0.0, 2))
    link.clock.advance(295.0)
    link.monitor.mark()
    assert [number for _, number in link.monitor.tick().plots.markers] == [2, 3]
    for _ in range(MAX_MARKERS):
        link.monitor.mark()
    markers = link.monitor.tick().markers
    assert len(markers) == MAX_MARKERS and markers[-1].number == MAX_MARKERS + 3


def test_settings_and_channel_mismatch(link: Link) -> None:
    link.connect()
    link.rx()
    assert not link.monitor.tick().channel_mismatch  # the settings channel is not known
    link.send(settings(version="26.11", wifi_channel=165, wifi_region="US"))
    snapshot = link.monitor.tick()
    assert (snapshot.wfb_version, snapshot.channel, snapshot.region) == ("26.11", 165, "US")
    assert (snapshot.freq_mhz, snapshot.bw_mhz, snapshot.mcs) == (5825, 20, 1)
    assert not snapshot.channel_mismatch
    link.rx(antennas=[antenna(freq=5180)])
    assert link.monitor.tick().channel_mismatch
    link.rx(antennas=[])
    snapshot = link.monitor.tick()
    assert snapshot.freq_mhz is None and not snapshot.channel_mismatch
    link.disconnect()
    link.connect()  # another service may answer now
    assert link.monitor.tick().wfb_version is None


def test_interval_is_flagged_while_assumed(link: Link) -> None:
    link.connect()
    link.rx()
    snapshot = link.monitor.tick()
    assert (snapshot.interval_s, snapshot.interval_assumed) == (1.0, True)
    link.send(settings(log_interval=500))
    link.rx()
    snapshot = link.monitor.tick()
    assert (snapshot.interval_s, snapshot.interval_assumed) == (0.5, False)
    assert snapshot.primary is not None and snapshot.primary.metrics is not None
    assert snapshot.primary.metrics.out_bitrate_bps == 16000.0


def test_history_grows_for_a_shorter_interval_and_keeps_samples(link: Link) -> None:
    link.monitor.set_window(15)
    link.connect()
    link.rx()
    link.clock.advance(0.1)
    link.send(settings(log_interval=100))
    for _ in range(2000):
        link.rx()
        link.clock.advance(0.1)
    xs, values = link.monitor.tick().plots.series["loss_after"]
    assert len(values) == 2001
    assert xs[0] == pytest.approx(-200.1)


def test_bad_lines_are_counted_and_do_not_stop_the_feed(link: Link) -> None:
    link.connect()
    link.send(b"not json")
    link.send(b'{"type":"rx"}')
    link.send(b"")
    link.send(b'{"type":"later"}')
    link.monitor.handle(Overflow(link.clock.monotonic(), link.clock.utc(), 5))
    link.rx()
    snapshot = link.monitor.tick()
    assert snapshot.parse_errors == 3
    assert snapshot.primary is not None and snapshot.primary.state == "OK"


def test_recording_fields_and_events(cfg: Config, fake_clock: FakeClock, tmp_path: Path) -> None:
    recorder = SessionRecorder(tmp_path, clock=fake_clock)
    link = Link(cfg, fake_clock, recorder)
    link.connect()
    link.send(b"not json")
    link.monitor.handle(Overflow(fake_clock.monotonic(), fake_clock.utc(), 5))
    link.disconnect()
    fake_clock.advance(4.0)
    snapshot = link.monitor.tick()
    assert (snapshot.recording, snapshot.rec_elapsed_s) == (True, 4.0)
    assert snapshot.rec_file == recorder.path.name
    link.monitor.close()
    link.monitor.close()
    snapshot = link.monitor.tick()
    assert (snapshot.recording, snapshot.rec_elapsed_s, snapshot.rec_file) == (False, None, None)
    events = [json.loads(line)["data"]["event"] for line in recorder.path.open()]
    assert events == [
        "session_start",
        "connected",
        "parse_error",
        "overflow",
        "disconnected",
        "session_end",
    ]


def test_a_failed_write_ends_the_recording_only(
    cfg: Config, fake_clock: FakeClock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = SessionRecorder(tmp_path, clock=fake_clock)
    link = Link(cfg, fake_clock, recorder)
    link.connect()

    def full(*args: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(recorder, "write_raw", full)
    link.rx()
    snapshot = link.monitor.tick()
    assert not snapshot.recording
    assert snapshot.primary is not None and snapshot.primary.state == "OK"


def test_primary_stream_comes_from_the_configuration(cfg: Config, fake_clock: FakeClock) -> None:
    link = Link(replace(cfg, wfb=replace(cfg.wfb, primary_stream="tunnel rx")), fake_clock)
    link.connect()
    link.rx(lost=5)
    assert primary(link).state == "UNKNOWN"
    link.rx("tunnel rx")
    assert primary(link).state == "OK"
    assert ys(link, "loss_after") == (0.0,)
