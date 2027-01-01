"""Time sources. Code that depends on time takes a `Clock` or a time value."""

from __future__ import annotations

import time
from typing import Protocol


class Clock(Protocol):
    def monotonic(self) -> float:
        """Seconds on a clock that never goes back. Used for ages."""
        ...

    def utc(self) -> float:
        """UTC epoch seconds. Used for stored timestamps."""
        ...


class SystemClock:
    def monotonic(self) -> float:
        return time.monotonic()

    def utc(self) -> float:
        return time.time()


class FakeClock:
    """A clock that moves only when told to, for tests."""

    def __init__(self, mono: float = 1000.0, utc: float = 1_800_000_000.0) -> None:
        self._mono = mono
        self._utc = utc

    def monotonic(self) -> float:
        return self._mono

    def utc(self) -> float:
        return self._utc

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("a clock cannot be advanced by a negative time")
        self._mono += seconds
        self._utc += seconds
