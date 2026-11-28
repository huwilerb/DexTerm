import shutil
import sys
from enum import Enum
from typing import Annotated, Optional

import typer
from rich import box, print
from rich.table import Table

from dexterm.cli.settings import parse_glucose
from dexterm.core import alarms as alarm_engine
from dexterm.core import notify
from dexterm.core.alarms import AlarmKind, Event, Notification
from dexterm.core.history import latest_reading, open_history
from dexterm.core.settings import Alarms, get_settings, update_settings
from dexterm.core.state import read_watch_state
from dexterm.core.units import format_value
from dexterm.utils.periods import parse_duration

app = typer.Typer(
    help=(
        "Glucose alarms, checked by `dexterm glucose watch`. They complement "
        "the Dexcom app alarms and never replace them."
    )
)

DISCLAIMER = (
    "DexTerm alarms come minutes after the sensor and stay silent when the "
    "computer sleeps or the watcher stops: keep the Dexcom app alarms on."
)


class Threshold(str, Enum):
    urgent_low = "urgent-low"
    low = "low"
    high = "high"
    stale = "stale"


class Feature(str, Enum):
    low = "low"
    high = "high"
    fast = "fast"
    stale = "stale"
    recovery = "recovery"
    desktop = "desktop"


_FEATURE_FIELDS = {
    Feature.low: "low_enabled",
    Feature.high: "high_enabled",
    Feature.fast: "fast_change_enabled",
    Feature.stale: "stale_enabled",
    Feature.recovery: "notify_recovery",
    Feature.desktop: "desktop_enabled",
}


class SnoozeTarget(str, Enum):
    all = "all"
    urgent_low = "urgent_low"
    low = "low"
    high = "high"
    falling_fast = "falling_fast"
    rising_fast = "rising_fast"
    stale = "stale"


def _on(value: bool) -> str:
    return "[green]on[/green]" if value else "[dim]off[/dim]"


def _repeat(kind: AlarmKind) -> str:
    minutes = int(alarm_engine.REPEAT[kind].total_seconds() // 60)
    return f"every {minutes // 60} h" if minutes % 60 == 0 else f"every {minutes} min"


@app.command()
def show():
    """Show the alarm settings, snoozes and active alarms"""
    settings = get_settings()
    config = settings.alarms
    unit = settings.metrics.glucose_unit

    def value(mg_dl: int) -> str:
        return f"{format_value(mg_dl, unit)} {unit.label}"

    rows = [
        ("Urgent low", f"≤ {value(config.urgent_low_mg_dl)}", "[green]always on[/green]", _repeat(AlarmKind.urgent_low)),
        ("Low", f"≤ {value(config.low_mg_dl)}", _on(config.low_enabled), _repeat(AlarmKind.low)),
        ("High", f"≥ {value(config.high_mg_dl)}", _on(config.high_enabled), _repeat(AlarmKind.high)),
        ("Fast change", "↓↓ or ↑↑", _on(config.fast_change_enabled), _repeat(AlarmKind.falling_fast)),
        ("No data", f"{config.stale_minutes} min", _on(config.stale_enabled), _repeat(AlarmKind.stale)),
    ]
    table = Table(box=box.SIMPLE, show_header=True)
    for column in ("Alarm", "Threshold", "Status", "Repeats"):
        table.add_column(column)
    for row in rows:
        table.add_row(*row)
    print(table)
    print(f"Recovery notifications: {_on(config.notify_recovery)}")

    desktop = _on(config.desktop_enabled)
    if config.desktop_enabled and sys.platform.startswith("linux") and not shutil.which("notify-send"):
        desktop += " [red](notify-send not found)[/red]"
    print(f"Desktop notifications:  {desktop}")
    print(f"Command:                {config.command or '[dim]none[/dim]'}")

    snoozes = alarm_engine.read_snoozes()
    for target, until in sorted(snoozes.items()):
        print(f"Snoozed:                {target} until {until.astimezone():%H:%M}")

    state = read_watch_state()
    if state is None or not state.is_alive:
        print("[yellow]The watcher is not running: no alarm can fire.[/yellow]")
    elif state.active_alarms:
        print(f"Active alarms:          [red]{', '.join(state.active_alarms)}[/red]")
    print(f"\n[dim]{DISCLAIMER}[/dim]")


def _check_order(config: Alarms) -> None:
    if not config.urgent_low_mg_dl < config.low_mg_dl < config.high_mg_dl:
        raise typer.BadParameter("Thresholds must keep urgent low < low < high.")


@app.command("set")
def set_threshold(
    threshold: Annotated[Threshold, typer.Argument(help="Which threshold to change")],
    value: Annotated[
        str, typer.Argument(help="Glucose value in your unit, or minutes for stale")
    ],
):
    """Set a threshold, e.g. `set low 3.9` or `set stale 20`"""
    settings = get_settings()
    unit = settings.metrics.glucose_unit
    config = settings.alarms

    if threshold == Threshold.stale:
        try:
            minutes = int(value)
        except ValueError:
            raise typer.BadParameter("stale takes a number of minutes, e.g. 20")
        if not 10 <= minutes <= 240:
            raise typer.BadParameter("stale must be between 10 and 240 minutes")
        update_settings("alarms", "stale_minutes", minutes)
        return

    try:
        number = float(value)
    except ValueError:
        raise typer.BadParameter(f"{value!r} is not a number")
    mg_dl = parse_glucose(number, unit, "The threshold")
    field_name = {
        Threshold.urgent_low: "urgent_low_mg_dl",
        Threshold.low: "low_mg_dl",
        Threshold.high: "high_mg_dl",
    }[threshold]
    setattr(config, field_name, mg_dl)
    _check_order(config)
    update_settings("alarms", field_name, mg_dl)


def _set_feature(feature: Feature, enabled: bool) -> None:
    update_settings("alarms", _FEATURE_FIELDS[feature], enabled)


@app.command()
def enable(feature: Feature):
    """Turn an alarm, the recovery notifications or desktop notifications on"""
    _set_feature(feature, True)


@app.command()
def disable(feature: Feature):
    """Turn an alarm, the recovery notifications or desktop notifications off"""
    _set_feature(feature, False)


@app.command()
def command(
    line: Annotated[
        Optional[str],
        typer.Argument(help="Shell command run for each notification"),
    ] = None,
    reset: Annotated[bool, typer.Option(help="Remove the command")] = False,
):
    """Run a command for each notification (details in DEXTERM_* variables)

    For example: `dexterm alarm command 'curl -d "$DEXTERM_TITLE: $DEXTERM_MESSAGE" ntfy.sh/my-topic'`
    """
    if reset == (line is not None):
        raise typer.BadParameter("Give either a command or --reset.")
    update_settings("alarms", "command", None if reset else line)


@app.command()
def snooze(
    target: Annotated[SnoozeTarget, typer.Argument(help="Alarm to snooze, or all")] = SnoozeTarget.all,
    duration: Annotated[str, typer.Argument(help="For how long, e.g. 30m, 2h")] = "30m",
):
    """Silence an alarm for a while (urgent low: 30 minutes at most)"""
    try:
        delta = parse_duration(duration)
    except ValueError as error:
        raise typer.BadParameter(str(error))
    until = alarm_engine.snooze(target.value, delta)
    print(f"{target.value} snoozed until {until.astimezone():%H:%M}")
    if target in (SnoozeTarget.all, SnoozeTarget.urgent_low) and delta > alarm_engine.MAX_URGENT_LOW_SNOOZE:
        print("[yellow]The urgent low alarm is snoozed for 30 minutes only.[/yellow]")


@app.command()
def unsnooze():
    """Remove every snooze"""
    alarm_engine.clear_snoozes()


@app.command()
def test():
    """Send a test notification through every enabled channel"""
    settings = get_settings()
    with open_history() as db:
        reading = latest_reading(db)

    if not settings.alarms.desktop_enabled and not settings.alarms.command:
        print("[red]Error:[/red] no channel enabled (desktop is off and there is no command).")
        raise typer.Exit(code=1)

    results = notify.send(
        [Notification(AlarmKind.low, Event.test, reading)],
        settings.alarms,
        settings.metrics.glucose_unit,
    )
    failed = False
    for result in results:
        if result.ok:
            print(f"[green]✓[/green] {result.channel}")
        else:
            failed = True
            print(f"[red]✗[/red] {result.channel}: {result.detail}")
    if failed:
        raise typer.Exit(code=1)

