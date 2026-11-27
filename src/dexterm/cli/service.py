import sys
from typing import Annotated

import typer
from rich import print

from dexterm.core import service
from dexterm.core.data import resolve_credentials
from dexterm.core.settings import get_settings

app = typer.Typer(help="Run the glucose watcher in the background (systemd)")


def _require_systemd() -> None:
    if not sys.platform.startswith("linux"):
        print("[red]Error:[/red] the background service needs systemd (Linux).")
        print("Run `dexterm glucose watch` in a terminal (or tmux) instead.")
        raise typer.Exit(code=1)


def _warn_if_credentials_incomplete() -> None:
    try:
        missing = resolve_credentials(get_settings()).missing_fields
    except FileNotFoundError as error:
        missing = [str(error)]
    if missing:
        print(
            "[yellow]Warning:[/yellow] the service can't ask for a password and "
            "doesn't see your shell variables. Missing: " + ", ".join(missing)
        )
        print("Configure them with `dexterm settings envfile <file>` (see `settings show`).")


@app.command()
def install(
    force: Annotated[
        bool, typer.Option(help="Overwrite an existing unit file")
    ] = False,
):
    """Write the systemd user unit for `dexterm glucose watch`"""
    _require_systemd()
    path = service.unit_path()
    if path.exists() and not force:
        print(f"[red]Error:[/red] {path} already exists (use --force to overwrite).")
        raise typer.Exit(code=1)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(service.render_unit())
    print(f"Wrote {path}")
    _warn_if_credentials_incomplete()
    print("\nStart it now and at every login with:")
    print("  systemctl --user daemon-reload")
    print(f"  systemctl --user enable --now {service.UNIT_NAME}")
    print(f"\nLogs: journalctl --user -u {service.UNIT_NAME} -f")


@app.command()
def uninstall():
    """Remove the systemd user unit"""
    _require_systemd()
    path = service.unit_path()
    if not path.exists():
        print(f"Nothing to remove: {path} doesn't exist.")
        return
    if service.is_enabled():
        print("[red]Error:[/red] the service is still enabled. Stop and disable it first:")
        print(f"  systemctl --user disable --now {service.UNIT_NAME}")
        raise typer.Exit(code=1)

    path.unlink()
    print(f"Removed {path}")
    print("Then run: systemctl --user daemon-reload")
