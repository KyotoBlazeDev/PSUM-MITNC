# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Estimate group voltage using nominal pack design data or a labeled Lenovo reference."""
from dataclasses import dataclass
from math import isfinite

from .telemetry import BatteryTelemetry


@dataclass(frozen=True, slots=True)
class CellGroupVoltageEstimate:
    series_groups: int | None
    average_voltage_v: float | None
    reason: str
    reference_source: str | None = None


def _positive(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) and value > 0


def estimate_cell_group_voltage(t: BatteryTelemetry) -> CellGroupVoltageEstimate:
    """Use a unique 1–8S match in the PSUM nominal 3.5–3.9 V window.

    This heuristic cannot measure individual groups or determine imbalance/safety.
    The optional Lenovo design reference remains separate from live Windows fields.
    """
    if t.per_battery_issue:
        return CellGroupVoltageEstimate(None, None, t.per_battery_issue)
    chemistry = (t.chemistry or "").strip().casefold().replace("-", "").replace(" ", "")
    if chemistry not in {"lion", "liion", "lithiumion", "lip", "lipoly", "lipolymer", "lithiumpolymer"}:
        return CellGroupVoltageEstimate(None, None, "Chemistry unsupported or unavailable")
    design = t.design_voltage_mv
    source = t.design_voltage_source or "Windows design voltage"
    if not _positive(design):
        design = t.lenovo_design_reference_mv
        source = t.lenovo_design_reference_source
        if not _positive(design) or not source:
            return CellGroupVoltageEstimate(None, None,
                "Design voltage unavailable or invalid" +
                (f"; {t.lenovo_design_reference_issue}" if t.lenovo_design_reference_issue else ""))
    if source == "Linux power_supply voltage_min_design":
        return CellGroupVoltageEstimate(None, None, "Nominal design voltage unavailable")
    candidates = [count for count in range(1, 9) if 3500 <= design / count <= 3900]
    if len(candidates) != 1:
        return CellGroupVoltageEstimate(None, None, "Series count ambiguous or outside supported range")
    count = candidates[0]
    if t.voltage_warning or not _positive(t.voltage_mv):
        return CellGroupVoltageEstimate(count, None, t.voltage_warning or "Pack voltage unavailable or invalid")
    average = t.voltage_mv / 1000 / count
    if not 2 <= average <= 4.5:
        return CellGroupVoltageEstimate(count, None, "Pack voltage inconsistent with estimated series count")
    return CellGroupVoltageEstimate(count, average, "Series count inferred from design voltage", source)


def cell_group_voltage_label(t: BatteryTelemetry) -> str:
    result = estimate_cell_group_voltage(t)
    if result.average_voltage_v is None:
        return f"Unavailable: {result.reason}"
    label = f"{result.average_voltage_v:.3f} V average [ESTIMATED; series count inferred]"
    if result.reference_source and result.reference_source.startswith('Cached Lenovo'):
        label += " — cached Lenovo design reference; freshness unknown"
    return label
