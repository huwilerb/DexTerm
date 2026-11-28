import datetime

import pytest

from dexterm.core.history import StoredReading
from dexterm.core.stats import compute_stats

T0 = datetime.datetime(2026, 1, 1, 0, 0, tzinfo=datetime.timezone.utc)


def series(values, start=T0):
    return [
        StoredReading(start + datetime.timedelta(minutes=5 * i), mg_dl=value, trend=4)
        for i, value in enumerate(values)
    ]


def test_no_readings():
    assert compute_stats([], T0, T0 + datetime.timedelta(hours=1)) is None


def test_basic_statistics_and_time_in_range():
    # 65 is below, 70 and 180 are in range (bounds inclusive), 181 and 250 above
    values = [65, 70, 120, 180, 181, 250]
    end = T0 + datetime.timedelta(minutes=25)
    result = compute_stats(series(values), T0, end, now=end)

    assert result.count == 6
    assert result.expected_count == 6
    assert result.coverage == 1.0
    assert result.mean_mg_dl == pytest.approx(144.333, abs=0.01)
    assert result.min_mg_dl == 65
    assert result.max_mg_dl == 250
    assert result.below_range == pytest.approx(1 / 6)
    assert result.in_range == pytest.approx(3 / 6)
    assert result.above_range == pytest.approx(2 / 6)
    assert result.cv == pytest.approx(result.sd_mg_dl / result.mean_mg_dl)


def test_coverage_counts_gaps():
    # One day expected (288 readings), only the first 12 hours recorded
    end = T0 + datetime.timedelta(days=1) - datetime.timedelta(minutes=5)
    result = compute_stats(series([100] * 144), T0, end, now=end)

    assert result.expected_count == 288
    assert result.coverage == pytest.approx(0.5)


def test_coverage_ignores_time_before_the_history_and_in_the_future():
    history_start = T0 + datetime.timedelta(days=13)
    now = history_start + datetime.timedelta(minutes=55)
    result = compute_stats(
        series([100] * 12, start=history_start),
        T0,
        now + datetime.timedelta(days=1),
        history_start=history_start,
        now=now,
    )

    assert result.expected_count == 12
    assert result.coverage == 1.0
