import datetime
import json
from typing import Annotated

import typer
from pydexcom.errors import DexcomError
from rich import print

from dexterm.core.data import (
    format_reading,
    is_stale,
    parse_timestamp,
    read_glucose_data,
    update_glucose_data,
)
from dexterm.core.settings import get_settings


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


@app.command()
def status():
    """Display how fresh the cached glucose data is"""
    data = _read_cache_or_exit()
    reading_time = parse_timestamp(data["DT"])
    fetch_time = parse_timestamp(data["WT"])
    now = datetime.datetime.now().astimezone()

    print(f"Last reading: {reading_time:%Y-%m-%d %H:%M} ({_format_age(now - reading_time)})")
    print(f"Last update:  {fetch_time:%Y-%m-%d %H:%M} ({_format_age(now - fetch_time)})")
    if is_stale(data, now):
        print("Status:       [red]stale[/red]")
    else:
        print("Status:       [green]up to date[/green]")


@app.command()
def current(
    as_json: Annotated[
        bool, typer.Option("--json", help="Print the raw cached data as JSON")
    ] = False,
):
    """Display the current CGM value"""
    data = _read_cache_or_exit()
    if as_json:
        typer.echo(json.dumps(data, ensure_ascii=False))
    else:
        typer.echo(format_reading(data))


@app.command()
def update(
    print_result: Annotated[
        bool, typer.Option(help="Print the results once finished")
    ] = False,
    ask_password: Annotated[
        bool,
        typer.Option(
            "--ask-password",
            help="Prompt for the password (hidden) instead of using the settings",
        ),
    ] = False,
):
    """Update the CGM value to cache"""
    settings = get_settings()
    password = typer.prompt("Password", hide_input=True) if ask_password else None

    try:
        data = update_glucose_data(settings, password=password)
    except (ValueError, FileNotFoundError, DexcomError) as error:
        print(f"[red]Error:[/red] {error}")
        raise typer.Exit(code=1)

    if print_result:
        typer.echo(format_reading(data))
