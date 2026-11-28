import datetime
import os
from unittest import mock

import pytest

from dexterm.core import alarms as alarm_engine
from dexterm.core.dexcom_client import GlucoseUnit, UserRegion
from dexterm.core.poller import FatalPollError, Poller
from dexterm.core.settings import get_settings, update_settings
from dexterm.core.state import WatchState, write_watch_state

from .test_cli import invoke


def test_set_thresholds_in_user_unit():
    update_settings("metrics", "glucose_unit", GlucoseUnit.mmol_l)

    assert invoke("alarm", "set", "low", "4.2").exit_code == 0
    assert invoke("alarm", "set", "high", "12").exit_code == 0
    assert invoke("alarm", "set", "stale", "30").exit_code == 0

    config = get_settings().alarms
    assert (config.low_mg_dl, config.high_mg_dl, config.stale_minutes) == (76, 216, 30)


@pytest.mark.parametrize(
    "args",
    [
        ["low", "40"],  # below urgent low (55)
        ["urgent-low", "80"],  # above low (70)
        ["high", "60"],
        ["low", "abc"],
        ["stale", "5"],
        ["high", "600"],
    ],
)
def test_invalid_thresholds(args):
    before = get_settings().alarms
    assert invoke("alarm", "set", *args).exit_code == 2
    assert get_settings().alarms == before


def test_enable_disable():
    assert invoke("alarm", "enable", "fast").exit_code == 0
    assert invoke("alarm", "disable", "high").exit_code == 0
    config = get_settings().alarms
    assert config.fast_change_enabled and not config.high_enabled


def test_command_setting():
    assert invoke("alarm", "command", "notify-me").exit_code == 0
    assert get_settings().alarms.command == "notify-me"
    assert invoke("alarm", "command", "--reset").exit_code == 0
    assert get_settings().alarms.command is None
    assert invoke("alarm", "command").exit_code == 2


def test_snooze_commands():
    result = invoke("alarm", "snooze", "all", "2h")
    assert result.exit_code == 0
    assert "30 minutes only" in result.output
    assert set(alarm_engine.read_snoozes()) == {"all", "urgent_low"}

    assert invoke("alarm", "snooze", "high", "nope").exit_code == 2
    assert invoke("alarm", "unsnooze").exit_code == 0
    assert alarm_engine.read_snoozes() == {}


def test_show():
    alarm_engine.snooze("high", datetime.timedelta(hours=1))
    result = invoke("alarm", "show")

    assert result.exit_code == 0
    assert "Urgent low" in result.output
    assert "Snoozed:" in result.output
    assert "watcher is not running" in result.output
    assert "keep the Dexcom app alarms on" in result.output


def test_show_active_alarms():
    now = datetime.datetime.now().astimezone()
    write_watch_state(WatchState(pid=os.getpid(), started_at=now, active_alarms=["low"]))
    assert "Active alarms:" in invoke("alarm", "show").output


def test_test_command(tmp_path):
    out = tmp_path / "called"
    update_settings("alarms", "desktop_enabled", False)
    update_settings("alarms", "command", f'echo "$DEXTERM_EVENT" > "{out}"')

    result = invoke("alarm", "test")

    assert result.exit_code == 0
    assert "✓ command" in result.output
    assert out.read_text().strip() == "test"


def test_test_command_reports_failures():
    update_settings("alarms", "desktop_enabled", False)
    update_settings("alarms", "command", "exit 1")
    result = invoke("alarm", "test")
    assert result.exit_code == 1
    assert "✗ command" in result.output


def test_test_command_without_channel():
    update_settings("alarms", "desktop_enabled", False)
    assert invoke("alarm", "test").exit_code == 1


def test_watch_notifies_when_it_stops_on_a_fatal_error(envfile):
    update_settings("credentials", "envfile_path", str(envfile))
    update_settings("credentials", "user_region", UserRegion.OUS)

    with mock.patch.object(Poller, "run", side_effect=FatalPollError("Failed to authenticate")), \
            mock.patch("dexterm.cli.glucose.notify.send") as send:
        result = invoke("glucose", "watch")

    assert result.exit_code == 3
    (notifications, _, _), _ = send.call_args
    assert notifications[0].kind.value == "stale"
    assert "watcher stopped: Failed to authenticate" == notifications[0].detail
