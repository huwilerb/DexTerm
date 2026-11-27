import datetime
import json
import logging
import signal
from typing import Annotated, Optional

import typer
from pydexcom.errors import DexcomError
from rich import print

from dexterm.core.config import WATCH_FATAL_EXIT_CODE
from dexterm.core.data import (
    format_reading,
    is_stale,
    parse_timestamp,
    read_glucose_data,
    resolve_credentials,
    update_glucose_data,
)
from dexterm.core.poller import FatalPollError, Poller
from dexterm.core.settings import get_settings
from dexterm.core.state import active_watcher, read_watch_state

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
    ask_password: AskPassword = False,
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

    poller = Poller(credentials, settings.metrics)
    try:
        poller.run()
    except KeyboardInterrupt:
        print("Watcher stopped.")
    except FatalPollError as error:
        print(f"[red]Error:[/red] {error}")
        raise typer.Exit(code=WATCH_FATAL_EXIT_CODE)
    finally:
        signal.signal(signal.SIGTERM, previous_handler)
