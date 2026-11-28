import datetime

import pytest

from dexterm.utils.periods import parse_duration, resolve_period

NOW = datetime.datetime(2026, 1, 15, 12, 0, tzinfo=datetime.timezone.utc)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("90m", datetime.timedelta(minutes=90)),
        ("15min", datetime.timedelta(minutes=15)),
        ("3h", datetime.timedelta(hours=3)),
        ("7D", datetime.timedelta(days=7)),
        ("2w", datetime.timedelta(weeks=2)),
    ],
)
def test_parse_duration(text, expected):
    assert parse_duration(text) == expected


@pytest.mark.parametrize("text", ["", "3", "h", "0d", "-1d", "3y", "1.5h"])
def test_invalid_durations(text):
    with pytest.raises(ValueError):
        parse_duration(text)


def test_default_period_ends_now():
    assert resolve_period(None, None, None, default="24h", now=NOW) == (
        NOW - datetime.timedelta(hours=24),
        NOW,
    )


def test_since_counts_back_from_to():
    end = NOW - datetime.timedelta(days=1)
    start, resolved_end = resolve_period("3h", None, end, default="24h", now=NOW)
    assert (start, resolved_end) == (end - datetime.timedelta(hours=3), end)


def test_from_and_to():
    start = datetime.datetime(2026, 1, 10)
    end = datetime.datetime(2026, 1, 11)
    resolved = resolve_period(None, start, end, default="24h", now=NOW)
    assert resolved == (start.astimezone(), end.astimezone())


def test_since_and_from_are_exclusive():
    with pytest.raises(ValueError, match="not both"):
        resolve_period("3h", NOW - datetime.timedelta(days=1), None, default="24h", now=NOW)


def test_start_must_be_before_end():
    with pytest.raises(ValueError, match="before"):
        resolve_period(None, NOW, NOW - datetime.timedelta(hours=1), default="24h", now=NOW)
