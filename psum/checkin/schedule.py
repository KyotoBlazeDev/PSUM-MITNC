# SPDX-License-Identifier: LicenseRef-MITNC-1.0
from __future__ import annotations

import calendar
from datetime import datetime, timedelta

from .model import BatteryLifecycle, StoredBatteryInspection


def next_checkin_due(last_checkin: datetime | None, interval_days: int = 7) -> datetime:
    if interval_days < 1:
        raise ValueError("interval_days must be positive")
    return (last_checkin or datetime.now().astimezone()) + timedelta(days=interval_days)


def is_checkin_due(last_checkin: datetime | None, now: datetime | None = None, interval_days: int = 7) -> bool:
    if last_checkin is None:
        return True
    current = now or datetime.now().astimezone()
    return current >= next_checkin_due(last_checkin, interval_days)


def add_months(value: datetime, months: int) -> datetime:
    if months < 0:
        raise ValueError("months must not be negative")
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def next_stored_battery_check(
    inspection: StoredBatteryInspection | None,
    lifecycle: BatteryLifecycle,
) -> datetime | None:
    if lifecycle in {
        BatteryLifecycle.INSTALLED,
        BatteryLifecycle.ATTENTION_REQUIRED,
        BatteryLifecycle.RETIRED,
        BatteryLifecycle.RECYCLED,
        BatteryLifecycle.UNKNOWN_HISTORICAL,
    }:
        return None
    if inspection is None:
        return datetime.now().astimezone()
    if inspection.result == "STOP CHECK":
        return None
    if inspection.result == "CHECK INCOMPLETE":
        return inspection.checked_at + timedelta(days=7)
    return add_months(inspection.checked_at, 4)
