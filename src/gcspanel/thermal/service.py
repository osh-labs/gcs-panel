"""Run the thermal sampler on a schedule, keep the live history, and own the run file.

The service takes one sample per `sample_interval_s`. Due times follow a fixed grid from the first
sample, so the step time of the engine does not add up; a missed time is skipped, not made up.
The plot and the run statistics are rebuilt only when a sample is taken.
"""

from __future__ import annotations

import dataclasses
import math
from collections import deque
from collections.abc import Callable
from pathlib import Path

from gcspanel import __version__
from gcspanel.config import Config
from gcspanel.mavlink.types import ArmedView, MavMessage
from gcspanel.monitor import LinkSnapshot
from gcspanel.recorder import SessionRecorder
from gcspanel.thermal.page import TemperaturePage
from gcspanel.thermal.runlog import RunWriter, clean_label
from gcspanel.thermal.sampler import ThermalSampler
from gcspanel.thermal.stats import run_stats
from gcspanel.thermal.types import (
    SERIES,
    LinkInput,
    RunStats,
    RunView,
    ThermalPlot,
    ThermalSample,
    ThermalSnapshot,
)
from gcspanel.wfb.history import StreamHistory, capacity_for

Record = Callable[[Callable[[SessionRecorder], None]], None]

PAGE_NOT_CONFIGURED = "not configured"
ERROR_NO_DIR = "no run directory"
ERROR_OPEN = "run file could not be created"
ERROR_WRITE = "run file write failed; run stopped"

# The sample field behind each plot series.
_SERIES_FIELDS: dict[str, str] = {
    "air_temp": "air_temp_c",
    "radio_temp": "radio_temp_c",
    "fc_imu_temp": "fc_imu_temp_c",
    "fc_mcu_temp": "fc_mcu_temp_c",
    "fc_hb_age": "fc_hb_age_s",
    "air_msg_age": "air_msg_age_s",
    "loss_after": "loss_after_pct",
    "fc_vcc": "fc_vcc_v",
}
assert tuple(_SERIES_FIELDS) == SERIES


def link_input(link: LinkSnapshot) -> LinkInput | None:
    """The primary stream as the sampler needs it, or `None` when there is no primary view."""
    view = link.primary
    if view is None:
        return None
    rx_packets = None if view.rx is None else view.rx.interval.get("all")
    metrics = view.metrics
    entry = None if view.best is None else view.best.entry
    return LinkInput(
        state=view.state,
        age_s=view.age_s,
        rx_packets=rx_packets,
        loss_before_pct=_pct(None if metrics is None else metrics.loss_before_fec),
        loss_after_pct=_pct(None if metrics is None else metrics.loss_after_fec),
        fec_rec=None if metrics is None else metrics.fec_recovered,
        rssi_dbm=_float(None if entry is None else entry.rssi_avg),
        snr_db=_float(None if entry is None else entry.snr_avg),
    )


def _pct(fraction: float | None) -> float | None:
    return None if fraction is None else fraction * 100.0


def _float(value: int | None) -> float | None:
    return None if value is None else float(value)


def _armed_text(armed: ArmedView | None) -> str:
    return "" if armed is None else str(armed.state.value)


class ThermalService:
    """Samples, history, and the run file of the thermal page. Never raises out of `step`."""

    def __init__(
        self,
        cfg: Config,
        *,
        run_dir: Path | None,
        page: TemperaturePage | None,
        record: Record | None = None,
    ) -> None:
        self._thermal = cfg.thermal
        self._sampler = ThermalSampler(cfg.thermal, cfg.mavlink)
        self._run_dir = run_dir
        self._page = page
        self._record = record
        self._interval = cfg.thermal.sample_interval_s
        self._window_s = float(cfg.thermal.window_min * 60)
        self._max_run_s = float(cfg.thermal.max_run_minutes * 60)
        self._capacity = capacity_for(self._window_s, self._interval)
        self._history = StreamHistory(self._capacity)
        self._dropouts: deque[tuple[float, bool]] = deque(maxlen=self._capacity)
        self._due: float | None = None
        self._data_seq = 0
        self._plot = self._build_plot(None)
        self._sample: ThermalSample | None = None
        self._sample_mono: float | None = None
        # The newest inputs of `step`, used by `stop_run` and `close`.
        self._last_mono: float | None = None
        self._last_utc: float | None = None
        self._last_link: LinkInput | None = None
        self._last_armed = ""
        # Run state.
        self._writer: RunWriter | None = None
        self._label = ""
        self._file: str | None = None
        self._started_utc: float | None = None
        self._ended_utc: float | None = None
        self._run_samples: list[ThermalSample] = []
        self._stats: RunStats | None = None
        self._pending: list[str] = []
        self._stop_after: tuple[str, ...] | None = None
        self._error = ""

    # ----- inputs -----

    def on_message(self, msg: MavMessage) -> None:
        self._sampler.on_message(msg)

    def start_run(self, label: str, now_mono: float, now_utc: float, link: LinkSnapshot) -> None:
        if self._writer is not None:
            return
        self._label = clean_label(label)
        self._file = None
        self._started_utc = None
        self._ended_utc = None
        self._run_samples = []
        self._stats = None
        self._pending = []
        self._stop_after = None
        self._error = ""
        if self._run_dir is None:
            self._error = ERROR_NO_DIR
            return
        link_in = link_input(link)
        self._remember(now_mono, now_utc, link_in, self._last_armed)
        self._sampler.begin_run(now_mono, link_in)
        try:
            writer = RunWriter(self._run_dir, self._label, started_utc=now_utc, meta=self._meta())
        except (OSError, ValueError):
            self._error = ERROR_OPEN
            return
        self._writer = writer
        self._file = writer.name
        self._started_utc = now_utc
        self._pending = ["run_start"]
        self._due = now_mono
        self._log("thermal_run_start", now_utc)

    def stop_run(self, now_utc: float) -> None:
        """Write one last row with `run_stop` and close the file."""
        if self._writer is None:
            return
        last_mono = self._last_mono if self._last_mono is not None else 0.0
        last_utc = self._last_utc if self._last_utc is not None else now_utc
        elapsed = max(0.0, now_utc - last_utc)
        link = self._aged_link(self._last_link, elapsed)
        sample = self._take(last_mono + elapsed, now_utc, link, self._last_armed)
        self._write_row(sample, now_utc, stop_events=("run_stop",))

    def close(self) -> None:
        """Stop an active run and close the page."""
        if self._writer is not None:
            now_utc = self._last_utc if self._last_utc is not None else 0.0
            self.stop_run(now_utc)
        if self._page is not None:
            self._page.close()

    # ----- the cycle -----

    def step(
        self, now_mono: float, now_utc: float, link: LinkSnapshot, armed: ArmedView | None
    ) -> ThermalSnapshot:
        if self._page is not None:
            for reading in self._page.poll():
                self._sampler.on_page(reading)
        link_in = link_input(link)
        armed_text = _armed_text(armed)
        self._remember(now_mono, now_utc, link_in, armed_text)
        if (
            self._writer is not None
            and self._started_utc is not None
            and now_utc - self._started_utc >= self._max_run_s
        ):
            self._stop_after = ("run_max_length", "run_stop")
            self._due = now_mono
        if self._due is None or now_mono >= self._due:
            self._advance_due(now_mono)
            sample = self._take(now_mono, now_utc, link_in, armed_text)
            if self._writer is not None:
                stop = self._stop_after
                self._stop_after = None
                sample = self._write_row(sample, now_utc, stop_events=stop)
            self._add_to_history(now_mono, sample)
        return ThermalSnapshot(
            sample=self._sample,
            sample_age_s=None if self._sample_mono is None else now_mono - self._sample_mono,
            plot=self._plot,
            run=self._run_view(now_utc),
            page_ok=False if self._page is None else self._page.ok,
            page_detail=PAGE_NOT_CONFIGURED if self._page is None else self._page.detail,
        )

    # ----- helpers -----

    def _remember(
        self, now_mono: float, now_utc: float, link_in: LinkInput | None, armed: str
    ) -> None:
        self._last_mono = now_mono
        self._last_utc = now_utc
        self._last_link = link_in
        self._last_armed = armed

    def _aged_link(self, link: LinkInput | None, elapsed: float) -> LinkInput | None:
        """The last link input as seen `elapsed` seconds later: older, and stale past the limit."""
        if link is None or elapsed <= 0.0:
            return link
        age = None if link.age_s is None else link.age_s + elapsed
        state = link.state
        if (age if age is not None else elapsed) > self._thermal.value_max_age_s:
            state = "STALE"  # the sampler then reports no link values
        return dataclasses.replace(link, state=state, age_s=age)

    def _advance_due(self, now_mono: float) -> None:
        if self._due is None:
            self._due = now_mono + self._interval
            return
        due = self._due + self._interval
        if due <= now_mono:  # missed times are skipped, not made up
            due += self._interval * (math.floor((now_mono - due) / self._interval) + 1)
        self._due = due

    def _take(
        self, now_mono: float, now_utc: float, link_in: LinkInput | None, armed: str
    ) -> ThermalSample:
        run_started = self._started_utc if self._writer is not None else None
        return self._sampler.sample(
            now_mono=now_mono,
            now_utc=now_utc,
            link=link_in,
            armed=armed,
            run_started_utc=run_started,
        )

    def _write_row(
        self, sample: ThermalSample, now_utc: float, *, stop_events: tuple[str, ...] | None
    ) -> ThermalSample:
        """Write a row of the active run; stop the run after it when `stop_events` is set."""
        writer = self._writer
        assert writer is not None
        extra = tuple(self._pending) + (stop_events or ())
        self._pending = []
        if extra:
            sample = dataclasses.replace(sample, events=extra + sample.events)
        try:
            writer.write(sample)
        except OSError:
            self._error = ERROR_WRITE
            self._end_run(now_utc)
            return sample
        self._run_samples.append(sample)
        self._stats = run_stats(self._run_samples, self._thermal)
        if stop_events is not None:
            self._end_run(now_utc)
        return sample

    def _end_run(self, now_utc: float) -> None:
        writer = self._writer
        self._writer = None
        self._ended_utc = now_utc
        self._stop_after = None
        if writer is not None:
            try:
                writer.close()
            except OSError:
                if not self._error:
                    self._error = ERROR_WRITE
        self._stats = run_stats(self._run_samples, self._thermal)
        self._log("thermal_run_stop", now_utc)

    def _add_to_history(self, now_mono: float, sample: ThermalSample) -> None:
        for name, field in _SERIES_FIELDS.items():
            value = getattr(sample, field)
            self._history.add(name, now_mono, None if value is None else float(value))
        self._dropouts.append((now_mono, sample.dropout is True))
        self._sample = sample
        self._sample_mono = now_mono
        self._data_seq += 1
        self._plot = self._build_plot(now_mono)

    def _build_plot(self, now_mono: float | None) -> ThermalPlot:
        series: dict[str, tuple[tuple[float, ...], tuple[float | None, ...]]] = {}
        for name in SERIES:
            found = None if now_mono is None else self._history.series(name)
            series[name] = (
                ((), ())
                if found is None or now_mono is None
                else (found.window(now_mono, self._window_s))
            )
        spans: list[tuple[float, float]] = []
        if now_mono is not None:
            start: float | None = None
            for t_mono, dropout in self._dropouts:
                x = t_mono - now_mono
                if x < -self._window_s:
                    continue
                if dropout and start is None:
                    start = x
                elif not dropout and start is not None:
                    spans.append((start, x))
                    start = None
            if start is not None:
                spans.append((start, 0.0))
        return ThermalPlot(
            window_s=self._window_s,
            data_seq=self._data_seq,
            series=series,
            dropouts=tuple(spans),
        )

    def _run_view(self, now_utc: float) -> RunView:
        active = self._writer is not None
        elapsed: float | None = None
        if self._started_utc is not None:
            end = now_utc if active or self._ended_utc is None else self._ended_utc
            elapsed = max(0.0, end - self._started_utc)
        return RunView(
            active=active,
            label=self._label,
            file=self._file,
            elapsed_s=elapsed,
            rows=len(self._run_samples),
            stats=self._stats,
            error=self._error,
        )

    def _meta(self) -> dict[str, str]:
        t = self._thermal
        return {
            "sample_interval_s": str(t.sample_interval_s),
            "dropout_after_s": str(t.dropout_after_s),
            "value_max_age_s": str(t.value_max_age_s),
            "air_source": f"{t.air_sysid}/{t.air_compid}",
            "panel_version": __version__,
        }

    def _log(self, event: str, now_utc: float) -> None:
        if self._record is None:
            return
        label, file = self._label, self._file or ""

        def write(recorder: SessionRecorder) -> None:
            recorder.write_event(now_utc, event, label=label, file=file)

        try:
            self._record(write)
        except OSError:
            pass
