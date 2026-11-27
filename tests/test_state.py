import datetime
import os
import subprocess
import sys

from dexterm.core import config
from dexterm.core.state import WatchState, active_watcher, read_watch_state, write_watch_state
from dexterm.utils.files import atomic_write_json

NOW = datetime.datetime(2026, 1, 1, 10, 0, tzinfo=datetime.timezone.utc)


def dead_pid():
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    return process.pid


def test_atomic_write_leaves_no_temp_file(tmp_path):
    target = tmp_path / "sub" / "data.json"
    atomic_write_json(target, {"a": 1})
    atomic_write_json(target, {"a": 2})

    assert target.read_text() == '{"a": 2}'
    assert [p.name for p in target.parent.iterdir()] == ["data.json"]


def test_state_roundtrip():
    state = WatchState(pid=123, started_at=NOW, next_poll=NOW, last_error="boom")
    write_watch_state(state)
    assert read_watch_state() == state


def test_corrupted_state_is_ignored():
    config.WATCH_STATE_FILE_PATH.write_text("{not json")
    assert read_watch_state() is None


def test_active_watcher_requires_a_live_process():
    write_watch_state(WatchState(pid=os.getpid(), started_at=NOW))
    assert active_watcher() is not None

    write_watch_state(WatchState(pid=dead_pid(), started_at=NOW))
    assert active_watcher() is None

    write_watch_state(WatchState(pid=os.getpid(), started_at=NOW, running=False))
    assert active_watcher() is None
