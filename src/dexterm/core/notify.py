"""Send alarm notifications: logs, desktop notification, user command.

A failing channel is logged and never stops the others or the watcher.
"""

import logging
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple

from dexterm.core.alarms import AlarmKind, Event, Notification
from dexterm.core.dexcom_client import GlucoseUnit
from dexterm.core.settings import Alarms
from dexterm.core.units import format_value

logger = logging.getLogger(__name__)

COMMAND_TIMEOUT_SECONDS = 30

_ALARM_TITLES = {
    AlarmKind.urgent_low: "Urgent low",
    AlarmKind.low: "Low",
    AlarmKind.high: "High",
    AlarmKind.falling_fast: "Falling fast",
    AlarmKind.rising_fast: "Rising fast",
    AlarmKind.stale: "No glucose data",
}
_RECOVERY_TITLES = {
    AlarmKind.low: "Back above low",
    AlarmKind.high: "Back below high",
    AlarmKind.stale: "Glucose data is back",
}


def describe(notification: Notification, unit: GlucoseUnit) -> Tuple[str, str]:
    """Title and message of a notification, values in `unit`."""
    reading = notification.reading
    value = ""
    if reading is not None:
        value = f"{format_value(reading.mg_dl, unit)} {unit.label} {reading.trend_arrow}".strip()
        value += f" at {reading.timestamp.astimezone():%H:%M}"

    if notification.event == Event.test:
        return "DexTerm test", "Alarms are working" + (f" ({value})" if value else "")

    if notification.event == Event.recovered:
        title = _RECOVERY_TITLES.get(notification.kind, "Recovered")
        return f"DexTerm: {title}", value

    title = _ALARM_TITLES[notification.kind]
    if notification.kind == AlarmKind.stale:
        message = f"Last reading: {value}" if value else "No reading yet"
        if notification.detail:
            message += f" ({notification.detail})"
        return f"DexTerm: {title}", message
    return f"DexTerm: {title}", value


def _environment(notification: Notification, unit: GlucoseUnit) -> Dict[str, str]:
    title, message = describe(notification, unit)
    reading = notification.reading
    env = {
        "DEXTERM_ALARM": notification.kind.value,
        "DEXTERM_EVENT": notification.event.value,
        "DEXTERM_URGENT": "1" if notification.urgent else "0",
        "DEXTERM_TITLE": title,
        "DEXTERM_MESSAGE": message,
        "DEXTERM_UNIT": unit.label,
        "DEXTERM_VALUE": "",
        "DEXTERM_VALUE_MG_DL": "",
        "DEXTERM_TREND": "",
        "DEXTERM_TIME": "",
    }
    if reading is not None:
        env.update(
            DEXTERM_VALUE=format_value(reading.mg_dl, unit),
            DEXTERM_VALUE_MG_DL=str(reading.mg_dl),
            DEXTERM_TREND=reading.trend_arrow,
            DEXTERM_TIME=reading.timestamp.astimezone().isoformat(),
        )
    return env


@dataclass(frozen=True)
class ChannelResult:
    channel: str
    ok: bool
    detail: str = ""


def _desktop(notification: Notification, unit: GlucoseUnit) -> ChannelResult:
    title, message = describe(notification, unit)
    if sys.platform == "darwin":
        # Title and message passed as arguments: no quoting issues
        command = [
            "osascript",
            "-e", "on run argv",
            "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
            "-e", "end run",
            title,
            message,
        ]
    elif shutil.which("notify-send"):
        urgency = "critical" if notification.urgent else "normal"
        command = ["notify-send", "--app-name=DexTerm", f"--urgency={urgency}", title, message]
    else:
        return ChannelResult("desktop", False, "notify-send not found")

    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=COMMAND_TIMEOUT_SECONDS
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return ChannelResult("desktop", False, str(error))
    if completed.returncode != 0:
        return ChannelResult("desktop", False, completed.stderr.strip() or f"exit {completed.returncode}")
    return ChannelResult("desktop", True)


def _command(command: str, notification: Notification, unit: GlucoseUnit) -> ChannelResult:
    env = {**os.environ, **_environment(notification, unit)}
    try:
        completed = subprocess.run(
            command,
            shell=True,  # the user's own command line, from their settings
            env=env,
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return ChannelResult("command", False, str(error))
    if completed.returncode != 0:
        return ChannelResult("command", False, completed.stderr.strip() or f"exit {completed.returncode}")
    return ChannelResult("command", True)


def send(
    notifications: Sequence[Notification], settings: Alarms, unit: GlucoseUnit
) -> List[ChannelResult]:
    """Send each notification through every enabled channel."""
    results: List[ChannelResult] = []
    for notification in notifications:
        title, message = describe(notification, unit)
        level = logging.WARNING if notification.event == Event.alarm else logging.INFO
        logger.log(level, "%s: %s", title, message)

        if settings.desktop_enabled:
            results.append(_desktop(notification, unit))
        if settings.command:
            results.append(_command(settings.command, notification, unit))

    for result in results:
        if not result.ok:
            logger.error("Notification channel %s failed: %s", result.channel, result.detail)
    return results
