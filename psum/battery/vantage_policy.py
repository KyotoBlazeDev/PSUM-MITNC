# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Read the Commercial Vantage battery WMI policy without changing it."""

from __future__ import annotations

from dataclasses import dataclass

POLICY_KEY = r"SOFTWARE\Policies\Lenovo\Commercial Vantage"
PREFIX = "feature.device-settings.power.wmi-battery"
SCHEDULE_TYPES = {0: "daily", 1: "weekly", 2: "monthly"}


@dataclass(frozen=True)
class VantageBatteryPolicy:
    enabled: bool | None = None
    schedule_type: str | None = None
    schedule_day: str | None = None
    schedule_time: str | None = None
    error: str | None = None

    def display(self) -> str:
        if self.error:
            return f"Vantage WMI policy: unavailable ({self.error})"
        if self.enabled is None:
            return "Vantage WMI policy: not configured"
        if not self.enabled:
            return "Vantage WMI policy: disabled"
        schedule = self.schedule_type or "schedule unknown"
        if schedule == "weekly" and self.schedule_day is not None:
            schedule += f" (day {self.schedule_day})"
        elif schedule == "monthly" and self.schedule_day is not None:
            schedule += f" (day {self.schedule_day})"
        if self.schedule_time:
            schedule += f" at {self.schedule_time}"
        return f"Vantage WMI policy: enabled; {schedule}. Vantage controls cache updates."


def read_vantage_battery_policy() -> VantageBatteryPolicy:
    try:
        import winreg
    except ImportError:
        return VantageBatteryPolicy(error="Windows registry unavailable")
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, POLICY_KEY) as key:
            def value(name: str) -> object | None:
                try:
                    return winreg.QueryValueEx(key, name)[0]
                except FileNotFoundError:
                    return None

            enabled = value(PREFIX)
            schedule_type = value(PREFIX + ".scheduletype")
            schedule_day = value(PREFIX + ".scheduleday")
            schedule_time = value(PREFIX + ".scheduletime")
    except FileNotFoundError:
        return VantageBatteryPolicy()
    except OSError as error:
        return VantageBatteryPolicy(error=str(error))
    try:
        enabled_value = None if enabled is None else bool(int(enabled))
    except (ValueError, TypeError):
        enabled_value = None
    try:
        schedule_label = SCHEDULE_TYPES.get(int(schedule_type), str(schedule_type)) if schedule_type is not None else None
    except (ValueError, TypeError):
        schedule_label = str(schedule_type)
    return VantageBatteryPolicy(
        enabled=enabled_value,
        schedule_type=schedule_label,
        schedule_day=None if schedule_day is None else str(schedule_day),
        schedule_time=None if schedule_time is None else str(schedule_time),
    )
