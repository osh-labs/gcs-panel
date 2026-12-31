"""Link state from client events: streams, plot history, markers, and the session log."""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Literal

from gcspanel.clock import Clock
from gcspanel.config import Config
from gcspanel.recorder import SessionRecorder
from gcspanel.wfb.client import ClientEvent, Connected, Disconnected, Line, Overflow
from gcspanel.wfb.history import StreamHistory, WindowStats, capacity_for, window_stats
from gcspanel.wfb.model import (
    AntennaView,
    ParseError,
    RxMetrics,
    RxRecord,
    SettingsRecord,
    TxRecord,
    antenna_views,
    best_antenna,
    channel_to_freq_mhz,
    is_gap,
    parse_line,
    resolve_interval,
    rx_metrics,
    rx_state,
    tx_state,
)

# Present in every `PlotData`, empty until the primary stream has a record.
BASE_SERIES: tuple[str, ...] = (
    "loss_before",
    "loss_after",
    "fec_rec",
    "bitrate",
    "best_rssi",
    "best_snr",
)
MAX_MARKERS = 1000
MAX_STREAMS = 64  # a real service has fewer than ten; this bounds memory

type _Samples = tuple[tuple[float, ...], tuple[float | None, ...]]


@dataclass(frozen=True)
class Marker:
    number: int
    t_mono: float
    t_utc: float
    note: str | None


@dataclass(frozen=True)
class StreamView:
    """A stream and its latest record, which is kept while the stream is stale or disconnected.

    `age_s` counts from the last record, or from the connection if there is none yet.
    """

    stream_id: str
    kind: Literal["rx", "tx"]
    state: str
    age_s: float | None
    rx: RxRecord | None
    tx: TxRecord | None
    metrics: RxMetrics | None
    antennas: tuple[AntennaView, ...]
    best: AntennaView | None


@dataclass(frozen=True)
class PlotData:
    """Primary-stream series over the selected window, with x relative to the time it was built."""

    window_s: float
    data_seq: int
    series: Mapping[str, _Samples]
    stats: Mapping[str, WindowStats]
    markers: tuple[tuple[float, int], ...]  # (x, marker number)


@dataclass(frozen=True)
class LinkSnapshot:
    """`streams` holds only streams that have sent a record. `primary` is always built.

    `parse_errors` counts unreadable and overlong lines.
    """

    seq: int
    t_mono: float
    t_utc: float
    connected: bool
    primary_id: str
    primary: StreamView | None
    streams: tuple[StreamView, ...]
    wfb_version: str | None
    channel: int | None
    region: str | None
    freq_mhz: int | None
    bw_mhz: int | None
    mcs: int | None
    channel_mismatch: bool
    interval_s: float
    interval_assumed: bool
    last_record_age_s: float | None
    markers: tuple[Marker, ...]
    plots: PlotData
    recording: bool
    rec_elapsed_s: float | None
    rec_file: str | None  # file name only, no directory
    parse_errors: int


@dataclass
class _Stream:
    history: StreamHistory
    t_mono: float | None = None
    timestamp: float | None = None
    rx: RxRecord | None = None
    tx: TxRecord | None = None
    metrics: RxMetrics | None = None
    antennas: tuple[AntennaView, ...] = field(default=())
    best: AntennaView | None = None


def antenna_series(view: AntennaView) -> tuple[str, str]:
    """RSSI and SNR series names of an antenna, such as `rssi:0:1`.

    An antenna of a remote receiver node gets the node address as a third part.
    """
    key = f"{view.adapter_index}:{view.antenna_index}"
    if view.remote_addr:
        key = f"{key}:{view.remote_addr}"
    return f"rssi:{key}", f"snr:{key}"


class LinkMonitor:
    """Turns client events into snapshots. Use it from one thread."""

    def __init__(self, cfg: Config, *, clock: Clock, recorder: SessionRecorder | None) -> None:
        self._cfg = cfg
        self._clock = clock
        self._recorder = recorder
        self._rec_started = clock.monotonic()
        self._seq = 0
        self._connected = False
        self._connected_mono: float | None = None
        self._last_record_mono: float | None = None
        self._parse_errors = 0
        self._settings: SettingsRecord | None = None
        self._interval_s, self._interval_assumed = resolve_interval(
            None, cfg.wfb.default_log_interval_ms
        )
        self._capacity = self._needed_capacity()
        self._streams: dict[str, _Stream] = {}
        self._markers: deque[Marker] = deque(maxlen=MAX_MARKERS)
        self._marker_count = 0
        self._window_min = cfg.plots.default_window_min
        self._plots: PlotData | None = None  # None: must be rebuilt
        self._data_seq = 0
        self.record(lambda rec: rec.write_event(rec.started_utc, "session_start"))

    def handle(self, event: ClientEvent) -> None:
        match event:
            case Connected():
                self._connected = True
                self._connected_mono = event.t_mono
                # The service may have restarted with other settings. It sends them first.
                self._settings = None
                self._update_interval()
                self.record(lambda rec: rec.write_event(event.t_utc, "connected"))
            case Disconnected():
                self._connected = False
                for stream in self._streams.values():
                    stream.history.add_gap(event.t_mono)
                self.record(
                    lambda rec: rec.write_event(event.t_utc, "disconnected", reason=event.reason)
                )
            case Overflow():
                self._parse_errors += 1
                self.record(
                    lambda rec: rec.write_event(event.t_utc, "overflow", discarded=event.discarded)
                )
            case Line():
                self._handle_line(event)

    def tick(self) -> LinkSnapshot:
        """The state now. Ages and states change with time even when no event arrives."""
        now = self._clock.monotonic()
        self._seq += 1
        primary_id = self._cfg.wfb.primary_stream
        # Before its first record, the primary stream is shown as an empty receive stream.
        stream = self._streams.get(primary_id) or _Stream(StreamHistory(1))
        primary = self._view(primary_id, stream, now)
        entry = None if primary.best is None else primary.best.entry
        freq = None if entry is None else entry.freq
        settings = self._settings
        channel = None if settings is None else settings.channel
        if self._plots is None:
            self._plots = self._build_plots(now)
        recorder = self._recorder
        return LinkSnapshot(
            seq=self._seq,
            t_mono=now,
            t_utc=self._clock.utc(),
            connected=self._connected,
            primary_id=primary_id,
            primary=primary,
            streams=tuple(self._view(name, item, now) for name, item in self._streams.items()),
            wfb_version=None if settings is None else settings.version,
            channel=channel,
            region=None if settings is None else settings.region,
            freq_mhz=freq,
            bw_mhz=None if entry is None else entry.bw,
            mcs=None if entry is None else entry.mcs,
            channel_mismatch=(
                channel is not None and freq is not None and channel_to_freq_mhz(channel) != freq
            ),
            interval_s=self._interval_s,
            interval_assumed=self._interval_assumed,
            last_record_age_s=_age(now, self._last_record_mono),
            markers=tuple(self._markers),
            plots=self._plots,
            recording=recorder is not None,
            rec_elapsed_s=None if recorder is None else _age(now, self._rec_started),
            rec_file=None if recorder is None else recorder.path.name,
            parse_errors=self._parse_errors,
        )

    def mark(self) -> Marker:
        self._marker_count += 1
        marker = Marker(self._marker_count, self._clock.monotonic(), self._clock.utc(), None)
        self._markers.append(marker)
        self._plots = None
        self.record(lambda rec: rec.write_marker(marker.t_utc, marker.number, None))
        return marker

    def set_note(self, number: int, note: str) -> None:
        """Set the note of a marker. An unknown number is ignored."""
        for index, marker in enumerate(self._markers):
            if marker.number == number:
                self._markers[index] = replace(marker, note=note)
                self.record(lambda rec: rec.write_marker(self._clock.utc(), number, note))
                return

    def set_window(self, minutes: int) -> None:
        """Select a plot window. A length that is not in the configuration is ignored."""
        if minutes != self._window_min and minutes in self._cfg.plots.windows_min:
            self._window_min = minutes
            self._plots = None

    def record(self, write: Callable[[SessionRecorder], None]) -> None:
        """Write to the session log, if there is one.

        A failed write, such as on a full disk, ends the recording and not the monitoring. The
        snapshot then shows `recording` as false.
        """
        if self._recorder is None:
            return
        try:
            write(self._recorder)
        except OSError:
            self._stop_recording()

    def close(self) -> None:
        """End the session log. Monitoring can go on without it."""
        self.record(lambda rec: rec.write_event(self._clock.utc(), "session_end"))
        self._stop_recording()

    def _stop_recording(self) -> None:
        recorder, self._recorder = self._recorder, None
        if recorder is not None:
            try:
                recorder.close()
            except OSError:  # the unwritten rest is flushed again on close
                pass

    def _handle_line(self, line: Line) -> None:
        if not line.data.strip():
            return
        parsed = parse_line(line.data)
        match parsed:
            case SettingsRecord():
                self._settings = parsed
                self._update_interval()
                self._resize_histories(line.t_mono)
                self.record(lambda rec: rec.write_settings(line.t_utc, parsed.raw))
            case RxRecord():
                self.record(lambda rec: rec.write_raw(line.t_utc, "rx", line.data))
                self._last_record_mono = line.t_mono
                self._handle_rx(parsed, line.t_mono)
            case TxRecord():
                self.record(lambda rec: rec.write_raw(line.t_utc, "tx", line.data))
                self._last_record_mono = line.t_mono
                self._handle_tx(parsed, line.t_mono)
            case ParseError():
                self._parse_errors += 1
                self.record(
                    lambda rec: rec.write_event(line.t_utc, "parse_error", reason=parsed.reason)
                )

    def _handle_rx(self, record: RxRecord, t_mono: float) -> None:
        stream = self._stream(record.stream_id)
        if stream is None:
            return
        if is_gap(stream.timestamp, record.timestamp, self._interval_s):
            stream.history.add_gap(t_mono)
        metrics = rx_metrics(
            record, interval_s=self._interval_s, interval_assumed=self._interval_assumed
        )
        stream.t_mono, stream.timestamp = t_mono, record.timestamp
        stream.rx, stream.tx, stream.metrics = record, None, metrics
        stream.antennas = antenna_views(record)
        stream.best = best_antenna(stream.antennas)

        if record.stream_id != self._cfg.wfb.primary_stream:
            return  # only the primary stream is plotted, so only it needs a history
        best = None if stream.best is None else stream.best.entry
        values: dict[str, float | None] = {
            "loss_before": _percent(metrics.loss_before_fec),
            "loss_after": _percent(metrics.loss_after_fec),
            "fec_rec": metrics.fec_recovered,
            "bitrate": metrics.out_bitrate_bps,
            "best_rssi": None if best is None else best.rssi_avg,
            "best_snr": None if best is None else best.snr_avg,
        }
        for view in stream.antennas:
            rssi, snr = antenna_series(view)
            values[rssi] = view.entry.rssi_avg
            values[snr] = view.entry.snr_avg
        # An antenna that is missing from this record gets a gap, not a line across.
        for name in stream.history.names():
            values.setdefault(name, None)
        for name, value in values.items():
            stream.history.add(name, t_mono, value)
        self._plots = None

    def _handle_tx(self, record: TxRecord, t_mono: float) -> None:
        stream = self._stream(record.stream_id)
        if stream is None:
            return
        stream.t_mono, stream.timestamp = t_mono, record.timestamp
        stream.rx, stream.tx, stream.metrics = None, record, None
        stream.antennas, stream.best = (), None
        if record.stream_id == self._cfg.wfb.primary_stream:
            self._plots = None

    def _stream(self, stream_id: str) -> _Stream | None:
        stream = self._streams.get(stream_id)
        if stream is None:
            # A place stays free for the primary stream, however many others come first.
            others = len(self._streams.keys() - {self._cfg.wfb.primary_stream})
            if stream_id != self._cfg.wfb.primary_stream and others >= MAX_STREAMS - 1:
                return None
            stream = self._streams[stream_id] = _Stream(StreamHistory(self._capacity))
        return stream

    def _update_interval(self) -> None:
        self._interval_s, self._interval_assumed = resolve_interval(
            self._settings, self._cfg.wfb.default_log_interval_ms
        )

    def _needed_capacity(self) -> int:
        return capacity_for(max(self._cfg.plots.windows_min) * 60, self._interval_s)

    def _resize_histories(self, now: float) -> None:
        """Rebuild the histories, samples included, when the interval needs another capacity."""
        capacity = self._needed_capacity()
        if capacity == self._capacity:
            return
        self._capacity = capacity
        for stream in self._streams.values():
            old, stream.history = stream.history, StreamHistory(capacity)
            for name in old.names():
                series = old.series(name)
                if series is not None:
                    for x, value in zip(*series.window(now, math.inf), strict=True):
                        stream.history.add(name, now + x, value)

    def _view(self, stream_id: str, stream: _Stream, now: float) -> StreamView:
        since = self._connected_mono if stream.t_mono is None else stream.t_mono
        age = _age(now, since)
        stale_after = self._cfg.wfb.stale_after_s
        kind: Literal["rx", "tx"] = "rx" if stream.tx is None else "tx"
        if kind == "rx":
            state = rx_state(
                connected=self._connected,
                record=stream.rx,
                age_s=age,
                stale_after_s=stale_after,
                metrics=stream.metrics,
            ).value
        else:
            state = tx_state(
                connected=self._connected, record=stream.tx, age_s=age, stale_after_s=stale_after
            ).value
        return StreamView(
            stream_id=stream_id,
            kind=kind,
            state=state,
            age_s=age,
            rx=stream.rx,
            tx=stream.tx,
            metrics=stream.metrics,
            antennas=stream.antennas,
            best=stream.best,
        )

    def _build_plots(self, now: float) -> PlotData:
        self._data_seq += 1
        window_s = self._window_min * 60.0
        series: dict[str, _Samples] = {name: ((), ()) for name in BASE_SERIES}
        stats = {name: WindowStats(None, None, None, None, 0) for name in BASE_SERIES}
        stream = self._streams.get(self._cfg.wfb.primary_stream)
        if stream is not None:
            for name in stream.history.names():
                item = stream.history.series(name)
                if item is not None:
                    decibels = name.startswith(("best_", "rssi:", "snr:"))
                    series[name] = item.window(now, window_s)
                    stats[name] = window_stats(item, now, window_s, linear_db=decibels)
        return PlotData(
            window_s=window_s,
            data_seq=self._data_seq,
            series=MappingProxyType(series),
            stats=MappingProxyType(stats),
            markers=tuple(
                (marker.t_mono - now, marker.number)
                for marker in self._markers
                if marker.t_mono - now >= -window_s
            ),
        )


def _age(now: float, since: float | None) -> float | None:
    return None if since is None else max(0.0, now - since)


def _percent(fraction: float | None) -> float | None:
    return None if fraction is None else fraction * 100
