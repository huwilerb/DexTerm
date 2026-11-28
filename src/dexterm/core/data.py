import datetime
import json
from typing import List, Optional, Tuple

from dexterm.utils.files import atomic_write_json
from dexterm.core.config import CLIENT_UPDATE_INTERVAL_MINUTES, GLUCOSE_FILE_PATH
from dexterm.core.dexcom_client import DexcomClient
from dexterm.core.history import add_readings, open_history
from dexterm.core.settings import (
    Credentials,
    Metrics,
    GlucoseUnit,
    Settings,
)
from pydexcom import GlucoseReading
from pydexcom.const import MAX_MINUTES


def serialize_datetime(obj):
    if isinstance(obj, datetime.datetime):
        return obj.isoformat()
    raise TypeError("Type not serializable")


def read_glucose_data() -> Optional[dict]:
    """Read the cached glucose file"""

    if GLUCOSE_FILE_PATH.exists():
        with GLUCOSE_FILE_PATH.open("r", encoding="utf-8") as file:
            return json.load(file)

    return None


def parse_timestamp(value: str) -> datetime.datetime:
    """Parse a cached ISO timestamp; naive values are assumed to be local time."""
    parsed = datetime.datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed


def reading_age(
    data: dict, now: Optional[datetime.datetime] = None
) -> datetime.timedelta:
    """Age of the cached reading (time since Dexcom recorded it)."""
    now = now or datetime.datetime.now().astimezone()
    return now - parse_timestamp(data["DT"])


def is_stale(data: dict, now: Optional[datetime.datetime] = None) -> bool:
    """A reading is stale once two update intervals were missed."""
    limit = datetime.timedelta(minutes=2 * CLIENT_UPDATE_INTERVAL_MINUTES)
    return reading_age(data, now) > limit


def format_reading(data: dict) -> str:
    """One-line human readable reading, e.g. `6.7 mmol/L →`."""
    unit = GlucoseUnit(data["Unit"]).label
    return f"{data['Value']} {unit} {data['Trend_arrow']}"


def transform_reading_data(metrics: Metrics, data: GlucoseReading) -> dict:
    """Transform the reading with specific metrics"""
    results = {}

    results["DT"] = data.datetime
    results["WT"] = datetime.datetime.now().astimezone()
    results["Unit"] = metrics.glucose_unit

    if metrics.glucose_unit == GlucoseUnit.mg_dl:
        results["Value"] = data.mg_dl
    elif metrics.glucose_unit == GlucoseUnit.mmol_l:
        results["Value"] = data.mmol_l

    results["Trend"] = data.trend
    results["Trend_arrow"] = data.trend_arrow

    return results


def fetch_readings(
    credentials: Credentials, minutes: int = MAX_MINUTES
) -> List[GlucoseReading]:
    """Fetch the readings of the last `minutes` from the API, oldest first"""
    readings = DexcomClient(credentials).fetch_readings(minutes)
    if not readings:
        msg = "The API didn't return any data (no reading in the last 24 hours)"
        raise ValueError(msg)
    return readings


def resolve_credentials(
    settings: Settings, password: Optional[str] = None
) -> Credentials:
    """Credentials to use for API calls.

    `password` overrides the configured one for this call only (never saved).
    """
    credentials = settings.credentials.resolved()
    if password:
        credentials.client_password = password
    return credentials


def update_glucose_data(
    settings: Settings, password: Optional[str] = None
) -> Tuple[dict, int]:
    """Store the last 24 hours in the history and cache the latest reading.

    Returns the cached data and how many readings were new to the history.
    """
    credentials = resolve_credentials(settings, password)
    readings = fetch_readings(credentials)

    with open_history() as db:
        new_count = add_readings(db, readings)

    formated_data = transform_reading_data(settings.metrics, readings[-1])
    write_glucose_data(formated_data)

    return formated_data, new_count


def write_glucose_data(data: dict) -> None:
    """Write the glucose data to file (atomically: readers never see half a file)"""
    atomic_write_json(GLUCOSE_FILE_PATH, data, default=serialize_datetime)
