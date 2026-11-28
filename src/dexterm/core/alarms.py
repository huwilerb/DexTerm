"""Glucose alarms: decide when to notify, from readings, time and settings.

`evaluate()` is a pure function: it gets the latest reading, the current time,
the settings, the active alarms and the snoozes, and returns the notifications
to send with the new active alarms. The poller calls it after every poll.

DexTerm alarms are a convenience on top of the Dexcom app, never a
replacement: they come minutes late, and stay silent when the computer
sleeps or the watcher is not running.
"""

import datetime
import json
from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Optional, Tuple

from dexterm.core import config
from dexterm.core.history import StoredReading
from dexterm.core.settings import Alarms
from dexterm.utils.files import atomic_write_json


class AlarmKind(str, Enum):
    urgent_low = "urgent_low"
    low = "low"
    high = "high"
    falling_fast = "falling_fast"
    rising_fast = "rising_fast"
    stale = "stale"


class Event(str, Enum):
    alarm = "alarm"
    recovered = "recovered"
    test = "test"


# How often an alarm is repeated while its condition lasts
REPEAT = {
    AlarmKind.urgent_low: datetime.timedelta(minutes=5),
    AlarmKind.low: datetime.timedelta(minutes=15),
    AlarmKind.high: datetime.timedelta(hours=2),
    AlarmKind.falling_fast: datetime.timedelta(minutes=30),
    AlarmKind.rising_fast: datetime.timedelta(minutes=30),
    AlarmKind.stale: datetime.timedelta(minutes=30),
}
# A threshold alarm ends only once the value moved this far past the
# threshold, so a value hovering around it doesn't trigger a series of alarms
HYSTERESIS_MG_DL = 5
# pydexcom trend indexes (see pydexcom.const.TREND_ARROWS)
DOUBLE_UP, DOUBLE_DOWN = 1, 7
# Snoozing the urgent low alarm is capped
MAX_URGENT_LOW_SNOOZE = datetime.timedelta(minutes=30)

# Alarms that report a recovery together once none of them is active anymore
_GROUPS = (
    (AlarmKind.urgent_low, AlarmKind.low),
    (AlarmKind.high,),
    (AlarmKind.stale,),
)
_GLUCOSE_KINDS = (
    AlarmKind.urgent_low,
    AlarmKind.low,
    AlarmKind.high,
    AlarmKind.falling_fast,
    AlarmKind.rising_fast,
)


@dataclass(frozen=True)
class Notification:
    kind: AlarmKind
    event: Event
    reading: Optional[StoredReading] = None
    detail: Optional[str] = None

    @property
    def urgent(self) -> bool:
        return self.event == Event.alarm and self.kind == AlarmKind.urgent_low


@dataclass(frozen=True)
class ActiveAlarm:
    since: datetime.datetime
    # None while snoozed: notify as soon as the snooze ends
    last_notified: Optional[datetime.datetime]


Active = Dict[AlarmKind, ActiveAlarm]
# Snooze end per alarm kind, or "all"
Snoozes = Dict[str, datetime.datetime]


def _is_snoozed(kind: AlarmKind, snoozes: Snoozes, now: datetime.datetime) -> bool:
    # "all" doesn't cover the urgent low alarm: `snooze()` gives it its own,
    # capped, entry instead
    keys = (kind.value,) if kind == AlarmKind.urgent_low else (kind.value, "all")
    for key in keys:
        until = snoozes.get(key)
        if until is not None and now < until:
            return True
    return False


def _glucose_conditions(
    settings: Alarms, reading: StoredReading, active: Active
) -> List[AlarmKind]:
    value = reading.mg_dl
    conditions = []

    def below(kind: AlarmKind, threshold: int) -> bool:
        if kind in active:
            return value < threshold + HYSTERESIS_MG_DL
        return value <= threshold

    def above(kind: AlarmKind, threshold: int) -> bool:
        if kind in active:
            return value > threshold - HYSTERESIS_MG_DL
        return value >= threshold

    if below(AlarmKind.urgent_low, settings.urgent_low_mg_dl):
        conditions.append(AlarmKind.urgent_low)
    elif settings.low_enabled and below(AlarmKind.low, settings.low_mg_dl):
        # Only when not urgent: the urgent alarm already covers it
        conditions.append(AlarmKind.low)
    if settings.high_enabled and above(AlarmKind.high, settings.high_mg_dl):
        conditions.append(AlarmKind.high)
    if settings.fast_change_enabled:
        if reading.trend == DOUBLE_DOWN:
            conditions.append(AlarmKind.falling_fast)
        elif reading.trend == DOUBLE_UP:
            conditions.append(AlarmKind.rising_fast)
    return conditions


def evaluate(
    settings: Alarms,
    *,
    now: datetime.datetime,
    reading: Optional[StoredReading],
    data_since: datetime.datetime,
    active: Active,
    snoozes: Snoozes,
    error: Optional[str] = None,
) -> Tuple[List[Notification], Active]:
    """Notifications to send now, and the new active alarms.

    `reading` is the latest known reading, `data_since` the time from which
    missing data counts (the reading time, or the watcher start without one).
    """
    stale_after = datetime.timedelta(minutes=settings.stale_minutes)
    last_data = reading.timestamp if reading is not None else data_since
    is_fresh = reading is not None and now - reading.timestamp <= stale_after

    conditions: List[AlarmKind] = []
    evaluated: Tuple[AlarmKind, ...] = (AlarmKind.stale,)
    if settings.stale_enabled and now - last_data > stale_after:
        conditions.append(AlarmKind.stale)
    if is_fresh:
        # On old data the glucose alarms keep their state until data is back
        conditions += _glucose_conditions(settings, reading, active)
        evaluated += _GLUCOSE_KINDS

    notifications: List[Notification] = []
    new_active = dict(active)

    for kind in conditions:
        current = new_active.get(kind)
        due = current is None or (
            current.last_notified is None
            or now - current.last_notified >= REPEAT[kind]
        )
        if not due:
            continue
        since = current.since if current is not None else now
        if _is_snoozed(kind, snoozes, now):
            new_active[kind] = ActiveAlarm(since=since, last_notified=None)
            continue
        detail = error if kind == AlarmKind.stale else None
        notifications.append(Notification(kind, Event.alarm, reading, detail))
        new_active[kind] = ActiveAlarm(since=since, last_notified=now)

    ended = [k for k in new_active if k in evaluated and k not in conditions]
    for kind in ended:
        del new_active[kind]

    if settings.notify_recovery:
        for group in _GROUPS:
            if any(k in ended for k in group) and not any(k in new_active for k in group):
                # Report the recovery only if the alarm was actually notified
                was_notified = any(
                    active[k].last_notified is not None for k in group if k in active
                )
                if was_notified:
                    notifications.append(Notification(group[-1], Event.recovered, reading))

    return notifications, new_active


def next_check_delay(
    settings: Alarms,
    *,
    now: datetime.datetime,
    data_since: datetime.datetime,
    active: Active,
) -> Optional[datetime.timedelta]:
    """Time until the missing data alarm would fire, if it is not active yet.

    The poller waits at most this long, so a long network backoff doesn't
    delay the alarm.
    """
    if not settings.stale_enabled or AlarmKind.stale in active:
        return None
    deadline = data_since + datetime.timedelta(minutes=settings.stale_minutes)
    return max(deadline - now, datetime.timedelta(seconds=30))


# Snoozes are written by `dexterm alarm snooze` and read by the watcher


def read_snoozes(now: Optional[datetime.datetime] = None) -> Snoozes:
    path = config.ALARM_SNOOZE_FILE_PATH
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as file:
            raw = json.load(file)
        snoozes = {key: datetime.datetime.fromisoformat(value) for key, value in raw.items()}
    except (ValueError, TypeError, AttributeError):
        return {}
    now = now or datetime.datetime.now().astimezone()
    return {key: until for key, until in snoozes.items() if until > now}


def write_snoozes(snoozes: Snoozes) -> None:
    atomic_write_json(
        config.ALARM_SNOOZE_FILE_PATH,
        {key: until.isoformat() for key, until in snoozes.items()},
    )


def snooze(
    target: str,
    duration: datetime.timedelta,
    now: Optional[datetime.datetime] = None,
) -> datetime.datetime:
    """Snooze one alarm kind (or "all") and return the snooze end.

    The urgent low alarm is never snoozed longer than MAX_URGENT_LOW_SNOOZE,
    including through "all".
    """
    now = now or datetime.datetime.now().astimezone()
    snoozes = read_snoozes(now)
    until = now + duration
    if target == AlarmKind.urgent_low.value:
        until = now + min(duration, MAX_URGENT_LOW_SNOOZE)
    snoozes[target] = until
    if target == "all":
        snoozes[AlarmKind.urgent_low.value] = now + min(duration, MAX_URGENT_LOW_SNOOZE)
    write_snoozes(snoozes)
    return until


def clear_snoozes() -> None:
    write_snoozes({})

