"""Conversions between mg/dL (how DexTerm stores values) and the user unit."""

from pydexcom.const import MMOL_L_CONVERSION_FACTOR

from dexterm.core.dexcom_client import GlucoseUnit

# Range of values a Dexcom sensor reports
MIN_MG_DL = 40
MAX_MG_DL = 400


def to_unit(mg_dl: float, unit: GlucoseUnit) -> float:
    """A mg/dL value converted to `unit` (mmol/L rounded to 0.1)."""
    if unit == GlucoseUnit.mmol_l:
        return round(mg_dl * MMOL_L_CONVERSION_FACTOR, 1)
    return mg_dl


def from_unit(value: float, unit: GlucoseUnit) -> int:
    """A value typed in `unit`, converted to whole mg/dL."""
    if unit == GlucoseUnit.mmol_l:
        return round(value / MMOL_L_CONVERSION_FACTOR)
    return round(value)


def format_value(mg_dl: float, unit: GlucoseUnit) -> str:
    """A mg/dL value shown in `unit`, without the unit label."""
    if unit == GlucoseUnit.mmol_l:
        return f"{mg_dl * MMOL_L_CONVERSION_FACTOR:.1f}"
    return f"{round(mg_dl)}"
