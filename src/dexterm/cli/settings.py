from pathlib import Path
import typer
from typing import Annotated, Any, Optional
from rich import print

from dexterm.core.settings import get_settings, update_settings
from dexterm.core.config import SETTINGS_FILE_PATH
from dexterm.core.dexcom_client import GlucoseUnit, UserRegion
from dexterm.core.config import TARGET_HIGH_MG_DL, TARGET_LOW_MG_DL
from dexterm.core.units import MAX_MG_DL, MIN_MG_DL, format_value, from_unit

app = typer.Typer()
state = {"verbose": False}


def _pick_value(value: Any, reset: bool, default: Any = None) -> Any:
    """Return the value to store, refusing to silently erase a setting."""
    if reset:
        if value is not None:
            raise typer.BadParameter("Give either a value or --reset, not both.")
        return default
    if value is None:
        raise typer.BadParameter(
            "Missing value. Pass a value, or --reset to restore the default."
        )
    return value


@app.command()
def show():
    """Display the current settings"""
    settings = get_settings()
    print(settings)


@app.command()
def reset():
    """Reset the settings to default"""
    reset = typer.confirm("Are you sure you want to reset user settings ?")

    if not reset:
        raise typer.Abort()

    Path(SETTINGS_FILE_PATH).unlink(missing_ok=True)

    if state["verbose"]:
        print(f"""
        Removed settings file: {SETTINGS_FILE_PATH}
        Default will be used""")


@app.command()
def username(
    username: Annotated[Optional[str], typer.Argument()] = None,
    reset: Annotated[bool, typer.Option()] = False,
):
    """Update the client username. --reset to factory reset"""
    _username = _pick_value(username, reset)

    old_value, new_value = update_settings(
        "credentials",
        "client_username",
        _username,
    )

    if state["verbose"]:
        print(f"Update username from {old_value} to {new_value}")


@app.command()
def envfile(
    envfile: Annotated[
        Optional[Path],
        typer.Argument(
            help="Path to a env file containing credentials",
            exists=True,
            file_okay=True,
            dir_okay=False,
            readable=True,
            resolve_path=True,
        ),
    ] = None,
    reset: Annotated[bool, typer.Option()] = False,
):
    """Update the envfile. --reset to factory reset"""
    _envfile = _pick_value(envfile, reset)
    if _envfile is not None:
        _envfile = str(_envfile)

    old_value, new_value = update_settings(
        "credentials",
        "envfile_path",
        _envfile,
    )

    if state["verbose"]:
        print(f"Updated envfile from '{old_value}' to '{new_value}'")


@app.command()
def glucose_unit(
    glucose_unit: Annotated[
        Optional[GlucoseUnit],
        typer.Argument(help="Unit for the glucose reading."),
    ] = None,
    reset: Annotated[bool, typer.Option()] = False,
):
    """Update the glucose unit. --reset to factory reset"""
    _glucose_unit = _pick_value(glucose_unit, reset, default=GlucoseUnit.mg_dl)

    old_value, new_value = update_settings(
        "metrics",
        "glucose_unit",
        _glucose_unit,
    )

    if state["verbose"]:
        print(f"Updated glucose_unit from {old_value} to {new_value}")


@app.command()
def user_region(
    user_region: Annotated[
        Optional[UserRegion],
        typer.Argument(help="Region of the user for Dexcom API"),
    ] = None,
    reset: Annotated[bool, typer.Option()] = False,
):
    """Update the user region. --reset to factory reset"""
    _user_region = _pick_value(user_region, reset)

    old_value, new_value = update_settings(
        "credentials",
        "user_region",
        _user_region,
    )

    if state["verbose"]:
        print(f"Updated user_region from {old_value} to {new_value}")


def parse_glucose(value: float, unit: GlucoseUnit, name: str) -> int:
    """A value typed in the user unit, checked and converted to mg/dL."""
    mg_dl = from_unit(value, unit)
    if not MIN_MG_DL <= mg_dl <= MAX_MG_DL:
        low, high = format_value(MIN_MG_DL, unit), format_value(MAX_MG_DL, unit)
        raise typer.BadParameter(f"{name} must be between {low} and {high} {unit.label}")
    return mg_dl


@app.command()
def target_range(
    low: Annotated[
        Optional[float], typer.Argument(help="Lower bound, in your glucose unit")
    ] = None,
    high: Annotated[
        Optional[float], typer.Argument(help="Upper bound, in your glucose unit")
    ] = None,
    reset: Annotated[bool, typer.Option()] = False,
):
    """Set the target range used by stats and charts. --reset for 70-180 mg/dL"""
    settings = get_settings()
    unit = settings.metrics.glucose_unit

    if reset:
        if low is not None or high is not None:
            raise typer.BadParameter("Give either a range or --reset, not both.")
        low_mg_dl, high_mg_dl = TARGET_LOW_MG_DL, TARGET_HIGH_MG_DL
    else:
        if low is None or high is None:
            raise typer.BadParameter(
                "Give both bounds (e.g. `3.9 10` or `70 180`), or --reset."
            )
        low_mg_dl = parse_glucose(low, unit, "The lower bound")
        high_mg_dl = parse_glucose(high, unit, "The upper bound")
        if low_mg_dl >= high_mg_dl:
            raise typer.BadParameter("The lower bound must be below the upper bound.")

    update_settings("metrics", "target_low_mg_dl", low_mg_dl)
    update_settings("metrics", "target_high_mg_dl", high_mg_dl)

    # Always confirm: the stored value is in mg/dL and may be rounded
    print(
        f"Target range set to {format_value(low_mg_dl, unit)}-"
        f"{format_value(high_mg_dl, unit)} {unit.label}"
    )
