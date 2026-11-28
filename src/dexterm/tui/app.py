"""Terminal dashboard: current value, chart, stats, history, profile, alarms.

It only reads local data (see dexterm.tui.data) and refreshes itself.
"""

import datetime
from typing import Callable, Optional

from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import (
    Button,
    DataTable,
    Digits,
    Footer,
    Label,
    Static,
    TabbedContent,
    TabPane,
)

from dexterm.core import alarms as alarm_engine
from dexterm.core.plotting import render_plot, render_profile
from dexterm.core.profile import compute_profile
from dexterm.core.stats import GlucoseStats
from dexterm.core.units import format_value
from dexterm.tui.data import Snapshot, load_snapshot
from dexterm.utils.periods import format_age

REFRESH_SECONDS = 15
PERIOD_HOURS = (3, 6, 12, 24)
TIR_BAR_WIDTH = 30

ChartRenderer = Callable[[int, int], Optional[str]]


class ChartView(Static):
    """Draws a plotext chart string at the widget's own size."""

    def __init__(self, renderer: ChartRenderer, **kwargs) -> None:
        super().__init__(**kwargs)
        self._renderer = renderer

    def on_resize(self) -> None:
        self.redraw()

    def redraw(self) -> None:
        width, height = self.content_size.width, self.content_size.height
        if width == 0 or height == 0:
            return  # not laid out yet
        if width < 40 or height < 8:
            self.update("The window is too small for the chart.")
            return
        chart = self._renderer(width, height)
        if chart is None:
            self.update("No readings for this period yet.")
            return
        # Crop rather than wrap: a wrapped chart line breaks the whole drawing
        self.update(Text.from_ansi(chart, no_wrap=True, overflow="crop"))


def _range_class(mg_dl: int, snapshot: Snapshot) -> str:
    metrics = snapshot.settings.metrics
    if mg_dl < metrics.target_low_mg_dl:
        return "low"
    if mg_dl > metrics.target_high_mg_dl:
        return "high"
    return "in-range"


def tir_bar(stats: GlucoseStats, width: int = TIR_BAR_WIDTH) -> Text:
    """Below / in / above range as a colored bar."""
    below = round(stats.below_range * width)
    above = round(stats.above_range * width)
    inside = max(0, width - below - above)
    bar = Text()
    bar.append("█" * below, style="red")
    bar.append("█" * inside, style="green")
    bar.append("█" * above, style="yellow")
    return bar


class DexTermApp(App):
    TITLE = "DexTerm"

    CSS = """
    #current { height: auto; padding: 0 1; }
    #value { width: auto; min-width: 12; height: 3; }
    #value.low { color: $error; }
    #value.high { color: $warning; }
    #value.in-range { color: $success; }
    #value.stale { color: $text-muted; }
    #reading-info { width: 1fr; height: 3; padding: 0 2; content-align: left middle; }
    #status { height: auto; padding: 0 1; }
    TabbedContent { height: 1fr; }
    TabbedContent > ContentSwitcher { height: 1fr; }
    TabPane { height: 1fr; padding: 0; }
    ChartView { height: 1fr; }
    #stats { height: auto; padding: 0 1 1 1; }
    #alarm-summary { height: auto; padding: 1; }
    #alarm-buttons { height: auto; padding: 0 1; }
    #alarm-buttons Button { margin: 0 1 0 0; }
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("r", "refresh", "Refresh"),
        ("1", "period(3)", "3 h"),
        ("2", "period(6)", "6 h"),
        ("3", "period(12)", "12 h"),
        ("4", "period(24)", "24 h"),
        ("s", "snooze('all', 30)", "Snooze all 30 min"),
        ("u", "unsnooze", "Unsnooze"),
    ]

    def __init__(
        self,
        *,
        clock: Optional[Callable[[], datetime.datetime]] = None,
        refresh_seconds: float = REFRESH_SECONDS,
    ) -> None:
        super().__init__()
        self._clock = clock
        self._refresh_seconds = refresh_seconds
        self.period_hours = PERIOD_HOURS[0]
        self.snapshot: Optional[Snapshot] = None
        self._table_for: Optional[datetime.datetime] = None

    # Layout

    def compose(self) -> ComposeResult:
        with Horizontal(id="current"):
            yield Digits("--", id="value")
            with Vertical(id="reading-info"):
                yield Label("", id="unit-trend")
                yield Label("", id="age")
                yield Label("", id="spacer")
        yield Static("", id="status")
        with TabbedContent(initial="overview"):
            with TabPane("Overview", id="overview"):
                yield ChartView(self._render_overview, id="overview-chart")
                yield Static("", id="stats")
            with TabPane("History", id="history"):
                yield DataTable(id="history-table", zebra_stripes=True, cursor_type="row")
            with TabPane("Profile", id="profile"):
                yield ChartView(self._render_profile, id="profile-chart")
            with TabPane("Alarms", id="alarms"):
                yield Static("", id="alarm-summary")
                with Horizontal(id="alarm-buttons"):
                    yield Button("Snooze all 30 min", id="snooze-all")
                    yield Button("Snooze low 30 min", id="snooze-low")
                    yield Button("Snooze high 1 h", id="snooze-high")
                    yield Button("Unsnooze", id="unsnooze", variant="primary")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#history-table", DataTable)
        table.add_columns("Time", "Value", "Trend")
        self.refresh_data()
        self.set_interval(self._refresh_seconds, self.refresh_data)

    # Data

    def refresh_data(self) -> None:
        now = self._clock() if self._clock else None
        self.snapshot = load_snapshot(now)
        self._update_current()
        self._update_status()
        self._update_stats()
        self._update_history()
        self._update_alarms()
        for chart in self.query(ChartView):
            chart.redraw()

    def _update_current(self) -> None:
        snapshot = self.snapshot
        value = self.query_one("#value", Digits)
        info = self.query_one("#unit-trend", Label)
        age = self.query_one("#age", Label)
        value.remove_class("low", "high", "in-range", "stale")

        latest = snapshot.latest
        unit = snapshot.settings.metrics.glucose_unit
        if latest is None:
            value.update("--")
            value.add_class("stale")
            info.update(unit.label)
            age.update("No reading yet: run `dexterm glucose update` or `watch`")
            return

        value.update(format_value(latest.mg_dl, unit))
        value.add_class("stale" if snapshot.is_stale else _range_class(latest.mg_dl, snapshot))
        info.update(f"{unit.label}  {latest.trend_arrow}")
        text = f"{format_age(snapshot.age)} ({latest.timestamp.astimezone():%H:%M})"
        if snapshot.is_stale:
            text += " - old data"
        age.update(text)

    def _update_status(self) -> None:
        snapshot = self.snapshot
        status = Text()
        if snapshot.watcher_running:
            status.append("● watcher running", style="green")
            next_poll = snapshot.watcher.next_poll
            if next_poll is not None:
                status.append(f", next fetch at {next_poll.astimezone():%H:%M}")
        else:
            status.append(
                "○ watcher not running: no new data and no alarm "
                "(start `dexterm glucose watch` or the service)",
                style="yellow",
            )
        if snapshot.watcher is not None and snapshot.watcher.last_error and snapshot.watcher_running:
            status.append(f"  last error: {snapshot.watcher.last_error}", style="red")
        for alarm in snapshot.active_alarms:
            status.append("  ")
            status.append(f" ALARM: {alarm.replace('_', ' ')} ", style="bold white on red")
        for target, until in sorted(snapshot.snoozes.items()):
            status.append(f"  snoozed {target} until {until.astimezone():%H:%M}", style="dim")
        self.query_one("#status", Static).update(status)

    def _update_stats(self) -> None:
        snapshot = self.snapshot
        unit = snapshot.settings.metrics.glucose_unit
        text = Text()
        for label, stats in (("Today", snapshot.stats_today()), ("14 days", snapshot.stats_period())):
            text.append(f"{label:<8}")
            if stats is None:
                text.append("no readings\n", style="dim")
                continue
            text.append_text(tir_bar(stats))
            text.append(
                f" {stats.in_range:.0%} in range · avg {format_value(stats.mean_mg_dl, unit)} "
                f"{unit.label} · CV {stats.cv:.0%} · {stats.coverage:.0%} of readings\n"
            )
        text.rstrip()
        self.query_one("#stats", Static).update(text)

    def _update_history(self) -> None:
        snapshot = self.snapshot
        latest = snapshot.latest
        latest_time = latest.timestamp if latest else None
        if latest_time == self._table_for:
            return  # nothing new: keep the scroll position
        self._table_for = latest_time

        unit = snapshot.settings.metrics.glucose_unit
        styles = {"low": "red", "high": "yellow", "in-range": ""}
        table = self.query_one("#history-table", DataTable)
        table.clear()
        start = snapshot.now - datetime.timedelta(hours=24)
        for reading in reversed(snapshot.readings_since(start)):
            style = styles[_range_class(reading.mg_dl, snapshot)]
            table.add_row(
                f"{reading.timestamp.astimezone():%Y-%m-%d %H:%M}",
                Text(format_value(reading.mg_dl, unit), style=style, justify="right"),
                reading.trend_arrow,
            )

    def _update_alarms(self) -> None:
        snapshot = self.snapshot
        config = snapshot.settings.alarms
        unit = snapshot.settings.metrics.glucose_unit

        def value(mg_dl: int) -> str:
            return f"{format_value(mg_dl, unit)} {unit.label}"

        def state(enabled: bool) -> str:
            return "on" if enabled else "off"

        lines = [
            f"Urgent low  ≤ {value(config.urgent_low_mg_dl)}  (always on)",
            f"Low         ≤ {value(config.low_mg_dl)}  ({state(config.low_enabled)})",
            f"High        ≥ {value(config.high_mg_dl)}  ({state(config.high_enabled)})",
            f"Fast change ↓↓ / ↑↑  ({state(config.fast_change_enabled)})",
            f"No data     {config.stale_minutes} min  ({state(config.stale_enabled)})",
            "",
            f"Desktop notifications: {state(config.desktop_enabled)}  ·  "
            f"command: {config.command or 'none'}",
            "Change the settings with `dexterm alarm ...`.",
            "",
            "DexTerm alarms complement the Dexcom app alarms, they never replace them.",
        ]
        self.query_one("#alarm-summary", Static).update("\n".join(lines))

    # Charts

    def _render_overview(self, width: int, height: int) -> Optional[str]:
        snapshot = self.snapshot
        if snapshot is None:
            return None
        start = snapshot.now - datetime.timedelta(hours=self.period_hours)
        readings = snapshot.readings_since(start)
        if not readings:
            return None
        metrics = snapshot.settings.metrics
        return render_plot(
            readings,
            start,
            snapshot.now,
            metrics.glucose_unit,
            width=width,
            height=height,
            color=True,
            target_low_mg_dl=metrics.target_low_mg_dl,
            target_high_mg_dl=metrics.target_high_mg_dl,
        )

    def _render_profile(self, width: int, height: int) -> Optional[str]:
        snapshot = self.snapshot
        if snapshot is None or not snapshot.readings:
            return None
        metrics = snapshot.settings.metrics
        targets = {
            "target_low_mg_dl": metrics.target_low_mg_dl,
            "target_high_mg_dl": metrics.target_high_mg_dl,
        }
        bins = compute_profile(snapshot.readings, **targets)
        if not any(item.has_data for item in bins):
            return None
        return render_profile(bins, metrics.glucose_unit, width=width, height=height, color=True, **targets)

    # Actions

    def action_refresh(self) -> None:
        self.refresh_data()

    def action_period(self, hours: int) -> None:
        self.period_hours = hours
        self.query_one("#overview-chart", ChartView).redraw()

    def action_snooze(self, target: str, minutes: int) -> None:
        until = alarm_engine.snooze(target, datetime.timedelta(minutes=minutes))
        self.notify(f"{target} snoozed until {until.astimezone():%H:%M}")
        self.refresh_data()

    def action_unsnooze(self) -> None:
        alarm_engine.clear_snoozes()
        self.notify("Snoozes removed")
        self.refresh_data()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        actions = {
            "snooze-all": lambda: self.action_snooze("all", 30),
            "snooze-low": lambda: self.action_snooze("low", 30),
            "snooze-high": lambda: self.action_snooze("high", 60),
            "unsnooze": self.action_unsnooze,
        }
        action = actions.get(event.button.id or "")
        if action:
            action()
