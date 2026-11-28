"""Local history of glucose readings, stored in SQLite.

Dexcom Share only serves the last 24 hours, so every reading DexTerm sees is
kept here. Values are stored in mg/dL (the raw API value) and converted when
displayed, so changing the unit never affects the history.
"""

import datetime
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterable, Iterator, List, Optional

from pydexcom import GlucoseReading
from pydexcom.const import MMOL_L_CONVERSION_FACTOR, TREND_ARROWS

from dexterm.core import config
from dexterm.core.dexcom_client import GlucoseUnit

SCHEMA_VERSION = 1

_MIGRATIONS = {
    1: """
        CREATE TABLE readings (
            timestamp INTEGER PRIMARY KEY,  -- UTC epoch seconds
            mg_dl INTEGER NOT NULL,
            trend INTEGER NOT NULL,         -- index of pydexcom TREND_ARROWS
            fetched_at INTEGER NOT NULL     -- UTC epoch seconds
        );
    """,
}


def to_unit(mg_dl: float, unit: GlucoseUnit) -> float:
    """A mg/dL value converted to `unit` (mmol/L rounded to 0.1)."""
    if unit == GlucoseUnit.mmol_l:
        return round(mg_dl * MMOL_L_CONVERSION_FACTOR, 1)
    return mg_dl


def format_value(mg_dl: float, unit: GlucoseUnit) -> str:
    """A mg/dL value shown in `unit`, without the unit label."""
    if unit == GlucoseUnit.mmol_l:
        return f"{mg_dl * MMOL_L_CONVERSION_FACTOR:.1f}"
    return f"{round(mg_dl)}"


@dataclass(frozen=True)
class StoredReading:
    timestamp: datetime.datetime
    mg_dl: int
    trend: int

    @property
    def mmol_l(self) -> float:
        return round(self.mg_dl * MMOL_L_CONVERSION_FACTOR, 1)

    @property
    def trend_arrow(self) -> str:
        if 0 <= self.trend < len(TREND_ARROWS):
            return TREND_ARROWS[self.trend]
        return "?"

    def value(self, unit: GlucoseUnit) -> float:
        return self.mmol_l if unit == GlucoseUnit.mmol_l else self.mg_dl


def _to_epoch(value: datetime.datetime) -> int:
    if value.tzinfo is None:
        value = value.astimezone()
    return int(value.timestamp())


def _from_epoch(value: int) -> datetime.datetime:
    return datetime.datetime.fromtimestamp(value, tz=datetime.timezone.utc)


def _migrate(db: sqlite3.Connection) -> None:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        msg = (
            f"History database schema v{version} is newer than this DexTerm "
            f"(v{SCHEMA_VERSION}): please update DexTerm."
        )
        raise RuntimeError(msg)
    for target in range(version + 1, SCHEMA_VERSION + 1):
        with db:
            db.executescript(_MIGRATIONS[target])
            db.execute(f"PRAGMA user_version = {target}")


@contextmanager
def open_history() -> Iterator[sqlite3.Connection]:
    """Open (creating it if needed) the history database."""
    path = config.HISTORY_FILE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        # Health data: readable by the user only
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))

    db = sqlite3.connect(path, timeout=10)
    try:
        # WAL lets `glucose watch` write while other commands read
        db.execute("PRAGMA journal_mode = WAL")
        _migrate(db)
        yield db
    finally:
        db.close()


def add_readings(
    db: sqlite3.Connection,
    readings: Iterable[GlucoseReading],
    fetched_at: Optional[datetime.datetime] = None,
) -> int:
    """Store readings, ignoring those already known. Returns how many were new."""
    fetched = _to_epoch(fetched_at or datetime.datetime.now().astimezone())
    rows = [(_to_epoch(r.datetime), r.mg_dl, r.trend, fetched) for r in readings]
    with db:
        before = db.total_changes
        db.executemany(
            "INSERT OR IGNORE INTO readings (timestamp, mg_dl, trend, fetched_at) "
            "VALUES (?, ?, ?, ?)",
            rows,
        )
        return db.total_changes - before


def get_readings(
    db: sqlite3.Connection,
    start: datetime.datetime,
    end: datetime.datetime,
) -> List[StoredReading]:
    """Readings with start <= timestamp <= end, oldest first."""
    rows = db.execute(
        "SELECT timestamp, mg_dl, trend FROM readings "
        "WHERE timestamp BETWEEN ? AND ? ORDER BY timestamp",
        (_to_epoch(start), _to_epoch(end)),
    )
    return [StoredReading(_from_epoch(ts), mg_dl, trend) for ts, mg_dl, trend in rows]


def first_reading_time(db: sqlite3.Connection) -> Optional[datetime.datetime]:
    (value,) = db.execute("SELECT MIN(timestamp) FROM readings").fetchone()
    return None if value is None else _from_epoch(value)


def last_reading_time(db: sqlite3.Connection) -> Optional[datetime.datetime]:
    (value,) = db.execute("SELECT MAX(timestamp) FROM readings").fetchone()
    return None if value is None else _from_epoch(value)
