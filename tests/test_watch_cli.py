import datetime
import os
import sys
from unittest import mock

import pytest

from dexterm.core import service
from dexterm.core.config import WATCH_FATAL_EXIT_CODE
from dexterm.core.dexcom_client import UserRegion
from dexterm.core.poller import FatalPollError, Poller
from dexterm.core.settings import update_settings
from dexterm.core.state import WatchState, write_watch_state

from .test_cli import invoke, write_cache
from .test_state import dead_pid

NOW = datetime.datetime.now().astimezone()


@pytest.fixture
def configured(envfile):
    update_settings("credentials", "envfile_path", str(envfile))
    update_settings("credentials", "user_region", UserRegion.OUS)


def test_watch_requires_credentials():
    result = invoke("glucose", "watch")
    assert result.exit_code == WATCH_FATAL_EXIT_CODE
    assert "Missing credentials" in result.output


def test_watch_refuses_a_second_instance(configured):
    write_watch_state(WatchState(pid=os.getpid(), started_at=NOW))

    result = invoke("glucose", "watch")

    assert result.exit_code == 1
    assert "already running" in result.output


def test_watch_stops_cleanly(configured):
    with mock.patch.object(Poller, "run", side_effect=KeyboardInterrupt) as run:
        result = invoke("glucose", "watch")

    assert run.called
    assert result.exit_code == 0
    assert "Watcher stopped." in result.output


def test_watch_fatal_error_exit_code(configured):
    with mock.patch.object(Poller, "run", side_effect=FatalPollError("Failed to authenticate")), \
            mock.patch("dexterm.cli.glucose.notify.send"):
        result = invoke("glucose", "watch")

    assert result.exit_code == WATCH_FATAL_EXIT_CODE
    assert "Failed to authenticate" in result.output


def test_status_shows_running_watcher():
    write_cache(minutes_ago=1)
    next_poll = NOW + datetime.timedelta(minutes=4)
    write_watch_state(WatchState(pid=os.getpid(), started_at=NOW, next_poll=next_poll))

    result = invoke("glucose", "status")

    assert "running (pid" in result.output
    assert f"next fetch at {next_poll:%H:%M}" in result.output


def test_status_shows_crashed_watcher_and_error():
    write_cache(minutes_ago=1)
    write_watch_state(WatchState(pid=dead_pid(), started_at=NOW, last_error="offline"))

    result = invoke("glucose", "status")

    assert "stopped unexpectedly" in result.output
    assert "Last error:   offline" in result.output


def test_status_without_watcher():
    write_cache(minutes_ago=1)
    assert "Watcher:      not running" in invoke("glucose", "status").output


linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="systemd")


@linux_only
def test_service_install_writes_unit(configured):
    result = invoke("service", "install")

    assert result.exit_code == 0, result.output
    unit = service.unit_path().read_text()
    assert f"{sys.executable} -m dexterm glucose watch" in unit
    assert f"RestartPreventExitStatus={WATCH_FATAL_EXIT_CODE}" in unit
    assert "Warning" not in result.output


@linux_only
def test_service_install_warns_without_credentials():
    result = invoke("service", "install")
    assert result.exit_code == 0
    assert "Warning" in result.output


@linux_only
def test_service_install_does_not_overwrite():
    invoke("service", "install")
    service.unit_path().write_text("custom")

    assert invoke("service", "install").exit_code == 1
    assert service.unit_path().read_text() == "custom"

    assert invoke("service", "install", "--force").exit_code == 0
    assert "glucose watch" in service.unit_path().read_text()


@linux_only
def test_service_uninstall():
    invoke("service", "install")
    wants = service.systemd_user_dir() / "default.target.wants"
    wants.mkdir()
    (wants / service.UNIT_NAME).symlink_to(service.unit_path())

    result = invoke("service", "uninstall")
    assert result.exit_code == 1
    assert "disable --now" in result.output
    assert service.unit_path().exists()

    (wants / service.UNIT_NAME).unlink()
    assert invoke("service", "uninstall").exit_code == 0
    assert not service.unit_path().exists()
