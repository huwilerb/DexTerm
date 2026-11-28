"""Daily glucose profile (AGP-style): every day of a period overlaid on 24 h.

Readings are grouped by local time of day into bins (15 minutes by default);
each bin gets the 5th, 25th, 50th, 75th and 95th percentiles of its values.
Bins with too few values are left empty rather than showing meaningless
percentiles. Values are in mg/dL.
"""

import datetime
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from dexterm.core.config import TARGET_HIGH_MG_DL, TARGET_LOW_MG_DL
from dexterm.core.history import StoredReading

PERCENTILES = (5, 25, 50, 75, 95)
MINUTES_PER_DAY = 24 * 60
# Fewer values than this in a bin: no percentiles for it
MIN_VALUES_PER_BIN = 5


def percentile(sorted_values: Sequence[float], p: float) -> float:
    """Linear interpolation between closest ranks (like numpy's default)."""
    if not sorted_values:
        raise ValueError("no values")
    position = (len(sorted_values) - 1) * p / 100
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    fraction = position - lower
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * fraction


@dataclass(frozen=True)
class ProfileBin:
    start_minute: int  # minutes after local midnight
    count: int
    # Keyed by PERCENTILES; empty when the bin has too few values
    percentiles: Dict[int, float]
    below_range: Optional[float]  # fractions of the bin values, 0..1
    in_range: Optional[float]
    above_range: Optional[float]

    @property
    def label(self) -> str:
        return f"{self.start_minute // 60:02d}:{self.start_minute % 60:02d}"

    @property
    def has_data(self) -> bool:
        return bool(self.percentiles)


def _bin_index(timestamp: datetime.datetime, bin_minutes: int, tz) -> int:
    local = timestamp.astimezone(tz)
    return (local.hour * 60 + local.minute) // bin_minutes


def _smooth(bins: List[ProfileBin]) -> List[ProfileBin]:
    """1-2-1 weighted average with the neighbouring bins, across midnight."""
    size = len(bins)
    smoothed = []
    for index, current in enumerate(bins):
        if not current.has_data:
            smoothed.append(current)
            continue
        neighbours = [bins[(index - 1) % size], bins[(index + 1) % size]]
        values = {}
        for p in PERCENTILES:
            total = 2 * current.percentiles[p]
            weight = 2
            for neighbour in neighbours:
                if neighbour.has_data:
                    total += neighbour.percentiles[p]
                    weight += 1
            values[p] = total / weight
        smoothed.append(
            ProfileBin(
                current.start_minute,
                current.count,
                values,
                current.below_range,
                current.in_range,
                current.above_range,
            )
        )
    return smoothed


def compute_profile(
    readings: Sequence[StoredReading],
    *,
    bin_minutes: int = 15,
    smooth: bool = True,
    tz: Optional[datetime.tzinfo] = None,
    target_low_mg_dl: int = TARGET_LOW_MG_DL,
    target_high_mg_dl: int = TARGET_HIGH_MG_DL,
) -> List[ProfileBin]:
    """One bin per `bin_minutes` of the day. `tz` defaults to local time."""
    if MINUTES_PER_DAY % bin_minutes:
        raise ValueError("bin_minutes must divide a day (e.g. 5, 15, 30, 60)")

    groups: List[List[int]] = [[] for _ in range(MINUTES_PER_DAY // bin_minutes)]
    for reading in readings:
        groups[_bin_index(reading.timestamp, bin_minutes, tz)].append(reading.mg_dl)

    bins = []
    for index, values in enumerate(groups):
        values.sort()
        count = len(values)
        if count >= MIN_VALUES_PER_BIN:
            percentiles = {p: percentile(values, p) for p in PERCENTILES}
        else:
            percentiles = {}
        if count:
            below = sum(1 for v in values if v < target_low_mg_dl) / count
            above = sum(1 for v in values if v > target_high_mg_dl) / count
            ranges: Tuple[Optional[float], ...] = (below, 1 - below - above, above)
        else:
            ranges = (None, None, None)
        bins.append(ProfileBin(index * bin_minutes, count, percentiles, *ranges))

    return _smooth(bins) if smooth else bins


def days_with_data(
    readings: Sequence[StoredReading], tz: Optional[datetime.tzinfo] = None
) -> int:
    return len({reading.timestamp.astimezone(tz).date() for reading in readings})
