"""Everything the TUI shows, loaded from local files (no network).

The TUI never calls Dexcom: `glucose watch` (or its service) keeps the
history, the cache and the watcher state up to date, and the TUI reads them.
"""

import datetime
from dataclasses import dataclass
from typing import List, Optional

from dexterm.core import alarms as alarm_engine
from dexterm.core.history import (
    StoredReading,
    first_reading_time,
    get_readings,
    open_history,
)
from dexterm.core.settings import Settings, get_settings
from dexterm.core.state import WatchState, read_watch_state
from dexterm.core.stats import GlucoseStats, compute_stats

CHART_WINDOW = datetime.timedelta(hours=24)
STATS_WINDOW = datetime.timedelta(days=14)


@dataclass(frozen=True)
class Snapshot:
    now: datetime.datetime
    settings: Settings
    readings: List[StoredReading]  # last 14 days, oldest first
    history_start: Optional[datetime.datetime]
    watcher: Optional[WatchState]
    snoozes: alarm_engine.Snoozes

    @property
    def latest(self) -> Optional[StoredReading]:
        return self.readings[-1] if self.readings else None

    @property
    def age(self) -> Optional[datetime.timedelta]:
        return None if self.latest is None else self.now - self.latest.timestamp

    @property
    def is_stale(self) -> bool:
        minutes = self.settings.alarms.stale_minutes
        return self.age is None or self.age > datetime.timedelta(minutes=minutes)

    @property
    def watcher_running(self) -> bool:
        return self.watcher is not None and self.watcher.is_alive

    @property
    def active_alarms(self) -> List[str]:
        return self.watcher.active_alarms if self.watcher_running else []

    def readings_since(self, start: datetime.datetime) -> List[StoredReading]:
        return [reading for reading in self.readings if reading.timestamp >= start]

    def _stats(self, start: datetime.datetime) -> Optional[GlucoseStats]:
        metrics = self.settings.metrics
        return compute_stats(
            self.readings_since(start),
            start,
            self.now,
            history_start=self.history_start,
            now=self.now,
            target_low_mg_dl=metrics.target_low_mg_dl,
            target_high_mg_dl=metrics.target_high_mg_dl,
        )

    def stats_today(self) -> Optional[GlucoseStats]:
        midnight = self.now.replace(hour=0, minute=0, second=0, microsecond=0)
        return self._stats(midnight)

    def stats_period(self) -> Optional[GlucoseStats]:
        return self._stats(self.now - STATS_WINDOW)


def load_snapshot(now: Optional[datetime.datetime] = None) -> Snapshot:
    now = now or datetime.datetime.now().astimezone()
    with open_history() as db:
        readings = get_readings(db, now - STATS_WINDOW, now)
        history_start = first_reading_time(db)
    return Snapshot(
        now=now,
        settings=get_settings(),
        readings=readings,
        history_start=history_start,
        watcher=read_watch_state(),
        snoozes=alarm_engine.read_snoozes(now),
    )
