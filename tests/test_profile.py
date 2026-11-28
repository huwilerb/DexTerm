import datetime
from zoneinfo import ZoneInfo

import pytest

from dexterm.core.history import StoredReading
from dexterm.core.profile import (
    MIN_VALUES_PER_BIN,
    compute_profile,
    days_with_data,
    percentile,
)

UTC = datetime.timezone.utc
PLUS_2 = datetime.timezone(datetime.timedelta(hours=2))


def at(day, hour, minute, mg_dl, tz=UTC):
    when = datetime.datetime(2026, 1, day, hour, minute, tzinfo=tz)
    return StoredReading(when, mg_dl=mg_dl, trend=4)


@pytest.mark.parametrize(
    "p, expected", [(0, 1), (5, 1.2), (25, 2), (50, 3), (75, 4), (95, 4.8), (100, 5)]
)
def test_percentile_interpolates_like_numpy(p, expected):
    assert percentile([1, 2, 3, 4, 5], p) == pytest.approx(expected)


def test_percentile_needs_values():
    with pytest.raises(ValueError):
        percentile([], 50)


def test_bins_group_days_by_local_time_of_day():
    # Same 10:20 local time on 5 days, in UTC+2
    readings = [at(day, 10, 20, 100 + day, tz=PLUS_2) for day in range(1, 6)]

    bins = compute_profile(readings, bin_minutes=15, smooth=False, tz=PLUS_2)

    assert len(bins) == 96
    target = bins[10 * 4 + 1]  # 10:15-10:30
    assert target.label == "10:15"
    assert target.count == 5
    assert target.percentiles[50] == 103
    assert sum(item.count for item in bins) == 5


def test_bins_with_few_values_have_no_percentiles_but_ranges():
    readings = [at(day, 3, 0, 60) for day in range(1, MIN_VALUES_PER_BIN)]
    item = compute_profile(readings, bin_minutes=60, smooth=False, tz=UTC)[3]

    assert item.count == MIN_VALUES_PER_BIN - 1
    assert not item.has_data
    assert item.below_range == 1.0


def test_time_in_range_per_bin():
    values = [50, 100, 120, 150, 200, 250]
    readings = [at(day, 8, 0, value) for day, value in enumerate(values, start=1)]
    item = compute_profile(readings, bin_minutes=60, smooth=False, tz=UTC)[8]

    assert item.below_range == pytest.approx(1 / 6)
    assert item.in_range == pytest.approx(3 / 6)
    assert item.above_range == pytest.approx(2 / 6)


def test_smoothing_uses_neighbours_across_midnight():
    readings = []
    for day in range(1, 6):
        readings += [at(day, 23, 0, 200), at(day, 0, 0, 100), at(day, 1, 0, 100)]

    raw = compute_profile(readings, bin_minutes=60, smooth=False, tz=UTC)
    smoothed = compute_profile(readings, bin_minutes=60, smooth=True, tz=UTC)

    assert raw[0].percentiles[50] == 100
    # midnight: (2 * 100 + 200 [23:00] + 100 [01:00]) / 4
    assert smoothed[0].percentiles[50] == pytest.approx(125)
    # 02:00 has no data: not invented by smoothing
    assert not smoothed[2].has_data
    # percentiles stay ordered
    for item in smoothed:
        if item.has_data:
            values = [item.percentiles[p] for p in (5, 25, 50, 75, 95)]
            assert values == sorted(values)


def test_bin_size_must_divide_the_day():
    with pytest.raises(ValueError):
        compute_profile([], bin_minutes=7)


def test_daylight_saving_change_uses_wall_clock_time():
    zurich = ZoneInfo("Europe/Zurich")
    # 2026-03-29: clocks jump from 02:00 to 03:00
    before = datetime.datetime(2026, 3, 29, 0, 55, tzinfo=UTC)  # 01:55 local
    after = datetime.datetime(2026, 3, 29, 1, 5, tzinfo=UTC)  # 03:05 local
    readings = [StoredReading(before, 100, 4), StoredReading(after, 100, 4)]

    bins = compute_profile(readings, bin_minutes=60, smooth=False, tz=zurich)

    assert [item.count for item in bins[:4]] == [0, 1, 0, 1]


def test_days_with_data():
    readings = [at(1, 10, 0, 100), at(1, 12, 0, 100), at(3, 0, 0, 100)]
    assert days_with_data(readings, tz=UTC) == 2
