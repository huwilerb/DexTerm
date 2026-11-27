import typer
from pydexcom.errors import DexcomError
from rich import print
from typing_extensions import Annotated

from dexterm.core.data import read_glucose_data, update_glucose_data
from dexterm.core.settings import get_settings


app = typer.Typer()


@app.command()
def status():
    """Display the status of the data fetching process"""
    data = read_glucose_data()
    typer.echo(data)


@app.command()
def current():
    """Display the current CGM value"""
    data = read_glucose_data()
    typer.echo(data)


@app.command()
def update(
    print_result: Annotated[
        bool, typer.Option(help="Print the results once finished")
    ] = False,
    password: Annotated[
        str, typer.Option(help="Password to use for this call only (not saved)")
    ] = "",
):
    """Update the CGM value to cache"""
    settings = get_settings()

    try:
        data = update_glucose_data(settings, password=password or None)
    except (ValueError, FileNotFoundError, DexcomError) as error:
        print(f"[red]Error:[/red] {error}")
        raise typer.Exit(code=1)

    if print_result:
        typer.echo(data)
