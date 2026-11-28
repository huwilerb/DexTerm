import datetime
import sqlite3
import stat

import pytest

from dexterm.core import config, history
from dexterm.core.dexcom_client import GlucoseUnit

from .test_poller import T0, minutes, reading_at


def test_readings_are_deduplicated():
    with history.open_history() as db:
        assert history.add_readings(db, [reading_at(T0), reading_at(T0 + minutes(5))]) == 2
        assert history.add_readings(db, [reading_at(T0 + minutes(5)), reading_at(T0 + minutes(10))]) == 1
        stored = history.get_readings(db, T0, T0 + minutes(10))

    assert [r.timestamp for r in stored] == [T0, T0 + minutes(5), T0 + minutes(10)]


def test_period_bounds_are_inclusive_and_sorted():
    with history.open_history() as db:
        history.add_readings(db, [reading_at(T0 + minutes(5 * i)) for i in reversed(range(5))])
        stored = history.get_readings(db, T0 + minutes(5), T0 + minutes(15))
        assert history.first_reading_time(db) == T0
        assert history.last_reading_time(db) == T0 + minutes(20)

    assert [r.timestamp for r in stored] == [T0 + minutes(5 * i) for i in (1, 2, 3)]


def test_empty_history():
    with history.open_history() as db:
        assert history.last_reading_time(db) is None
        assert history.get_readings(db, T0, T0 + minutes(5)) == []


def test_database_is_private_and_versioned():
    with history.open_history():
        pass
    mode = stat.S_IMODE(config.HISTORY_FILE_PATH.stat().st_mode)
    assert mode == 0o600

    db = sqlite3.connect(config.HISTORY_FILE_PATH)
    assert db.execute("PRAGMA user_version").fetchone()[0] == history.SCHEMA_VERSION
    db.close()


def test_newer_schema_is_refused():
    db = sqlite3.connect(config.HISTORY_FILE_PATH)
    db.execute(f"PRAGMA user_version = {history.SCHEMA_VERSION + 1}")
    db.close()

    with pytest.raises(RuntimeError, match="newer"):
        with history.open_history():
            pass


def test_values_and_trend():
    reading = history.StoredReading(T0, mg_dl=180, trend=4)
    assert reading.mmol_l == 10.0
    assert reading.value(GlucoseUnit.mg_dl) == 180
    assert reading.trend_arrow == "→"
    assert history.StoredReading(T0, 100, trend=42).trend_arrow == "?"
    assert history.format_value(70, GlucoseUnit.mmol_l) == "3.9"
    assert history.format_value(99.6, GlucoseUnit.mg_dl) == "100"


def test_naive_datetimes_are_local_time():
    local = datetime.datetime(2026, 1, 1, 10, 0)
    with history.open_history() as db:
        history.add_readings(db, [reading_at(local.astimezone())])
        assert history.get_readings(db, local, local) != []
