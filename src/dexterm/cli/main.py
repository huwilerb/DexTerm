import typer

from dexterm.cli import alarm
from dexterm.cli import glucose
from dexterm.cli import service
from dexterm.cli import settings


help_message = "A CLI tool to keep track of your blood sugar level"

app = typer.Typer(help=help_message)

app.add_typer(glucose.app, name="glucose")
app.add_typer(settings.app, name="settings")
app.add_typer(service.app, name="service")
app.add_typer(alarm.app, name="alarm")


@app.callback()
def main(
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Verbose output"),
):
    settings.state["verbose"] = verbose


@app.command()
def tui():
    """Open the terminal dashboard (reads local data, kept fed by `glucose watch`)"""
    # Imported here so the other commands don't pay for loading Textual
    from dexterm.tui.app import DexTermApp

    DexTermApp().run()


if __name__ == "__main__":
    app()
