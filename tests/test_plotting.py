import datetime

from dexterm.core.dexcom_client import GlucoseUnit
from dexterm.core.history import StoredReading
from dexterm.core.plotting import SPARK_LEVELS, gap_indices, render_plot, sparkline

T0 = datetime.datetime(2026, 1, 1, 10, 0, tzinfo=datetime.timezone.utc)


def at(minutes, mg_dl=120):
    return StoredReading(T0 + datetime.timedelta(minutes=minutes), mg_dl=mg_dl, trend=4)


def test_gap_indices():
    readings = [at(0), at(5), at(10), at(25), at(30), at(40), at(51)]
    # 10 -> 25 (15 min) and 40 -> 51 (11 min) are gaps; 30 -> 40 (10 min) is not
    assert gap_indices(readings) == [3, 6]


def test_sparkline_one_char_per_slot_with_blanks():
    end = T0 + datetime.timedelta(minutes=30)
    line = sparkline([at(0, 100), at(5, 120), at(20, 140)], T0, end)

    assert len(line) == 6
    assert line[2] == line[3] == line[5] == " "
    assert line[0] < line[1] < line[4]  # higher values, higher blocks


def test_sparkline_uses_the_full_height_for_big_swings():
    end = T0 + datetime.timedelta(minutes=10)
    line = sparkline([at(0, 60), at(5, 250)], T0, end)
    assert line == SPARK_LEVELS[0] + SPARK_LEVELS[-1]


def test_sparkline_keeps_small_noise_flat():
    end = T0 + datetime.timedelta(minutes=15)
    line = sparkline([at(0, 118), at(5, 120), at(10, 122)], T0, end)
    # 4 mg/dL of noise stays within the middle levels
    assert set(line) <= set(SPARK_LEVELS[2:6])


def test_sparkline_without_readings():
    end = T0 + datetime.timedelta(minutes=20)
    assert sparkline([], T0, end) == "    "


def test_render_plot_colorless():
    readings = [at(5 * i, 100 + 10 * i) for i in range(12)]
    end = T0 + datetime.timedelta(hours=1)

    chart = render_plot(readings, T0, end, GlucoseUnit.mmol_l, width=60, height=15, color=False)

    lines = chart.splitlines()
    assert "Glucose (mmol/L)" in lines[0]
    assert len(lines) == 15
    assert max(len(line) for line in lines) == 60
    assert "•" in chart
    assert "\x1b[" not in chart


def test_render_plot_with_color_and_out_of_range_values():
    readings = [at(0, 50), at(5, 120), at(10, 260)]
    end = T0 + datetime.timedelta(minutes=10)
    chart = render_plot(readings, T0, end, GlucoseUnit.mg_dl, width=50, height=12, color=True)
    assert "\x1b[" in chart


def test_render_profile():
    from dexterm.core.plotting import PROFILE_LEGEND, render_profile
    from dexterm.core.profile import compute_profile

    readings = [
        StoredReading(T0 + datetime.timedelta(days=day, minutes=5 * i), 100 + i + day, 4)
        for day in range(6)
        for i in range(48)
    ]
    bins = compute_profile(readings, tz=datetime.timezone.utc)

    chart = render_profile(bins, GlucoseUnit.mg_dl, width=80, height=18, color=False)

    lines = chart.splitlines()
    assert "Daily profile (mg/dL)" in lines[0]
    assert lines[-1] == PROFILE_LEGEND
    assert "00:00" in chart and "24:00" in chart
    assert "█" in chart and "▒" in chart
