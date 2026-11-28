import datetime

import pytest

from dexterm.core import alarms
from dexterm.core.alarms import AlarmKind, Event, evaluate, next_check_delay
from dexterm.core.history import StoredReading
from dexterm.core.settings import Alarms

T0 = datetime.datetime(2026, 1, 1, 10, 0, tzinfo=datetime.timezone.utc)


def minutes(value):
    return datetime.timedelta(minutes=value)


def reading(mg_dl, at=T0, trend=4):
    return StoredReading(at, mg_dl=mg_dl, trend=trend)


class Run:
    """Feeds readings through evaluate() and keeps the active alarms."""

    def __init__(self, settings=None, snoozes=None):
        self.settings = settings or Alarms()
        self.active = {}
        self.snoozes = snoozes or {}

    def at(self, offset_minutes, mg_dl=None, trend=4, reading_age=0, error=None):
        now = T0 + minutes(offset_minutes)
        current = None
        if mg_dl is not None:
            current = reading(mg_dl, now - minutes(reading_age), trend)
        notifications, self.active = evaluate(
            self.settings,
            now=now,
            reading=current,
            data_since=T0,
            active=self.active,
            snoozes=self.snoozes,
            error=error,
        )
        return [(n.kind, n.event) for n in notifications]


ALARM, RECOVERED = Event.alarm, Event.recovered


def test_in_range_is_silent():
    assert Run().at(0, 120) == []


def test_low_triggers_once_then_repeats():
    run = Run()
    assert run.at(0, 70) == [(AlarmKind.low, ALARM)]  # at the threshold
    assert run.at(5, 65) == []
    assert run.at(14, 66) == []
    assert run.at(15, 66) == [(AlarmKind.low, ALARM)]


def test_hysteresis_and_recovery():
    run = Run()
    run.at(0, 69)
    assert run.at(5, 72) == []  # still within the 5 mg/dL margin
    assert run.at(10, 75) == [(AlarmKind.low, RECOVERED)]
    assert run.at(15, 71) == []  # above the threshold: no new alarm


def test_urgent_low_replaces_low():
    run = Run()
    assert run.at(0, 66) == [(AlarmKind.low, ALARM)]
    assert run.at(5, 54) == [(AlarmKind.urgent_low, ALARM)]
    assert run.at(10, 54) == [(AlarmKind.urgent_low, ALARM)]  # repeats every 5 min
    # Leaving urgent low while still low: a low alarm, not a recovery
    assert run.at(15, 63) == [(AlarmKind.low, ALARM)]
    assert run.at(20, 80) == [(AlarmKind.low, RECOVERED)]


def test_urgent_low_even_when_low_is_disabled():
    run = Run(Alarms(low_enabled=False))
    assert run.at(0, 65) == []
    assert run.at(5, 50) == [(AlarmKind.urgent_low, ALARM)]


def test_high_repeats_every_two_hours():
    run = Run()
    assert run.at(0, 260) == [(AlarmKind.high, ALARM)]
    assert run.at(119, 260) == []
    assert run.at(120, 260) == [(AlarmKind.high, ALARM)]
    assert run.at(125, 240) == [(AlarmKind.high, RECOVERED)]


def test_disabled_high():
    assert Run(Alarms(high_enabled=False)).at(0, 300) == []


def test_fast_change_is_opt_in():
    assert Run().at(0, 120, trend=alarms.DOUBLE_DOWN) == []
    run = Run(Alarms(fast_change_enabled=True))
    assert run.at(0, 120, trend=alarms.DOUBLE_DOWN) == [(AlarmKind.falling_fast, ALARM)]
    assert run.at(5, 120, trend=4) == []  # no recovery message for trends
    assert run.at(10, 200, trend=alarms.DOUBLE_UP) == [(AlarmKind.rising_fast, ALARM)]


def test_missing_data_alarm_and_recovery():
    run = Run()
    assert run.at(15) == []
    assert run.at(21) == [(AlarmKind.stale, ALARM)]
    assert run.at(40) == []
    assert run.at(51) == [(AlarmKind.stale, ALARM)]
    assert run.at(55, 120) == [(AlarmKind.stale, RECOVERED)]


def test_old_reading_counts_as_missing_data():
    run = Run()
    assert run.at(30, 120, reading_age=25) == [(AlarmKind.stale, ALARM)]


def test_old_data_keeps_glucose_alarms_quiet():
    run = Run()
    run.at(0, 60)
    # 30 min later, still the same old reading: no low repeat, no recovery
    assert run.at(30, 60, reading_age=30) == [(AlarmKind.stale, ALARM)]
    assert AlarmKind.low in run.active


def test_missing_data_alarm_carries_the_error():
    notifications, _ = evaluate(
        Alarms(), now=T0 + minutes(25), reading=None, data_since=T0,
        active={}, snoozes={}, error="offline",
    )
    assert notifications[0].detail == "offline"


def test_disabled_missing_data_alarm():
    assert Run(Alarms(stale_enabled=False)).at(60) == []


def test_snooze_delays_until_its_end():
    run = Run(snoozes={"low": T0 + minutes(30)})
    assert run.at(0, 60) == []
    assert run.at(20, 60) == []
    assert run.at(31, 60) == [(AlarmKind.low, ALARM)]


def test_snooze_all_does_not_cover_urgent_low():
    run = Run(snoozes={"all": T0 + minutes(60)})
    assert run.at(0, 60) == []
    assert run.at(5, 50) == [(AlarmKind.urgent_low, ALARM)]


def test_no_recovery_for_an_alarm_that_was_only_snoozed():
    run = Run(snoozes={"low": T0 + minutes(60)})
    run.at(0, 60)
    assert run.at(5, 120) == []


def test_recovery_notifications_can_be_disabled():
    run = Run(Alarms(notify_recovery=False))
    run.at(0, 60)
    assert run.at(5, 120) == []


def test_urgent_flag():
    notifications, _ = evaluate(
        Alarms(), now=T0, reading=reading(50), data_since=T0, active={}, snoozes={}
    )
    assert notifications[0].urgent


def test_next_check_delay():
    settings = Alarms(stale_minutes=20)
    assert next_check_delay(settings, now=T0 + minutes(5), data_since=T0, active={}) == minutes(15)
    assert next_check_delay(settings, now=T0 + minutes(25), data_since=T0, active={}) == datetime.timedelta(seconds=30)
    assert next_check_delay(Alarms(stale_enabled=False), now=T0, data_since=T0, active={}) is None


def test_snooze_storage_and_caps():
    alarms.snooze("high", minutes(120), now=T0)
    alarms.snooze("all", minutes(90), now=T0)
    until = alarms.snooze("urgent_low", minutes(120), now=T0)

    assert until == T0 + alarms.MAX_URGENT_LOW_SNOOZE
    stored = alarms.read_snoozes(now=T0)
    assert stored == {
        "high": T0 + minutes(120),
        "all": T0 + minutes(90),
        "urgent_low": T0 + minutes(30),
    }
    # Expired snoozes are dropped
    assert alarms.read_snoozes(now=T0 + minutes(100)) == {"high": T0 + minutes(120)}

    alarms.clear_snoozes()
    assert alarms.read_snoozes(now=T0) == {}


def test_corrupted_snooze_file_is_ignored():
    from dexterm.core import config

    config.ALARM_SNOOZE_FILE_PATH.write_text("[1, 2")
    assert alarms.read_snoozes() == {}
