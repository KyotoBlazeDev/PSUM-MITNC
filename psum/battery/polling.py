# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Delay policy for the existing single telemetry worker."""
from .telemetry import BatteryTelemetry


def has_live_reading(telemetry: BatteryTelemetry) -> bool:
    return any(value is not None for value in (
        telemetry.battery_present, telemetry.charge_percent, telemetry.ac_connected, telemetry.charging,
        telemetry.remaining_capacity_mwh, telemetry.voltage_mv,
    ))


def polling_delay_ms(interval: int, minimized: bool, failures: int) -> int:
    retry = min(60_000, 10_000 * 2 ** min(max(failures, 0), 3))
    return max(interval, 30_000 if minimized else 0, retry)
