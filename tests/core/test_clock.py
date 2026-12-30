from __future__ import annotations

import time

import pytest

from gcspanel.clock import Clock, FakeClock, SystemClock


def test_fake_clock_moves_only_when_advanced() -> None:
    clock: Clock = FakeClock()
    assert (clock.monotonic(), clock.utc()) == (1000.0, 1_800_000_000.0)
    assert (clock.monotonic(), clock.utc()) == (1000.0, 1_800_000_000.0)


def test_fake_clock_advances_both_times() -> None:
    clock = FakeClock(mono=5.0, utc=100.0)
    clock.advance(2.5)
    assert (clock.monotonic(), clock.utc()) == (7.5, 102.5)


def test_fake_clock_refuses_to_go_back() -> None:
    with pytest.raises(ValueError):
        FakeClock().advance(-1.0)


def test_system_clock_reads_the_system() -> None:
    clock: Clock = SystemClock()
    before = (time.monotonic(), time.time())
    now = (clock.monotonic(), clock.utc())
    assert before[0] <= now[0] <= before[0] + 5
    assert abs(now[1] - before[1]) < 5
