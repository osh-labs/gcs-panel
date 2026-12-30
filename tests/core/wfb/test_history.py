from __future__ import annotations

import math

import pytest

from gcspanel.wfb.history import Series, StreamHistory, WindowStats, capacity_for, window_stats


def _series(*samples: tuple[float, float | None]) -> Series:
    series = Series(100)
    for t_mono, value in samples:
        series.append(t_mono, value)
    return series


def test_capacity_is_never_exceeded_and_the_newest_samples_stay() -> None:
    series = Series(10)
    for i in range(100):
        series.append(float(i), float(i))
        assert len(series) <= 10
    assert len(series) == 10
    assert series.window(99.0, 1000.0)[1] == tuple(float(i) for i in range(90, 100))


@pytest.mark.parametrize("capacity", [0, -1])
def test_capacity_must_be_positive(capacity: int) -> None:
    with pytest.raises(ValueError):
        Series(capacity)
    with pytest.raises(ValueError):
        StreamHistory(capacity)


def test_window_is_relative_to_now_and_oldest_first() -> None:
    series = _series((1.0, 10.0), (5.0, 50.0), (7.0, None), (10.0, 100.0), (11.0, 110.0))
    # Both edges are inside. The sample after `now` is not.
    assert series.window(10.0, 5.0) == ((-5.0, -3.0, 0.0), (50.0, None, 100.0))


def test_window_without_samples_is_empty() -> None:
    assert Series(5).window(10.0, 5.0) == ((), ())
    assert _series((1.0, 1.0)).window(100.0, 5.0) == ((), ())


def test_stats_exclude_gaps_and_samples_outside_the_window() -> None:
    series = _series((0.0, 999.0), (6.0, 2.0), (7.0, None), (8.0, 6.0), (9.0, 4.0))
    assert window_stats(series, 10.0, 5.0) == WindowStats(4.0, 2.0, 6.0, 4.0, 3)


def test_current_is_none_while_in_a_gap() -> None:
    series = _series((8.0, 6.0), (9.0, None))
    assert window_stats(series, 10.0, 5.0) == WindowStats(None, 6.0, 6.0, 6.0, 1)


def test_average_in_the_linear_domain() -> None:
    series = _series((1.0, -50.0), (2.0, None), (3.0, -60.0))
    # (1e-5 + 1e-6) / 2 = 5.5e-6, which is -52.596 dB.
    assert window_stats(series, 3.0, 5.0, linear_db=True).average == pytest.approx(
        -52.596, abs=1e-3
    )
    assert window_stats(series, 3.0, 5.0).average == pytest.approx(-55.0)


@pytest.mark.parametrize("linear_db", [False, True])
@pytest.mark.parametrize("series", [_series(), _series((1.0, None), (2.0, None))])
def test_stats_without_values(series: Series, linear_db: bool) -> None:
    stats = window_stats(series, 2.0, 5.0, linear_db=linear_db)
    assert stats == WindowStats(None, None, None, None, 0)


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_a_value_that_is_not_finite_is_a_gap(value: float) -> None:
    assert _series((1.0, value)).window(1.0, 1.0) == ((0.0,), (None,))


def test_new_names_are_refused_at_max_series() -> None:
    history = StreamHistory(10)
    names = tuple(f"s{i}" for i in range(StreamHistory.MAX_SERIES))
    assert all(history.add(name, 1.0, 1.0) for name in names)
    assert not history.add("extra", 2.0, 1.0)
    assert history.series("extra") is None
    assert history.names() == names
    assert history.add("s0", 2.0, 1.0)


def test_add_gap_reaches_every_series() -> None:
    history = StreamHistory(10)
    history.add("a", 1.0, 1.0)
    history.add("b", 1.0, 2.0)
    history.add_gap(2.0)
    for name, value in (("a", 1.0), ("b", 2.0)):
        series = history.series(name)
        assert series is not None
        assert series.window(2.0, 5.0) == ((-1.0, 0.0), (value, None))


@pytest.mark.parametrize(
    ("max_window_s", "interval_s", "expected"),
    [
        (300.0, 1.0, 301),
        (10.0, 1.0, 64),
        (1e6, 0.1, 20000),
        (1e308, 1e-10, 20000),
        (300.0, 0.0, 20000),
    ],
)
def test_capacity_for(max_window_s: float, interval_s: float, expected: int) -> None:
    assert capacity_for(max_window_s, interval_s) == expected
