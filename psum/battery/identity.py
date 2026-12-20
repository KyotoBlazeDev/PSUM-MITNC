# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Stable, privacy-preserving local battery identity."""

from __future__ import annotations

import hashlib

from .telemetry import BatteryTelemetry


def battery_identity(telemetry: BatteryTelemetry) -> str:
    source = "|".join(
        value or "unknown"
        for value in (telemetry.manufacturer, telemetry.name, telemetry.device_id)
    )
    return hashlib.sha256(source.encode("utf-8")).hexdigest()[:16]
