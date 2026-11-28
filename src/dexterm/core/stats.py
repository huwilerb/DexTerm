"""Summary statistics over a period of the glucose history."""

import datetime
import statistics
from dataclasses import dataclass
from typing import List, Optional

from dexterm.core.config import (
    CLIENT_UPDATE_INTERVAL_MINUTES,
    TARGET_HIGH_MG_DL,
    TARGET_LOW_MG_DL,
)
from dexterm.core.history import StoredReading

READING_INTERVAL = datetime.timedelta(minutes=CLIENT_UPDATE_INTERVAL_MINUTES)


@dataclass(frozen=True)
class GlucoseStats:
    start: datetime.datetime
    end: datetime.datetime
    count: int
    expected_count: int
    mean_mg_dl: float
    sd_mg_dl: float
    min_mg_dl: int
    max_mg_dl: int
    below_range: float  # fractions of the readings, 0..1
    in_range: float
    above_range: float
    target_low_mg_dl: int
    target_high_mg_dl: int

    @property
    def coverage(self) -> float:
        """Share of the expected readings (one every 5 minutes) that exist."""
        return min(1.0, self.count / self.expected_count) if self.expected_count else 0.0

    @property
    def cv(self) -> float:
        """Coefficient of variation (SD / mean)."""
        return self.sd_mg_dl / self.mean_mg_dl if self.mean_mg_dl else 0.0


def compute_stats(
    readings: List[StoredReading],
    start: datetime.datetime,
    end: datetime.datetime,
    *,
    history_start: Optional[datetime.datetime] = None,
    now: Optional[datetime.datetime] = None,
    target_low_mg_dl: int = TARGET_LOW_MG_DL,
    target_high_mg_dl: int = TARGET_HIGH_MG_DL,
) -> Optional[GlucoseStats]:
    """Statistics of `readings` over [start, end], or None without readings.

    The expected number of readings only counts the part of the period
    covered by the history (from `history_start`) and not in the future.
    """
    if not readings:
        return None

    values = [reading.mg_dl for reading in readings]
    count = len(values)

    covered_start = max(start, history_start) if history_start else start
    covered_end = min(end, now or datetime.datetime.now().astimezone())
    expected = max(1, int((covered_end - covered_start) / READING_INTERVAL) + 1)

    below = sum(1 for value in values if value < target_low_mg_dl)
    above = sum(1 for value in values if value > target_high_mg_dl)

    return GlucoseStats(
        start=start,
        end=end,
        count=count,
        expected_count=expected,
        mean_mg_dl=statistics.fmean(values),
        sd_mg_dl=statistics.pstdev(values),
        min_mg_dl=min(values),
        max_mg_dl=max(values),
        below_range=below / count,
        in_range=(count - below - above) / count,
        above_range=above / count,
        target_low_mg_dl=target_low_mg_dl,
        target_high_mg_dl=target_high_mg_dl,
    )
