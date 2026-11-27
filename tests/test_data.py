import datetime
from unittest import mock

import pytest

from dexterm.core import data
from dexterm.core.dexcom_client import DexcomClient, GlucoseUnit
from dexterm.core.settings import Credentials, Metrics


def make_reading():
    return mock.Mock(
        datetime=datetime.datetime(2026, 1, 1, 10, 0, tzinfo=datetime.timezone.utc),
        mg_dl=120,
        mmol_l=6.7,
        trend=4,
        trend_arrow="→",
    )


@pytest.mark.parametrize(
    "unit, expected", [(GlucoseUnit.mg_dl, 120), (GlucoseUnit.mmol_l, 6.7)]
)
def test_transform_uses_configured_unit(unit, expected):
    result = data.transform_reading_data(Metrics(unit), make_reading())
    assert result["Value"] == expected
    assert result["Unit"] is unit
    assert result["Trend_arrow"] == "→"


def test_cache_roundtrip():
    assert data.read_glucose_data() is None

    result = data.transform_reading_data(Metrics(), make_reading())
    data.write_glucose_data(result)

    cached = data.read_glucose_data()
    assert cached["Value"] == 120
    assert cached["DT"] == "2026-01-01T10:00:00+00:00"


def test_client_reports_missing_credentials():
    with pytest.raises(ValueError, match="username, password, user region"):
        DexcomClient(Credentials())


def test_format_reading():
    cached = {"Value": 120, "Unit": "mg_dl", "Trend_arrow": "↑"}
    assert data.format_reading(cached) == "120 mg/dL ↑"


def test_staleness_threshold():
    now = datetime.datetime(2026, 1, 1, 12, 0, tzinfo=datetime.timezone.utc)
    fresh = {"DT": "2026-01-01T11:52:00+00:00"}
    stale = {"DT": "2026-01-01T11:45:00+00:00"}
    assert not data.is_stale(fresh, now)
    assert data.is_stale(stale, now)


def test_naive_timestamps_from_old_caches_are_accepted():
    parsed = data.parse_timestamp("2025-04-25T10:00:00")
    assert parsed.tzinfo is not None
