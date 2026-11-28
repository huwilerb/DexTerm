import datetime
import json
import subprocess
import sys
from unittest import mock

import pytest
from typer.testing import CliRunner

from dexterm.cli.main import app
from dexterm.core import data as core_data
from dexterm.core import settings as core_settings
from dexterm.core.dexcom_client import UserRegion
from dexterm.core.settings import get_settings, update_settings

from .test_data import make_reading

runner = CliRunner()


def invoke(*args, **kwargs):
    return runner.invoke(app, list(args), **kwargs)


def test_reset_declined_keeps_settings():
    update_settings("credentials", "client_username", "alice")

    result = invoke("settings", "reset", input="n\n")

    assert result.exit_code != 0
    assert core_settings.SETTINGS_FILE_PATH.exists()
    assert get_settings().credentials.client_username == "alice"


def test_reset_confirmed_removes_settings():
    update_settings("credentials", "client_username", "alice")

    result = invoke("settings", "reset", input="y\n")

    assert result.exit_code == 0
    assert not core_settings.SETTINGS_FILE_PATH.exists()


def test_set_and_reset_username():
    assert invoke("settings", "username", "alice").exit_code == 0
    assert get_settings().credentials.client_username == "alice"

    assert invoke("settings", "username", "--reset").exit_code == 0
    assert get_settings().credentials.client_username is None


@pytest.mark.parametrize("command", ["username", "envfile", "glucose-unit", "user-region"])
def test_command_without_value_changes_nothing(command):
    update_settings("credentials", "client_username", "alice")
    before = core_settings.SETTINGS_FILE_PATH.read_text()

    result = invoke("settings", command)

    assert result.exit_code != 0
    assert core_settings.SETTINGS_FILE_PATH.read_text() == before


def test_value_and_reset_together_is_refused():
    result = invoke("settings", "username", "alice", "--reset")
    assert result.exit_code != 0
    assert not core_settings.SETTINGS_FILE_PATH.exists()


def test_show_survives_missing_envfile(tmp_path):
    update_settings("credentials", "envfile_path", str(tmp_path / "gone.env"))

    result = invoke("settings", "show")

    assert result.exit_code == 0
    assert "Env file exists=False" in result.output


def test_verbose_user_region_message():
    result = invoke("--verbose", "settings", "user-region", "ous")
    assert "Updated user_region" in result.output


def test_update_without_credentials_fails_cleanly():
    result = invoke("glucose", "update")

    assert result.exit_code == 1
    assert "Missing credentials" in result.output
    assert "Traceback" not in result.output


def test_update_with_password_prompt(envfile):
    update_settings("credentials", "envfile_path", str(envfile))
    update_settings("credentials", "user_region", UserRegion.OUS)

    with mock.patch("dexterm.core.dexcom_client.Dexcom") as dexcom:
        dexcom.return_value.get_glucose_readings.return_value = [make_reading()]
        result = invoke(
            "glucose", "update", "--ask-password", "--print-result", input="override\n"
        )

    assert result.exit_code == 0, result.output
    assert dexcom.call_args.kwargs["username"] == "bob"
    assert dexcom.call_args.kwargs["password"] == "override"
    assert "120 mg/dL →" in result.output
    # Neither the override nor the env file password is persisted
    content = core_settings.SETTINGS_FILE_PATH.read_text()
    assert "override" not in content
    assert "secret123" not in content


def test_update_when_api_returns_nothing(envfile):
    update_settings("credentials", "envfile_path", str(envfile))
    update_settings("credentials", "user_region", UserRegion.US)

    with mock.patch("dexterm.core.dexcom_client.Dexcom") as dexcom:
        dexcom.return_value.get_glucose_readings.return_value = []
        result = invoke("glucose", "update")

    assert result.exit_code == 1
    assert "didn't return any data" in result.output


def test_python_dash_m_runs_the_cli():
    result = subprocess.run(
        [sys.executable, "-m", "dexterm", "--help"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "glucose" in result.stdout


def test_update_uses_environment_variables(monkeypatch):
    monkeypatch.setenv(core_settings.ENV_USERNAME_KEY, "carol")
    monkeypatch.setenv(core_settings.ENV_PASSWORD_KEY, "from-env")
    update_settings("credentials", "user_region", UserRegion.US)

    with mock.patch("dexterm.core.dexcom_client.Dexcom") as dexcom:
        dexcom.return_value.get_glucose_readings.return_value = [make_reading()]
        result = invoke("glucose", "update")

    assert result.exit_code == 0, result.output
    assert dexcom.call_args.kwargs["username"] == "carol"
    assert dexcom.call_args.kwargs["password"] == "from-env"


def write_cache(minutes_ago, unit="mmol_l", value=6.7):
    now = datetime.datetime.now().astimezone()
    core_data.write_glucose_data(
        {
            "DT": now - datetime.timedelta(minutes=minutes_ago),
            "WT": now,
            "Unit": unit,
            "Value": value,
            "Trend": 4,
            "Trend_arrow": "→",
        }
    )


@pytest.mark.parametrize("command", ["current", "status"])
def test_read_commands_without_cache(command):
    result = invoke("glucose", command)
    assert result.exit_code == 1
    assert "glucose update" in result.output


def test_current_human_and_json():
    write_cache(minutes_ago=3)

    human = invoke("glucose", "current")
    assert human.exit_code == 0
    assert human.output.strip() == "6.7 mmol/L →"

    raw = invoke("glucose", "current", "--json")
    assert raw.exit_code == 0
    assert json.loads(raw.output)["Value"] == 6.7


@pytest.mark.parametrize("minutes_ago, expected", [(3, "up to date"), (45, "stale")])
def test_status_reports_freshness(minutes_ago, expected):
    write_cache(minutes_ago=minutes_ago)

    result = invoke("glucose", "status")

    assert result.exit_code == 0
    assert expected in result.output
    assert f"{minutes_ago} min ago" in result.output


def test_target_range_in_user_unit():
    update_settings("metrics", "glucose_unit", core_settings.GlucoseUnit.mmol_l)

    result = invoke("settings", "target-range", "3.9", "8")
    assert result.exit_code == 0
    assert "Target range set to 3.9-8.0 mmol/L" in result.output
    metrics = get_settings().metrics
    assert (metrics.target_low_mg_dl, metrics.target_high_mg_dl) == (70, 144)
    # shown back in the user unit, not in mg/dL
    assert "Target range='3.9-8.0 mmol/L'" in invoke("settings", "show").output

    assert invoke("settings", "target-range", "--reset").exit_code == 0
    metrics = get_settings().metrics
    assert (metrics.target_low_mg_dl, metrics.target_high_mg_dl) == (70, 180)


@pytest.mark.parametrize(
    "args", [["180", "70"], ["70"], ["10", "180"], ["70", "500"], ["70", "180", "--reset"]]
)
def test_target_range_validation(args):
    assert invoke("settings", "target-range", *args).exit_code == 2
