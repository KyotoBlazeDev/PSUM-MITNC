# SPDX-License-Identifier: LicenseRef-MITNC-1.0
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class BatteryLifecycle(str, Enum):
    INSTALLED = "Installed"
    STORED = "Stored"
    ATTENTION_REQUIRED = "Attention required"
    RETIRED = "Retired"
    RECYCLED = "Recycled"
    UNKNOWN_HISTORICAL = "Unknown historical profile"


@dataclass(frozen=True, slots=True)
class BatteryCheckIn:
    recorded_at: datetime
    battery_id: str
    charge_percent: int | None
    state: str
    health_percent: float | None
    cycle_count: int | None
    note: str = ""
    id: int | None = None
    evidence_id: str | None = None


@dataclass(frozen=True, slots=True)
class StoredBatteryInspection:
    profile_id: str
    checked_at: datetime
    physically_inspected: bool
    swelling: bool | None
    leakage: bool | None
    unusual_odor: bool | None
    unexpected_warmth: bool | None
    charge_measured: bool
    voltage_measured: bool
    charge_percent: int | None = None
    voltage: float | None = None
    id: int | None = None
    evidence_id: str | None = None

    @property
    def result(self) -> str:
        if not self.physically_inspected:
            return "CHECK INCOMPLETE"
        if any(value is True for value in (self.swelling, self.leakage, self.unusual_odor, self.unexpected_warmth)):
            return "STOP CHECK"
        return "CHECK COMPLETE"
