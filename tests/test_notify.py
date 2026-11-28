import datetime
import subprocess

from dexterm.core import notify
from dexterm.core.alarms import AlarmKind, Event, Notification
from dexterm.core.dexcom_client import GlucoseUnit
from dexterm.core.history import StoredReading
from dexterm.core.settings import Alarms

AT = datetime.datetime(2026, 1, 1, 10, 0, tzinfo=datetime.timezone.utc)
LOW = Notification(AlarmKind.low, Event.alarm, StoredReading(AT, 65, 6))
URGENT = Notification(AlarmKind.urgent_low, Event.alarm, StoredReading(AT, 50, 7))


def test_describe():
    title, message = notify.describe(LOW, GlucoseUnit.mmol_l)
    assert title == "DexTerm: Low"
    assert message.startswith("3.6 mmol/L ↓ at ")

    title, _ = notify.describe(Notification(AlarmKind.low, Event.recovered, LOW.reading), GlucoseUnit.mg_dl)
    assert title == "DexTerm: Back above low"

    title, message = notify.describe(
        Notification(AlarmKind.stale, Event.alarm, None, "offline"), GlucoseUnit.mg_dl
    )
    assert title == "DexTerm: No glucose data"
    assert message == "No reading yet (offline)"


def test_command_gets_the_details(tmp_path):
    out = tmp_path / "env.txt"
    settings = Alarms(desktop_enabled=False, command=f'env | grep ^DEXTERM_ | sort > "{out}"')

    results = notify.send([URGENT], settings, GlucoseUnit.mg_dl)

    assert [r.ok for r in results] == [True]
    env = dict(line.split("=", 1) for line in out.read_text().splitlines())
    assert env["DEXTERM_ALARM"] == "urgent_low"
    assert env["DEXTERM_EVENT"] == "alarm"
    assert env["DEXTERM_URGENT"] == "1"
    assert env["DEXTERM_VALUE"] == "50"
    assert env["DEXTERM_VALUE_MG_DL"] == "50"
    assert env["DEXTERM_UNIT"] == "mg/dL"
    assert env["DEXTERM_TREND"] == "↓↓"


def test_failing_command_is_reported_and_does_not_raise():
    settings = Alarms(desktop_enabled=False, command="echo boom >&2; exit 3")
    results = notify.send([LOW, URGENT], settings, GlucoseUnit.mg_dl)
    assert [(r.ok, r.detail) for r in results] == [(False, "boom"), (False, "boom")]


def test_desktop_notification(monkeypatch):
    calls = []
    monkeypatch.setattr(notify.sys, "platform", "linux")
    monkeypatch.setattr(notify.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(
        notify.subprocess,
        "run",
        lambda command, **kwargs: calls.append(command) or subprocess.CompletedProcess(command, 0, "", ""),
    )

    results = notify.send([LOW, URGENT], Alarms(), GlucoseUnit.mg_dl)

    assert all(r.ok for r in results)
    assert calls[0][:3] == ["notify-send", "--app-name=DexTerm", "--urgency=normal"]
    assert calls[1][2] == "--urgency=critical"
    assert calls[1][3] == "DexTerm: Urgent low"


def test_desktop_without_notify_send(monkeypatch):
    monkeypatch.setattr(notify.sys, "platform", "linux")
    monkeypatch.setattr(notify.shutil, "which", lambda name: None)
    results = notify.send([LOW], Alarms(), GlucoseUnit.mg_dl)
    assert [(r.channel, r.ok) for r in results] == [("desktop", False)]
