"""Bounded ring buffers of samples over monotonic time, and statistics over a recent window."""

from __future__ import annotations

import math
from array import array
from dataclasses import dataclass

from gcspanel.wfb.model import linear_mean_db

_MIN_CAPACITY = 64
_MAX_CAPACITY = 20000


class Series:
    """The newest `capacity` samples of one value. Times must not decrease between appends.

    All memory is taken at the start, so that memory use does not grow while the window fills.
    """

    def __init__(self, capacity: int) -> None:
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        self._capacity = capacity
        self._times = array("d", bytes(8 * capacity))
        self._values = array("d", bytes(8 * capacity))  # NaN is a gap
        self._next = 0  # where the next sample goes; the oldest sample once the ring is full
        self._count = 0

    def append(self, t_mono: float, value: float | None) -> None:
        """Add a sample. `None` draws a gap, and so does a value that is not finite."""
        if value is None or not math.isfinite(value):
            value = math.nan
        self._times[self._next] = t_mono
        self._values[self._next] = value
        self._next = (self._next + 1) % self._capacity
        self._count = min(self._count + 1, self._capacity)

    def window(
        self, now: float, window_s: float
    ) -> tuple[tuple[float, ...], tuple[float | None, ...]]:
        """Samples from `now - window_s` to `now`, oldest first, with x in seconds from `now`."""
        xs: list[float] = []
        ys: list[float | None] = []
        # From the newest end, so the cost follows the window and not the capacity.
        for back in range(1, self._count + 1):
            index = (self._next - back) % self._capacity
            x = self._times[index] - now
            if x > 0:
                continue
            if x < -window_s:
                break
            value = self._values[index]
            xs.append(x)
            ys.append(None if math.isnan(value) else value)
        return tuple(reversed(xs)), tuple(reversed(ys))

    def __len__(self) -> int:
        return self._count


@dataclass(frozen=True)
class WindowStats:
    """Statistics of one window. Gaps are not counted.

    `current` is the newest sample, so it is `None` while the series is in a gap.
    """

    current: float | None
    minimum: float | None
    maximum: float | None
    average: float | None
    count: int


def window_stats(
    series: Series, now: float, window_s: float, *, linear_db: bool = False
) -> WindowStats:
    """Statistics over the window. `linear_db` averages decibel values in the linear domain."""
    _, ys = series.window(now, window_s)
    values = [y for y in ys if y is not None]
    if not values:
        return WindowStats(None, None, None, None, 0)
    average = linear_mean_db(values) if linear_db else math.fsum(values) / len(values)
    return WindowStats(ys[-1], min(values), max(values), average, len(values))


class StreamHistory:
    """Named series of equal capacity. The number of names is bounded."""

    MAX_SERIES = 64

    def __init__(self, capacity: int) -> None:
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        self._capacity = capacity
        self._series: dict[str, Series] = {}

    def add(self, name: str, t_mono: float, value: float | None) -> bool:
        """Add a sample. `False` when `name` is new and `MAX_SERIES` is reached."""
        series = self._series.get(name)
        if series is None:
            if len(self._series) >= self.MAX_SERIES:
                return False
            series = self._series[name] = Series(self._capacity)
        series.append(t_mono, value)
        return True

    def add_gap(self, t_mono: float) -> None:
        """Add a gap to every series."""
        for series in self._series.values():
            series.append(t_mono, None)

    def names(self) -> tuple[str, ...]:
        """Series names in the order they were first added."""
        return tuple(self._series)

    def series(self, name: str) -> Series | None:
        return self._series.get(name)


def capacity_for(max_window_s: float, interval_s: float) -> int:
    """Samples needed to fill `max_window_s` at one per `interval_s`, clamped to 64..20000."""
    if interval_s <= 0:
        return _MAX_CAPACITY
    # Clamped before the conversion, because an infinite ratio has no integer value.
    needed = math.ceil(min(max_window_s / interval_s, _MAX_CAPACITY)) + 1
    return max(_MIN_CAPACITY, min(needed, _MAX_CAPACITY))
