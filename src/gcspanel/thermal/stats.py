"""Per-run numbers: peak temperature, dropouts, lowest 5 V, and restarts.

x is `since_up_s`, or seconds since the first sample when no sample has `since_up_s`.
Dropout lengths use `t_utc`, so they do not depend on the power-on reference.
"""

from __future__ import annotations

from collections.abc import Sequence

from gcspanel.config import ThermalConfig
from gcspanel.thermal.types import RunStats, ThermalSample


def _x_values(samples: Sequence[ThermalSample]) -> list[float | None]:
    if any(s.since_up_s is not None for s in samples):
        return [s.since_up_s for s in samples]
    first = samples[0].t_utc
    return [s.t_utc - first for s in samples]


def _dropouts(samples: Sequence[ThermalSample]) -> list[tuple[int, int | None]]:
    """(first index, index of the first sample after it, or None if it never ends)."""
    spans: list[tuple[int, int | None]] = []
    start: int | None = None
    for index, sample in enumerate(samples):
        if sample.dropout is True:
            if start is None:
                start = index
        elif start is not None:
            spans.append((start, index))
            start = None
    if start is not None:
        spans.append((start, None))
    return spans


def _temp_before(samples: Sequence[ThermalSample], index: int, max_age_s: float) -> float | None:
    limit = samples[index].t_utc - max_age_s
    for sample in reversed(samples[: index + 1]):
        if sample.t_utc < limit:
            return None
        if sample.air_temp_c is not None:
            return sample.air_temp_c
    return None


def run_stats(samples: Sequence[ThermalSample], thermal: ThermalConfig) -> RunStats:
    if not samples:
        return RunStats(
            samples=0,
            duration_s=None,
            peak_temp_c=None,
            peak_at_s=None,
            first_dropout_at_s=None,
            temp_at_first_dropout_c=None,
            dropout_count=0,
            dropout_total_s=0.0,
            min_vcc_v=None,
            fc_reboots=0,
        )
    xs = _x_values(samples)

    peak_temp: float | None = None
    peak_at: float | None = None
    for sample, x in zip(samples, xs, strict=True):
        if sample.air_temp_c is not None and (peak_temp is None or sample.air_temp_c > peak_temp):
            peak_temp = sample.air_temp_c
            peak_at = x

    spans = _dropouts(samples)
    first_at: float | None = None
    temp_at_first: float | None = None
    if spans:
        first_index = spans[0][0]
        first_at = xs[first_index]
        temp_at_first = _temp_before(samples, first_index, 2 * thermal.value_max_age_s)
    total = 0.0
    for start, after in spans:
        end = samples[-1] if after is None else samples[after]
        total += end.t_utc - samples[start].t_utc

    vccs = [s.fc_vcc_v for s in samples if s.fc_vcc_v is not None]
    reboots = sum(s.events.count("fc_reboot") for s in samples)
    return RunStats(
        samples=len(samples),
        duration_s=samples[-1].t_utc - samples[0].t_utc,
        peak_temp_c=peak_temp,
        peak_at_s=peak_at,
        first_dropout_at_s=first_at,
        temp_at_first_dropout_c=temp_at_first,
        dropout_count=len(spans),
        dropout_total_s=total,
        min_vcc_v=min(vccs) if vccs else None,
        fc_reboots=reboots,
    )
