# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Battery telemetry and diagnostics."""

from .telemetry import BatteryTelemetry, WindowsBatteryProvider

__all__ = ["BatteryTelemetry", "WindowsBatteryProvider"]
