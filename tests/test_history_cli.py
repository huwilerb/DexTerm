import csv
import datetime
import io
import json

import pytest

from dexterm.core import history
from dexterm.core.dexcom_client import GlucoseUnit
from dexterm.core.settings import update_settings

from .test_cli import invoke
from .test_poller import reading_at

NOW = datetime.datetime.now().astimezone().replace(second=0, microsecond=0)


@pytest.fixture
def stored():
    """One hour of readings ending 10 minutes ago, plus one 3 days ago."""
    values = [60, 100, 120, 150, 190, 210, 140, 130, 110, 100, 95, 90, 85]
    readings = [
        reading_at(NOW - datetime.timedelta(minutes=10 + 5 * i), mg_dl=value)
        for i, value in enumerate(reversed(values))
    ]
    readings.append(reading_at(NOW - datetime.timedelta(days=3), mg_dl=300))
    with history.open_history() as db:
        history.add_readings(db, readings)
    return values


def test_history_table(stored):
    result = invoke("glucose", "history", "--since", "2h")

    assert result.exit_code == 0, result.output
    assert "Glucose history" in result.output
    assert "190" in result.output
    assert "300" not in result.output


def test_history_in_mmol(stored):
    update_settings("metrics", "glucose_unit", GlucoseUnit.mmol_l)
    result = invoke("glucose", "history", "--since", "2h")
    assert "mmol/L" in result.output
    assert "10.5" in result.output  # 190 mg/dL


def test_history_json(stored):
    result = invoke("glucose", "history", "--since", "7d", "--format", "json")

    rows = json.loads(result.output)
    assert len(rows) == len(stored) + 1
    assert rows[0]["mg_dl"] == 300
    assert set(rows[0]) == {"timestamp", "mg_dl", "mmol_l", "trend"}


def test_history_csv(stored):
    result = invoke("glucose", "history", "--since", "2h", "--format", "csv")

    rows = list(csv.DictReader(io.StringIO(result.output)))
    assert [int(row["mg_dl"]) for row in rows] == stored


def test_history_from_to(stored):
    start = (NOW - datetime.timedelta(days=4)).strftime("%Y-%m-%d %H:%M")
    end = (NOW - datetime.timedelta(days=2)).strftime("%Y-%m-%d %H:%M")
    result = invoke("glucose", "history", "--from", start, "--to", end, "--format", "json")

    assert [row["mg_dl"] for row in json.loads(result.output)] == [300]


def test_history_empty():
    result = invoke("glucose", "history")
    assert result.exit_code == 0
    assert "No readings" in result.output
    assert json.loads(invoke("glucose", "history", "--format", "json").output) == []


@pytest.mark.parametrize(
    "args",
    [["--since", "3y"], ["--since", "1h", "--from", "2026-01-01"]],
)
def test_history_invalid_period(args):
    result = invoke("glucose", "history", *args)
    assert result.exit_code == 2


def test_stats_text(stored):
    result = invoke("glucose", "stats", "--since", "80m")

    assert result.exit_code == 0, result.output
    assert f"{len(stored)} of" in result.output
    assert "In range 70–180: " in result.output
    assert "Below 70:" in result.output


def test_stats_json(stored):
    result = json.loads(invoke("glucose", "stats", "--since", "80m", "--json").output)

    assert result["count"] == len(stored)
    assert result["min_mg_dl"] == 60
    assert result["max_mg_dl"] == 210
    assert result["below_range"] == round(1 / len(stored), 3)
    assert result["above_range"] == round(2 / len(stored), 3)


def test_stats_empty():
    assert "No readings" in invoke("glucose", "stats").output
    assert json.loads(invoke("glucose", "stats", "--json").output) is None


def test_update_stores_the_last_24_hours(envfile):
    from unittest import mock

    from dexterm.core.dexcom_client import UserRegion

    update_settings("credentials", "envfile_path", str(envfile))
    update_settings("credentials", "user_region", UserRegion.OUS)
    readings = [reading_at(NOW - datetime.timedelta(minutes=5 * i)) for i in range(4)]

    with mock.patch("dexterm.core.dexcom_client.Dexcom") as dexcom:
        dexcom.return_value.get_glucose_readings.return_value = readings
        first = invoke("glucose", "update", "--print-result")
        second = invoke("glucose", "update", "--print-result")

    assert dexcom.return_value.get_glucose_readings.call_args.kwargs == {
        "minutes": 1440,
        "max_count": 288,
    }
    assert "(4 new readings in history)" in first.output
    assert "(0 new readings in history)" in second.output
    rows = json.loads(invoke("glucose", "history", "--format", "json").output)
    assert len(rows) == 4


def test_plot(stored):
    result = invoke("glucose", "plot", "--since", "2h", "--width", "70", "--height", "14")

    assert result.exit_code == 0, result.output
    assert "Glucose (mg/dL)" in result.output
    assert "\x1b[" not in result.output  # not a terminal: no colors


def test_plot_without_readings():
    result = invoke("glucose", "plot")
    assert result.exit_code == 0
    assert "No readings" in result.output


def test_plot_rejects_tiny_sizes():
    assert invoke("glucose", "plot", "--width", "5").exit_code == 2


def test_current_with_sparkline(stored):
    from .test_cli import write_cache

    write_cache(minutes_ago=10)

    text = invoke("glucose", "current", "--spark").output.strip()
    value, spark = text.split(" → ")
    assert value == "6.7 mmol/L"
    assert len(spark.rstrip()) <= 24 and spark.strip()

    data = json.loads(invoke("glucose", "current", "--spark", "--json").output)
    assert len(data["Sparkline"]) == 24


@pytest.fixture
def two_weeks():
    """14 days of readings every 5 minutes, ending 10 minutes ago."""
    readings = [
        reading_at(NOW - datetime.timedelta(minutes=10 + 5 * i), mg_dl=100 + (i % 40))
        for i in range(14 * 288)
    ]
    with history.open_history() as db:
        history.add_readings(db, readings)


def test_profile_chart(two_weeks):
    result = invoke("glucose", "profile", "--width", "80", "--height", "16")

    assert result.exit_code == 0, result.output
    assert "Daily profile" in result.output
    assert "median" in result.output
    assert "may not represent" not in result.output


def test_profile_warns_on_short_periods(two_weeks):
    assert "may not represent" in invoke("glucose", "profile", "--since", "3d").output


def test_profile_table(two_weeks):
    result = invoke("glucose", "profile", "--format", "table")
    assert result.exit_code == 0
    assert "Median" in result.output
    assert "23:00" in result.output


def test_profile_json_and_csv(two_weeks):
    data = json.loads(invoke("glucose", "profile", "--format", "json").output)
    assert data["bin_minutes"] == 60
    assert len(data["bins"]) == 24
    assert data["bins"][0]["time"] == "00:00"
    assert data["bins"][0]["count"] > 0
    assert data["coverage"] > 0.9

    rows = list(csv.DictReader(io.StringIO(invoke("glucose", "profile", "--format", "csv").output)))
    assert len(rows) == 24
    assert rows[12]["p50_mg_dl"]


def test_profile_without_readings():
    assert "No readings" in invoke("glucose", "profile").output
