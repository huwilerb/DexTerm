import datetime
import re
from typing import Optional, Tuple

_DURATION = re.compile(r"^\s*(\d+)\s*(m|min|h|d|w)\s*$", re.IGNORECASE)
_UNITS = {"m": "minutes", "min": "minutes", "h": "hours", "d": "days", "w": "weeks"}


def parse_duration(text: str) -> datetime.timedelta:
    """Parse durations like `90m`, `3h`, `7d` or `2w`."""
    match = _DURATION.match(text)
    if not match or int(match.group(1)) == 0:
        msg = f"Invalid duration {text!r}: use e.g. 90m, 3h, 7d or 2w"
        raise ValueError(msg)
    amount, unit = int(match.group(1)), match.group(2).lower()
    return datetime.timedelta(**{_UNITS[unit]: amount})


def _aware(value: datetime.datetime) -> datetime.datetime:
    return value.astimezone() if value.tzinfo is None else value


def resolve_period(
    since: Optional[str],
    start: Optional[datetime.datetime],
    end: Optional[datetime.datetime],
    default: str,
    now: Optional[datetime.datetime] = None,
) -> Tuple[datetime.datetime, datetime.datetime]:
    """Turn `--since` / `--from` / `--to` options into a (start, end) period.

    Naive datetimes are local time. `--since` counts back from `--to` (or now).
    """
    if since is not None and start is not None:
        raise ValueError("Use either --since or --from, not both")

    end = _aware(end) if end is not None else (now or datetime.datetime.now().astimezone())
    if start is not None:
        start = _aware(start)
    else:
        start = end - parse_duration(since or default)

    if start >= end:
        raise ValueError("The start of the period must be before its end")
    return start, end


def format_age(age: datetime.timedelta) -> str:
    """How long ago, e.g. `just now`, `12 min ago`, `1 h 05 min ago`."""
    minutes = int(age.total_seconds() // 60)
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes} min ago"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min ago"
