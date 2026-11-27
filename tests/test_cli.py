import subprocess
import sys
from unittest import mock

import pytest
from typer.testing import CliRunner

from dexterm.cli.main import app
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
    result = invoke("settings", "--verbose", "user-region", "ous")
    assert "Updated user_region" in result.output


def test_update_without_credentials_fails_cleanly():
    result = invoke("glucose", "update")

    assert result.exit_code == 1
    assert "Missing credentials" in result.output
    assert "Traceback" not in result.output


def test_update_with_password_override(envfile):
    update_settings("credentials", "envfile_path", str(envfile))
    update_settings("credentials", "user_region", UserRegion.OUS)

    with mock.patch("dexterm.core.dexcom_client.Dexcom") as dexcom:
        dexcom.return_value.get_current_glucose_reading.return_value = make_reading()
        result = invoke("glucose", "update", "--password", "override", "--print-result")

    assert result.exit_code == 0, result.output
    assert dexcom.call_args.kwargs["username"] == "bob"
    assert dexcom.call_args.kwargs["password"] == "override"
    assert "'Value': 120" in result.output
    # Neither the override nor the env file password is persisted
    content = core_settings.SETTINGS_FILE_PATH.read_text()
    assert "override" not in content
    assert "secret123" not in content


def test_update_when_api_returns_nothing(envfile):
    update_settings("credentials", "envfile_path", str(envfile))
    update_settings("credentials", "user_region", UserRegion.US)

    with mock.patch("dexterm.core.dexcom_client.Dexcom") as dexcom:
        dexcom.return_value.get_current_glucose_reading.return_value = None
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
