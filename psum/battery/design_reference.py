# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Match a launch-time Lenovo design reference without replacing live fields."""
from dataclasses import replace
from math import isfinite
import re

from .telemetry import BatteryTelemetry


def _part(value) -> str:
    text = str(value or '').strip().casefold()
    return text[4:] if text.startswith('lnv-') else text


def _volts(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    # Lenovo reports volts, often with a decimal comma and V suffix.
    match = re.fullmatch(r'\s*(\d+(?:[.,]\d+)?)\s*[vV]?\s*', str(value))
    if not match:
        return None
    number = float(match.group(1).replace(',', '.'))
    return number if isfinite(number) and 0 < number < 100 else None


def with_lenovo_design_reference(t: BatteryTelemetry, rows: list[dict], queried_at: str | None) -> BatteryTelemetry:
    """Require a unique reported part-code match and no manufacturer conflict.

    A part-code match is association evidence, not physical serial verification.
    Registry slot associations never suffice; cached energy/health stay separate.
    """
    base = replace(t, lenovo_design_reference_mv=None, lenovo_design_reference_source=None,
                   lenovo_design_reference_issue=None)
    def unavailable(reason):
        return replace(base, lenovo_design_reference_issue=reason)
    if t.per_battery_issue:
        return unavailable(t.per_battery_issue)
    name_part = _part(t.name) if (t.name or '').casefold().startswith('lnv-') else ''
    device_part = _part(t.device_name)
    if name_part and device_part and name_part != device_part:
        return unavailable('Windows battery part codes disagree')
    part = name_part or device_part
    if not part:
        return unavailable('No Windows part code for Lenovo reference matching')
    matches = [row for row in rows if _part(row.get('FRUPartNumber')) == part]
    if len(matches) != 1:
        return unavailable('No unique Lenovo part-code match')
    row = matches[0]
    maker = str(row.get('Manufacturer') or '').strip().casefold()
    if maker and t.manufacturer and maker != t.manufacturer.strip().casefold():
        return unavailable('Windows and Lenovo manufacturers disagree')
    # A known current slot barcode conflict rejects even a matching shared FRU.
    barcode = str(row.get('BarCode') or '').strip().casefold()
    if barcode and t.registry_profile_id and barcode != t.registry_profile_id.strip().casefold():
        return unavailable('Lenovo barcode conflicts with the current cached slot')
    volts = _volts(row.get('DesignVoltage'))
    if volts is None:
        return unavailable('Lenovo design reference unavailable or invalid')
    return replace(base, lenovo_design_reference_mv=round(volts * 1000),
                   lenovo_design_reference_source=(
                       f'Cached Lenovo_Battery.DesignVoltage; part-code matched; '
                       f'queried {queried_at or "at unknown time"}; freshness unknown'))
