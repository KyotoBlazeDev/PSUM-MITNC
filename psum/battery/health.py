# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Battery wear calculations."""

from __future__ import annotations

from dataclasses import dataclass

from .telemetry import BatteryTelemetry


@dataclass(frozen=True, slots=True)
class BatteryHealth:
    percent: float | None
    wear_percent: float | None
    label: str
    uncertainty_reason: str | None = None


def calculate_health(telemetry: BatteryTelemetry) -> BatteryHealth:
    design = telemetry.design_capacity_mwh
    full = telemetry.full_charge_capacity_mwh
    remaining = telemetry.remaining_capacity_mwh
    reason = None
    if telemetry.per_battery_issue:
        reason = telemetry.per_battery_issue
    elif full and remaining is not None:
        if remaining > full:
            reason = "Remaining energy exceeds full charge capacity"
        elif telemetry.charge_percent is not None and abs(remaining / full * 100 - telemetry.charge_percent) >= 15:
            reason = "Reported charge differs from remaining/full capacity by at least 15 percentage points"
    if reason:
        return BatteryHealth(None, None, "Uncertain", reason)
    if not design or not full:
        return BatteryHealth(None, None, "Unknown")
    percent = max(0.0, min(100.0, full / design * 100.0))
    rounded_percent = round(percent, 1)
    label = (
        "Good" if rounded_percent >= 80 else
        "Service recommended" if rounded_percent >= 60 else
        "Poor" if rounded_percent >= 30 else "Critical"
    )
    return BatteryHealth(rounded_percent, round(100.0 - percent, 1), label)
