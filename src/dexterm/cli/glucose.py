import csv
import datetime
import io
import json
import logging
import os
import shutil
import signal
import sys
from enum import Enum
from typing import Annotated, List, Optional

import typer
from pydexcom.errors import DexcomError
from rich import print
from rich.table import Table

from dexterm.core.config import WATCH_FATAL_EXIT_CODE
from dexterm.core.data import (
    format_reading,
    is_stale,
    parse_timestamp,
    read_glucose_data,
    resolve_credentials,
    update_glucose_data,
)
from dexterm.core.dexcom_client import GlucoseUnit
from dexterm.core.history import (
    StoredReading,
    first_reading_time,
    format_value,
    get_readings,
    open_history,
)
from dexterm.core import notify
from dexterm.core.alarms import AlarmKind, Event, Notification
from dexterm.core.plotting import render_plot, render_profile, sparkline
from dexterm.core.profile import (
    MIN_VALUES_PER_BIN,
    PERCENTILES,
    compute_profile,
    days_with_data,
)
from dexterm.core.poller import FatalPollError, Poller
from dexterm.core.settings import Metrics, get_settings
from dexterm.core.state import active_watcher, read_watch_state
from dexterm.core.stats import GlucoseStats, compute_stats
from dexterm.utils.periods import resolve_period

_DATE_FORMATS = [
    "%Y-%m-%d",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
]
Since = Annotated[
    Optional[str],
    typer.Option(help="Period ending now (or at --to), e.g. 90m, 3h, 7d, 2w"),
]
From = Annotated[
    Optional[datetime.datetime],
    typer.Option("--from", formats=_DATE_FORMATS, help="Start of the period (local time)"),
]
To = Annotated[
    Optional[datetime.datetime],
    typer.Option("--to", formats=_DATE_FORMATS, help="End of the period (local time)"),
]


SPARK_WINDOW = datetime.timedelta(hours=2)


class OutputFormat(str, Enum):
    table = "table"
    json = "json"
    csv = "csv"


AskPassword = Annotated[
    bool,
    typer.Option(
        "--ask-password",
        help="Prompt for the password (hidden) instead of using the settings",
    ),
]


app = typer.Typer()


def _read_cache_or_exit() -> dict:
    data = read_glucose_data()
    if data is None:
        print("[yellow]No glucose data yet.[/yellow] Run `dexterm glucose update` first.")
        raise typer.Exit(code=1)
    return data


def _format_age(age: datetime.timedelta) -> str:
    minutes = int(age.total_seconds() // 60)
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes} min ago"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min ago"


def _print_watcher_status(now: datetime.datetime) -> None:
    state = read_watch_state()
    if state is None or not state.running:
        print("Watcher:      not running")
    elif not state.is_alive:
        print("Watcher:      [red]stopped unexpectedly[/red]")
    else:
        line = f"Watcher:      [green]running[/green] (pid {state.pid})"
        if state.next_poll is not None:
            line += f", next fetch at {state.next_poll.astimezone():%H:%M}"
        print(line)

    if state is not None and state.last_error:
        print(f"Last error:   [red]{state.last_error}[/red]")
    if state is not None and state.is_alive and state.active_alarms:
        print(f"Alarms:       [red]{', '.join(state.active_alarms)}[/red]")


@app.command()
def status():
    """Display how fresh the cached glucose data is and the watcher state"""
    now = datetime.datetime.now().astimezone()
    data = read_glucose_data()

    if data is None:
        print("[yellow]No glucose data yet.[/yellow] Run `dexterm glucose update` first.")
    else:
        reading_time = parse_timestamp(data["DT"])
        fetch_time = parse_timestamp(data["WT"])
        print(f"Last reading: {reading_time:%Y-%m-%d %H:%M} ({_format_age(now - reading_time)})")
        print(f"Last update:  {fetch_time:%Y-%m-%d %H:%M} ({_format_age(now - fetch_time)})")
        if is_stale(data, now):
            print("Status:       [red]stale[/red]")
        else:
            print("Status:       [green]up to date[/green]")

    _print_watcher_status(now)

    if data is None:
        raise typer.Exit(code=1)


@app.command()
def current(
    as_json: Annotated[
        bool, typer.Option("--json", help="Print the raw cached data as JSON")
    ] = False,
    spark: Annotated[
        bool, typer.Option("--spark", help="Add a sparkline of the last 2 hours")
    ] = False,
):
    """Display the current CGM value"""
    data = _read_cache_or_exit()
    line = None
    if spark:
        end = datetime.datetime.now().astimezone()
        start = end - SPARK_WINDOW
        line = sparkline(_load_readings(start, end), start, end)

    if as_json:
        if line is not None:
            data["Sparkline"] = line
        typer.echo(json.dumps(data, ensure_ascii=False))
    elif line is not None:
        typer.echo(f"{format_reading(data)} {line}")
    else:
        typer.echo(format_reading(data))


@app.command()
def update(
    print_result: Annotated[
        bool, typer.Option(help="Print the results once finished")
    ] = False,
    ask_password: AskPassword = False,
):
    """Fetch the last 24 hours: latest value to cache, all readings to history"""
    settings = get_settings()
    password = typer.prompt("Password", hide_input=True) if ask_password else None

    try:
        data, new_count = update_glucose_data(settings, password=password)
    except (ValueError, FileNotFoundError, DexcomError) as error:
        print(f"[red]Error:[/red] {error}")
        raise typer.Exit(code=1)

    if print_result:
        typer.echo(f"{format_reading(data)} ({new_count} new readings in history)")


def _stop_on_sigterm(signum: int, frame: Optional[object]) -> None:
    raise KeyboardInterrupt


@app.command()
def watch(ask_password: AskPassword = False):
    """Keep the cache up to date by fetching each new reading (until stopped)"""
    running = active_watcher()
    if running is not None:
        print(f"[red]Error:[/red] a watcher is already running (pid {running.pid})")
        raise typer.Exit(code=1)

    settings = get_settings()
    password = typer.prompt("Password", hide_input=True) if ask_password else None
    try:
        credentials = resolve_credentials(settings, password)
    except FileNotFoundError as error:
        print(f"[red]Error:[/red] {error}")
        raise typer.Exit(code=WATCH_FATAL_EXIT_CODE)
    if credentials.missing_fields:
        missing = ", ".join(credentials.missing_fields)
        print(f"[red]Error:[/red] Missing credentials: {missing}")
        raise typer.Exit(code=WATCH_FATAL_EXIT_CODE)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("pydexcom").setLevel(logging.WARNING)
    # systemd stops services with SIGTERM: handle it like Ctrl+C
    previous_handler = signal.signal(signal.SIGTERM, _stop_on_sigterm)

    poller = Poller(credentials, settings.metrics, alarms=settings.alarms)
    try:
        poller.run()
    except KeyboardInterrupt:
        print("Watcher stopped.")
    except FatalPollError as error:
        print(f"[red]Error:[/red] {error}")
        # Nothing will be watched anymore: say it, unless alarms are off
        if settings.alarms.stale_enabled:
            notify.send(
                [Notification(AlarmKind.stale, Event.alarm, poller.latest, f"watcher stopped: {error}")],
                settings.alarms,
                settings.metrics.glucose_unit,
            )
        raise typer.Exit(code=WATCH_FATAL_EXIT_CODE)
    finally:
        signal.signal(signal.SIGTERM, previous_handler)


def _period_or_exit(since, start, end, default):
    try:
        return resolve_period(since, start, end, default=default)
    except ValueError as error:
        raise typer.BadParameter(str(error))


def _load_readings(start, end) -> List[StoredReading]:
    with open_history() as db:
        return get_readings(db, start, end)


def _reading_dict(reading: StoredReading) -> dict:
    return {
        "timestamp": reading.timestamp.astimezone().isoformat(),
        "mg_dl": reading.mg_dl,
        "mmol_l": reading.mmol_l,
        "trend": reading.trend_arrow,
    }


def _colored_value(mg_dl: int, metrics: Metrics) -> str:
    text = format_value(mg_dl, metrics.glucose_unit)
    if mg_dl < metrics.target_low_mg_dl:
        return f"[red]{text}[/red]"
    if mg_dl > metrics.target_high_mg_dl:
        return f"[yellow]{text}[/yellow]"
    return text


@app.command()
def history(
    since: Since = None,
    start: From = None,
    end: To = None,
    output: Annotated[
        OutputFormat, typer.Option("--format", help="Output format")
    ] = OutputFormat.table,
):
    """Show the stored readings of a period (default: last 24 hours)"""
    start, end = _period_or_exit(since, start, end, default="24h")
    readings = _load_readings(start, end)

    if output == OutputFormat.json:
        typer.echo(json.dumps([_reading_dict(r) for r in readings], ensure_ascii=False))
        return
    if output == OutputFormat.csv:
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=["timestamp", "mg_dl", "mmol_l", "trend"])
        writer.writeheader()
        writer.writerows(_reading_dict(r) for r in readings)
        typer.echo(buffer.getvalue(), nl=False)
        return

    period = f"{start.astimezone():%Y-%m-%d %H:%M} → {end.astimezone():%Y-%m-%d %H:%M}"
    if not readings:
        print(f"No readings between {period}.")
        return

    metrics = get_settings().metrics
    unit = metrics.glucose_unit
    print(f"Glucose history, {period}")
    table = Table()
    table.add_column("Time")
    table.add_column(unit.label, justify="right")
    table.add_column("Trend", justify="center")
    for reading in readings:
        table.add_row(
            f"{reading.timestamp.astimezone():%Y-%m-%d %H:%M}",
            _colored_value(reading.mg_dl, metrics),
            reading.trend_arrow,
        )
    print(table)


def _stats_dict(result: GlucoseStats) -> dict:
    return {
        "start": result.start.astimezone().isoformat(),
        "end": result.end.astimezone().isoformat(),
        "count": result.count,
        "expected_count": result.expected_count,
        "coverage": round(result.coverage, 3),
        "mean_mg_dl": round(result.mean_mg_dl, 1),
        "sd_mg_dl": round(result.sd_mg_dl, 1),
        "cv": round(result.cv, 3),
        "min_mg_dl": result.min_mg_dl,
        "max_mg_dl": result.max_mg_dl,
        "target_low_mg_dl": result.target_low_mg_dl,
        "target_high_mg_dl": result.target_high_mg_dl,
        "below_range": round(result.below_range, 3),
        "in_range": round(result.in_range, 3),
        "above_range": round(result.above_range, 3),
    }


@app.command()
def stats(
    since: Since = None,
    start: From = None,
    end: To = None,
    as_json: Annotated[bool, typer.Option("--json", help="Print as JSON")] = False,
):
    """Summary of a period: average, variability, time in range (default: 14 days)"""
    start, end = _period_or_exit(since, start, end, default="14d")
    with open_history() as db:
        readings = get_readings(db, start, end)
        history_start = first_reading_time(db)
    metrics = get_settings().metrics
    result = compute_stats(
        readings,
        start,
        end,
        history_start=history_start,
        target_low_mg_dl=metrics.target_low_mg_dl,
        target_high_mg_dl=metrics.target_high_mg_dl,
    )

    if as_json:
        typer.echo(json.dumps(None if result is None else _stats_dict(result)))
        return

    period = f"{start.astimezone():%Y-%m-%d %H:%M} → {end.astimezone():%Y-%m-%d %H:%M}"
    if result is None:
        print(f"No readings between {period}.")
        return

    unit = metrics.glucose_unit
    label = unit.label
    low = format_value(result.target_low_mg_dl, unit)
    high = format_value(result.target_high_mg_dl, unit)

    def pct(value: float) -> str:
        return f"{value:.0%}"

    rows = [
        ("Period", period),
        (
            "Readings",
            f"{result.count} of {result.expected_count} expected ({pct(result.coverage)})",
        ),
        ("Average", f"{format_value(result.mean_mg_dl, unit)} {label}"),
        (
            "Std deviation",
            f"{format_value(result.sd_mg_dl, unit)} {label} (CV {pct(result.cv)})",
        ),
        (
            "Min / Max",
            f"{format_value(result.min_mg_dl, unit)} / "
            f"{format_value(result.max_mg_dl, unit)} {label}",
        ),
        (f"Below {low}", f"[red]{pct(result.below_range)}[/red]"),
        (f"In range {low}–{high}", f"[green]{pct(result.in_range)}[/green]"),
        (f"Above {high}", f"[yellow]{pct(result.above_range)}[/yellow]"),
    ]
    width = max(len(name) for name, _ in rows) + 2
    for name, value in rows:
        print(f"{name + ':':<{width}}{value}")


@app.command()
def plot(
    since: Since = None,
    start: From = None,
    end: To = None,
    width: Annotated[
        Optional[int], typer.Option(min=30, help="Width in columns (default: terminal)")
    ] = None,
    height: Annotated[
        Optional[int], typer.Option(min=8, help="Height in rows (default: terminal)")
    ] = None,
):
    """Plot the glucose curve of a period (default: last 24 hours)"""
    start, end = _period_or_exit(since, start, end, default="24h")
    readings = _load_readings(start, end)
    if not readings:
        period = f"{start.astimezone():%Y-%m-%d %H:%M} → {end.astimezone():%Y-%m-%d %H:%M}"
        print(f"No readings between {period}.")
        return

    terminal = shutil.get_terminal_size((100, 30))
    metrics = get_settings().metrics
    chart = render_plot(
        readings,
        start,
        end,
        metrics.glucose_unit,
        target_low_mg_dl=metrics.target_low_mg_dl,
        target_high_mg_dl=metrics.target_high_mg_dl,
        width=width or terminal.columns,
        height=height or max(12, min(terminal.lines - 4, 30)),
        color=sys.stdout.isatty() and "NO_COLOR" not in os.environ,
    )
    typer.echo(chart)


class ProfileFormat(str, Enum):
    chart = "chart"
    table = "table"
    json = "json"
    csv = "csv"


# Below this, the profile may not represent usual days
PROFILE_MIN_DAYS = 14
PROFILE_MIN_COVERAGE = 0.7


def _profile_rows(bins):
    for item in bins:
        row = {"time": item.label, "count": item.count}
        for p in PERCENTILES:
            value = item.percentiles.get(p)
            row[f"p{p}_mg_dl"] = None if value is None else round(value, 1)
        for name in ("below_range", "in_range", "above_range"):
            value = getattr(item, name)
            row[name] = None if value is None else round(value, 3)
        yield row


@app.command()
def profile(
    since: Since = None,
    start: From = None,
    end: To = None,
    output: Annotated[
        ProfileFormat, typer.Option("--format", help="Output format")
    ] = ProfileFormat.chart,
    width: Annotated[
        Optional[int], typer.Option(min=40, help="Chart width (default: terminal)")
    ] = None,
    height: Annotated[
        Optional[int], typer.Option(min=10, help="Chart height (default: terminal)")
    ] = None,
):
    """Daily profile: all days of a period overlaid on 24 h (default: 14 days)"""
    start, end = _period_or_exit(since, start, end, default="14d")
    with open_history() as db:
        readings = get_readings(db, start, end)
        history_start = first_reading_time(db)

    metrics = get_settings().metrics
    unit = metrics.glucose_unit
    targets = {
        "target_low_mg_dl": metrics.target_low_mg_dl,
        "target_high_mg_dl": metrics.target_high_mg_dl,
    }
    summary = compute_stats(readings, start, end, history_start=history_start, **targets)
    days = days_with_data(readings)
    hourly = compute_profile(readings, bin_minutes=60, smooth=False, **targets)

    if output == ProfileFormat.json:
        typer.echo(
            json.dumps(
                {
                    "start": start.astimezone().isoformat(),
                    "end": end.astimezone().isoformat(),
                    "days_with_data": days,
                    "coverage": None if summary is None else round(summary.coverage, 3),
                    "bin_minutes": 60,
                    "bins": list(_profile_rows(hourly)),
                }
            )
        )
        return
    if output == ProfileFormat.csv:
        rows = list(_profile_rows(hourly))
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
        typer.echo(buffer.getvalue(), nl=False)
        return

    period = f"{start.astimezone():%Y-%m-%d %H:%M} → {end.astimezone():%Y-%m-%d %H:%M}"
    if summary is None:
        print(f"No readings between {period}.")
        return

    print(
        f"Daily profile, {period}: {days} days with data, "
        f"{summary.coverage:.0%} of the expected readings"
    )
    if end - start < datetime.timedelta(days=PROFILE_MIN_DAYS) or summary.coverage < PROFILE_MIN_COVERAGE:
        print(
            f"[yellow]Less than {PROFILE_MIN_DAYS} days or {PROFILE_MIN_COVERAGE:.0%} of the "
            "readings: this profile may not represent your usual days.[/yellow]"
        )

    if output == ProfileFormat.table:
        table = Table()
        table.add_column("Hour")
        table.add_column("n", justify="right")
        for name in ("5%", "25%", "Median", "75%", "95%"):
            table.add_column(name, justify="right")
        table.add_column("Below", justify="right")
        table.add_column("In range", justify="right")
        table.add_column("Above", justify="right")
        for item in hourly:
            values = [
                "-" if not item.has_data else _colored_value(round(item.percentiles[p]), metrics)
                for p in PERCENTILES
            ]
            ranges = [
                "-" if value is None else f"{value:.0%}"
                for value in (item.below_range, item.in_range, item.above_range)
            ]
            table.add_row(item.label, str(item.count), *values, *ranges)
        print(table)
        print(f"Values in {unit.label}. Hours with fewer than {MIN_VALUES_PER_BIN} readings show '-'.")
        return

    terminal = shutil.get_terminal_size((100, 30))
    chart = render_profile(
        compute_profile(readings, bin_minutes=15, smooth=True, **targets),
        unit,
        width=width or terminal.columns,
        height=height or max(14, min(terminal.lines - 6, 30)),
        color=sys.stdout.isatty() and "NO_COLOR" not in os.environ,
        **targets,
    )
    typer.echo(chart)
