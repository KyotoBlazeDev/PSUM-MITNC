# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Due dates for user-confirmed stored batteries."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .model import BatteryLifecycle, StoredBatteryInspection
from .schedule import next_stored_battery_check


@dataclass(frozen=True)
class Reminder:
    profile_id: str
    due: datetime | None
    status: str


def stored_reminders(
    batteries: list[tuple[str, BatteryLifecycle, StoredBatteryInspection | None]],
    now: datetime,
    upcoming_days: int = 14,
) -> list[Reminder]:
    reminders: list[Reminder] = []
    today = now.astimezone().date()
    for profile_id, lifecycle, inspection in batteries:
        if lifecycle is not BatteryLifecycle.STORED:
            continue
        due = next_stored_battery_check(inspection, lifecycle)
        if due is None:
            continue
        if inspection is None or due.astimezone().date() == today:
            status = "Due today" if inspection is not None else "Due now"
        elif due.astimezone().date() < today:
            status = "Overdue"
        elif due.astimezone().date() <= today + timedelta(days=upcoming_days):
            status = "Upcoming"
        else:
            continue
        reminders.append(Reminder(profile_id, due if inspection else None, status))
    return sorted(reminders, key=lambda item: (item.due or now, item.profile_id))
