# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Action labels for the stored-battery inspection queue."""

from __future__ import annotations

from datetime import datetime

from .model import BatteryLifecycle, StoredBatteryInspection
from .schedule import next_stored_battery_check


def inspection_action(
    lifecycle: BatteryLifecycle,
    inspection: StoredBatteryInspection | None,
    now: datetime,
) -> str:
    if lifecycle is BatteryLifecycle.RECYCLED:
        return "Recycled · closed"
    if inspection is not None and inspection.result == "STOP CHECK":
        return "STOP CHECK · safety concern"
    if lifecycle is BatteryLifecycle.ATTENTION_REQUIRED:
        return "Attention required"
    if lifecycle is BatteryLifecycle.RETIRED:
        return "Retired · no check scheduled"
    if lifecycle is BatteryLifecycle.INSTALLED:
        return "Installed · use live screen"
    if lifecycle is BatteryLifecycle.UNKNOWN_HISTORICAL:
        return "Historical · status unverified"
    if inspection is None:
        return "CHECK DUE"
    due = next_stored_battery_check(inspection, lifecycle)
    if due is None:
        return "No check scheduled"
    if due.astimezone().date() <= now.astimezone().date():
        return "CHECK OVERDUE"
    return f"Next check {due.astimezone().date().isoformat()}"
