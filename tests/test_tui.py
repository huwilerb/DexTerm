import asyncio
import datetime
import os

import pytest
from textual.geometry import Region
from textual.widgets import DataTable, Digits, Label, Static

from dexterm.core import alarms as alarm_engine
from dexterm.core import history
from dexterm.core.dexcom_client import GlucoseUnit
from dexterm.core.settings import update_settings
from dexterm.core.state import WatchState, write_watch_state
from dexterm.tui.app import ChartView, DexTermApp, tir_bar
from dexterm.core.stats import compute_stats

from .test_cli import invoke
from .test_poller import reading_at

NOW = datetime.datetime(2026, 1, 15, 12, 0, tzinfo=datetime.timezone.utc)
SIZE = (110, 40)


def store(values, last_minutes_ago=3):
    """Readings every 5 minutes, the last one `last_minutes_ago` before NOW."""
    readings = [
        reading_at(NOW - datetime.timedelta(minutes=last_minutes_ago + 5 * i), mg_dl=value)
        for i, value in enumerate(reversed(values))
    ]
    with history.open_history() as db:
        history.add_readings(db, readings)


def run(check, *keys):
    """Start the app on NOW, press `keys`, then call check(app)."""

    async def scenario():
        app = DexTermApp(clock=lambda: NOW, refresh_seconds=3600)
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            for key in keys:
                await pilot.press(key)
                await pilot.pause()
            check(app)

    asyncio.run(scenario())


def text_of(app, selector, widget_type=Static):
    return str(app.query_one(selector, widget_type).content)


def chart_lines(app, selector):
    chart = app.query_one(selector, ChartView)
    width, height = chart.size
    strips = chart.render_lines(Region(0, 0, width, height))
    return width, ["".join(segment.text for segment in strip) for strip in strips], strips


def test_without_any_data():
    def check(app):
        assert app.query_one("#value", Digits).value == "--"
        assert "No reading yet" in text_of(app, "#age", Label)
        assert "watcher not running" in text_of(app, "#status")
        assert "No readings" in text_of(app, "#overview-chart", ChartView)
        assert "no readings" in text_of(app, "#stats")

    run(check)


def test_current_value_and_stats():
    store([100] * 30 + [120])
    update_settings("metrics", "glucose_unit", GlucoseUnit.mmol_l)

    def check(app):
        value = app.query_one("#value", Digits)
        assert value.value == "6.7"
        assert value.has_class("in-range")
        assert "mmol/L  →" in text_of(app, "#unit-trend", Label)
        assert "3 min ago" in text_of(app, "#age", Label)
        stats = text_of(app, "#stats")
        assert "Today" in stats and "100% in range" in stats

    run(check)


def test_low_value_is_flagged():
    store([60])

    def check(app):
        assert app.query_one("#value", Digits).has_class("low")

    run(check)


def test_old_data_is_shown_as_stale():
    store([120], last_minutes_ago=45)

    def check(app):
        assert app.query_one("#value", Digits).has_class("stale")
        assert "old data" in text_of(app, "#age", Label)

    run(check)


def test_watcher_and_alarm_banner():
    store([60])
    write_watch_state(
        WatchState(
            pid=os.getpid(),
            started_at=NOW,
            next_poll=NOW + datetime.timedelta(minutes=2),
            active_alarms=["low"],
        )
    )

    def check(app):
        status = text_of(app, "#status")
        assert "watcher running" in status
        assert "ALARM: low" in status

    run(check)


def test_chart_fits_the_widget_without_wrapping():
    store([100 + (i * 37) % 120 for i in range(36)])

    def check(app):
        width, lines, strips = chart_lines(app, "#overview-chart")
        assert {strip.cell_length for strip in strips} == {width}
        assert "Glucose (mg/dL)" in lines[0]

    run(check)


def test_period_keys_change_the_chart():
    store([110] * 200)

    def check(app):
        assert app.period_hours == 12
        _, lines, _ = chart_lines(app, "#overview-chart")
        start = (NOW - datetime.timedelta(hours=12)).astimezone()
        assert f"{start:%Y-%m-%d %H:%M}" in lines[0]

    run(check, "3")


def test_history_tab():
    store([100, 110, 120])

    def check(app):
        table = app.query_one("#history-table", DataTable)
        assert table.row_count == 3
        first = table.get_row_at(0)  # newest first
        assert str(first[1]) == "120"

    run(check)


def test_profile_tab_draws_the_profile():
    readings = [
        reading_at(NOW - datetime.timedelta(minutes=5 * i), mg_dl=100 + i % 50)
        for i in range(10 * 288)
    ]
    with history.open_history() as db:
        history.add_readings(db, readings)

    async def scenario():
        app = DexTermApp(clock=lambda: NOW, refresh_seconds=3600)
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            app.query_one("TabbedContent").active = "profile"
            await pilot.pause()
            _, lines, _ = chart_lines(app, "#profile-chart")
            assert "Daily profile" in lines[0]
            assert any("█" in line for line in lines)

    asyncio.run(scenario())


def test_snooze_keys_and_buttons():
    async def scenario():
        app = DexTermApp(clock=lambda: NOW, refresh_seconds=3600)
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            await pilot.press("s")
            assert "all" in alarm_engine.read_snoozes()

            app.query_one("TabbedContent").active = "alarms"
            await pilot.pause()
            await pilot.click("#snooze-high")
            await pilot.pause()
            assert "high" in alarm_engine.read_snoozes()
            assert "snoozed high" in text_of(app, "#status")

            await pilot.press("u")
            assert alarm_engine.read_snoozes() == {}

    asyncio.run(scenario())


def test_alarms_tab_summary():
    def check(app):
        assert "Urgent low" in text_of(app, "#alarm-summary")

    run(check)


@pytest.mark.parametrize("values", [[60, 120, 200], [100] * 10, [50, 300]])
def test_tir_bar_has_a_fixed_width(values):
    readings = [history.StoredReading(NOW + datetime.timedelta(minutes=5 * i), v, 4) for i, v in enumerate(values)]
    stats = compute_stats(readings, NOW, NOW + datetime.timedelta(hours=1), now=NOW)
    assert tir_bar(stats, width=30).cell_len == 30


def test_tui_command_is_registered():
    result = invoke("tui", "--help")
    assert result.exit_code == 0
    assert "dashboard" in result.output
