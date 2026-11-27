"""systemd user service running `dexterm glucose watch` in the background."""

import os
import shlex
import sys
from pathlib import Path

from dexterm.core.config import WATCH_FATAL_EXIT_CODE

UNIT_NAME = "dexterm.service"


def systemd_user_dir() -> Path:
    config_home = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(config_home) / "systemd" / "user"


def unit_path() -> Path:
    return systemd_user_dir() / UNIT_NAME


def is_enabled() -> bool:
    """Whether `systemctl --user enable` linked the unit."""
    return (systemd_user_dir() / "default.target.wants" / UNIT_NAME).exists()


def render_unit(python: str = sys.executable) -> str:
    command = shlex.join([python, "-m", "dexterm", "glucose", "watch"])
    return f"""[Unit]
Description=DexTerm glucose watcher

[Service]
ExecStart={command}
Restart=on-failure
RestartSec=60
# Bad credentials: restarting would only risk locking the Dexcom account
RestartPreventExitStatus={WATCH_FATAL_EXIT_CODE}
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
"""
