"""State of the `glucose watch` process, shared with `glucose status`."""

import datetime
import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from typing import List, Optional

from dexterm.core import config
from dexterm.utils.files import atomic_write_json

_DATETIME_FIELDS = ("started_at", "last_poll", "last_success", "next_poll")


@dataclass
class WatchState:
    pid: int
    started_at: datetime.datetime
    running: bool = True
    last_poll: Optional[datetime.datetime] = None
    last_success: Optional[datetime.datetime] = None
    next_poll: Optional[datetime.datetime] = None
    last_error: Optional[str] = None
    active_alarms: List[str] = field(default_factory=list)

    @property
    def is_alive(self) -> bool:
        """True when the state says running and its process still exists."""
        return self.running and is_process_alive(self.pid)


def is_process_alive(pid: int) -> bool:
    if sys.platform == "win32":
        # os.kill(pid, 0) would send CTRL_C_EVENT on Windows: trust the file.
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def write_watch_state(state: WatchState) -> None:
    data = asdict(state)
    for name in _DATETIME_FIELDS:
        if data[name] is not None:
            data[name] = data[name].isoformat()
    atomic_write_json(config.WATCH_STATE_FILE_PATH, data)


def read_watch_state() -> Optional[WatchState]:
    path = config.WATCH_STATE_FILE_PATH
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as file:
            data = json.load(file)
        known = {f.name for f in fields(WatchState)}
        data = {key: value for key, value in data.items() if key in known}
        for name in _DATETIME_FIELDS:
            if data.get(name) is not None:
                data[name] = datetime.datetime.fromisoformat(data[name])
        return WatchState(**data)
    except (ValueError, TypeError):
        # Corrupted or incompatible file: behave as if there was none.
        return None


def active_watcher() -> Optional[WatchState]:
    """The state of the running watcher, if there is one."""
    state = read_watch_state()
    if state is not None and state.is_alive:
        return state
    return None
