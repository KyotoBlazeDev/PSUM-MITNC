# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Evaluate observed charge behavior against user-configured thresholds."""

from __future__ import annotations

from dataclasses import dataclass

from .telemetry import BatteryTelemetry


@dataclass(frozen=True, slots=True)
class ChargeThresholds:
    start_percent: int = 40
    stop_percent: int = 80

    def __post_init__(self) -> None:
        if not 0 <= self.start_percent < self.stop_percent <= 100:
            raise ValueError("thresholds must satisfy 0 <= start < stop <= 100")


@dataclass(frozen=True, slots=True)
class ThresholdDiagnostic:
    level: str
    message: str


def diagnose_thresholds(
    telemetry: BatteryTelemetry, thresholds: ChargeThresholds
) -> ThresholdDiagnostic:
    charge = telemetry.charge_percent
    if charge is None or telemetry.ac_connected is None:
        return ThresholdDiagnostic("unknown", "Battery or AC status is unavailable; active thresholds are unverified.")
    if not telemetry.ac_connected:
        return ThresholdDiagnostic("unknown", "Running on battery; entered thresholds cannot be compared. Active thresholds are unverified.")
    if telemetry.charging and charge >= thresholds.stop_percent:
        return ThresholdDiagnostic("warning", "Charging is at or above the entered stop value. Active thresholds are unverified.")
    if telemetry.charging is False and charge <= thresholds.start_percent:
        return ThresholdDiagnostic("warning", "Charging has not started at or below the entered start value. Active thresholds are unverified.")
    return ThresholdDiagnostic("ok", "No conflict with the entered values in this snapshot. Active thresholds are unverified.")
