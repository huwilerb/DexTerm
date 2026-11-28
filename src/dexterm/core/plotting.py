"""Terminal charts of the glucose history (plotext) and one-line sparklines."""

import datetime
import math
from typing import List, Sequence

import plotext as plt

from dexterm.core.config import (
    CLIENT_UPDATE_INTERVAL_MINUTES,
    TARGET_HIGH_MG_DL,
    TARGET_LOW_MG_DL,
)
from dexterm.core.dexcom_client import GlucoseUnit
from dexterm.core.history import StoredReading, to_unit
from dexterm.core.profile import ProfileBin

READING_INTERVAL = datetime.timedelta(minutes=CLIENT_UPDATE_INTERVAL_MINUTES)
# Above this interval between two readings, the curve is broken instead of
# drawing a misleading straight line over the missing data
MAX_GAP = datetime.timedelta(minutes=10)

SPARK_LEVELS = "▁▂▃▄▅▆▇█"
# Smallest value span of a sparkline (mg/dL, about 2 mmol/L), so that a flat
# curve with small noise doesn't look like big swings
SPARK_MIN_SPAN = 36


def gap_indices(readings: Sequence[StoredReading]) -> List[int]:
    """Indices of the readings that follow a gap longer than MAX_GAP."""
    return [
        index
        for index in range(1, len(readings))
        if readings[index].timestamp - readings[index - 1].timestamp > MAX_GAP
    ]


def _local_naive(value: datetime.datetime) -> datetime.datetime:
    # plotext reads naive dates in its own zone: give it local wall-clock time
    return value.astimezone().replace(tzinfo=None)


def _date_form(span: datetime.timedelta) -> str:
    if span <= datetime.timedelta(days=1):
        return "%H:%M"
    if span <= datetime.timedelta(days=4):
        return "%d/%m %H:%M"
    return "%d/%m"


def _target_line(fig, y: float, x_start, x_end, color: str) -> None:
    """Horizontal line drawn as a signal: plotext's own line() forces a
    white background, unreadable on dark terminals."""
    line = fig.signal([x_start, x_end], [y, y], marker=plt.marker("─", plt.pixel(foreground=color)))
    line.lines()
    fig.draw(line)


def _dot(color: str):
    return plt.marker("•", plt.pixel(foreground=color))


def render_plot(
    readings: Sequence[StoredReading],
    start: datetime.datetime,
    end: datetime.datetime,
    unit: GlucoseUnit,
    *,
    width: int,
    height: int,
    color: bool = True,
    target_low_mg_dl: int = TARGET_LOW_MG_DL,
    target_high_mg_dl: int = TARGET_HIGH_MG_DL,
) -> str:
    """Glucose curve over [start, end] with the target range, as a string."""
    low = to_unit(target_low_mg_dl, unit)
    high = to_unit(target_high_mg_dl, unit)

    # The size is always given explicitly (the CLI reads the terminal size
    # itself), so plotext must not cap it to the terminal it detects
    plt.terminal.limit(width=False, height=False)
    fig = plt.figure
    fig.clear()
    fig.theme("simple")
    fig.plot_size(width, height)
    fig.date().activate(form=_date_form(end - start))
    fig.title(
        f"Glucose ({unit.label}), "
        f"{start.astimezone():%Y-%m-%d %H:%M} → {end.astimezone():%Y-%m-%d %H:%M}"
    )

    xs = [_local_naive(reading.timestamp) for reading in readings]
    ys = [to_unit(reading.mg_dl, unit) for reading in readings]

    # Target range first, so the readings are drawn over it
    _target_line(fig, low, _local_naive(start), _local_naive(end), "red")
    _target_line(fig, high, _local_naive(start), _local_naive(end), "yellow")

    curve = fig.signal(xs, ys, marker=_dot("cyan"))
    curve.lines()
    for index in gap_indices(readings):
        curve.line(index, False)
    fig.draw(curve)

    # Out of range readings drawn again on top, in their own color
    for color_name, keep in (
        ("red", lambda r: r.mg_dl < target_low_mg_dl),
        ("yellow", lambda r: r.mg_dl > target_high_mg_dl),
    ):
        points = [(x, y) for x, y, r in zip(xs, ys, readings) if keep(r)]
        if points:
            fig.draw(fig.signal([p[0] for p in points], [p[1] for p in points], marker=_dot(color_name)))

    # Keep the target lines in view even when every value is in range
    margin = to_unit(10, unit)
    fig.ruler("x").lim(_local_naive(start), _local_naive(end))
    fig.ruler("y").lim(min(ys + [low]) - margin, max(ys + [high]) + margin)

    return fig.build().string(colorless=not color)


def sparkline(
    readings: Sequence[StoredReading],
    start: datetime.datetime,
    end: datetime.datetime,
) -> str:
    """One character per 5-minute slot of [start, end]; missing slots are blank."""
    slots = max(1, math.ceil((end - start) / READING_INTERVAL))
    values: List[float] = [math.nan] * slots
    for reading in readings:
        index = int((reading.timestamp - start) / READING_INTERVAL)
        if 0 <= index < slots:
            values[index] = reading.mg_dl

    known = [value for value in values if not math.isnan(value)]
    if not known:
        return " " * slots

    span = max(max(known) - min(known), SPARK_MIN_SPAN)
    bottom = (max(known) + min(known)) / 2 - span / 2
    top_level = len(SPARK_LEVELS) - 1

    chars = []
    for value in values:
        if math.isnan(value):
            chars.append(" ")
        else:
            level = round((value - bottom) / span * top_level)
            chars.append(SPARK_LEVELS[max(0, min(top_level, level))])
    return "".join(chars)


def _segments(bins: Sequence[ProfileBin]) -> List[List[ProfileBin]]:
    """Runs of consecutive bins that have percentiles."""
    segments: List[List[ProfileBin]] = []
    current: List[ProfileBin] = []
    for item in bins:
        if item.has_data:
            current.append(item)
        elif current:
            segments.append(current)
            current = []
    if current:
        segments.append(current)
    return segments


PROFILE_LEGEND = "█ median   ▒ 25-75% of values   · 5-95% of values   ─ target range"


def render_profile(
    bins: Sequence[ProfileBin],
    unit: GlucoseUnit,
    *,
    width: int,
    height: int,
    color: bool = True,
    target_low_mg_dl: int = TARGET_LOW_MG_DL,
    target_high_mg_dl: int = TARGET_HIGH_MG_DL,
) -> str:
    """Percentile bands and median over the 24 hours of a day, as a string."""
    plt.terminal.limit(width=False, height=False)
    fig = plt.figure
    fig.clear()
    fig.theme("simple")
    fig.plot_size(width, height)
    fig.title(f"Daily profile ({unit.label})")

    def signal(items, p, char, color_name):
        xs = [item.start_minute for item in items]
        ys = [to_unit(item.percentiles[p], unit) for item in items]
        return fig.signal(xs, ys, marker=plt.marker(char, plt.pixel(foreground=color_name)))

    low = to_unit(target_low_mg_dl, unit)
    high = to_unit(target_high_mg_dl, unit)
    _target_line(fig, low, 0, 24 * 60, "red")
    _target_line(fig, high, 0, 24 * 60, "yellow")

    values = []
    for items in _segments(bins):
        # Each band: vertical lines from its upper curve down to its lower one
        for (top, bottom, char, color_name) in ((95, 5, "·", "blue"), (75, 25, "▒", "cyan")):
            upper = signal(items, top, char, color_name)
            upper.fill(signal(items, bottom, char, color_name))
            fig.draw(upper)
        median = signal(items, 50, "█", "white")
        median.lines()
        fig.draw(median)
        values += [to_unit(item.percentiles[p], unit) for item in items for p in (5, 95)]


    margin = to_unit(10, unit)
    fig.ruler("x").lim(0, 24 * 60)
    hours = range(0, 25, 3)
    fig.ruler("x").ticks([h * 60 for h in hours], [f"{h:02d}:00" for h in hours])
    fig.ruler("y").lim(min(values + [low]) - margin, max(values + [high]) + margin)

    return fig.build().string(colorless=not color) + "\n" + PROFILE_LEGEND
