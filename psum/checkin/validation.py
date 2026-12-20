# SPDX-License-Identifier: LicenseRef-MITNC-1.0
from __future__ import annotations

from .model import BatteryCheckIn, StoredBatteryInspection


def validate_checkin(checkin: BatteryCheckIn) -> list[str]:
    errors: list[str] = []
    if not checkin.battery_id.strip():
        errors.append("Battery identity is required.")
    if checkin.charge_percent is not None and not 0 <= checkin.charge_percent <= 100:
        errors.append("Charge must be between 0 and 100 percent.")
    if checkin.health_percent is not None and not 0 <= checkin.health_percent <= 100:
        errors.append("Health must be between 0 and 100 percent.")
    if len(checkin.note) > 500:
        errors.append("Note must be 500 characters or fewer.")
    return errors


def validate_stored_inspection(inspection: StoredBatteryInspection) -> list[str]:
    errors: list[str] = []
    if not inspection.profile_id.strip():
        errors.append("Battery profile is required.")
    if inspection.physically_inspected and any(
        value is None
        for value in (inspection.swelling, inspection.leakage, inspection.unusual_odor, inspection.unexpected_warmth)
    ):
        errors.append("Complete every physical condition question.")
    if inspection.charge_measured and inspection.charge_percent is None:
        errors.append("Enter the measured charge percentage.")
    if inspection.charge_percent is not None and not 0 <= inspection.charge_percent <= 100:
        errors.append("Charge must be between 0 and 100 percent.")
    if inspection.voltage_measured and inspection.voltage is None:
        errors.append("Enter the measured voltage.")
    if inspection.voltage is not None and inspection.voltage <= 0:
        errors.append("Voltage must be greater than zero.")
    hazard = any(value is True for value in (
        inspection.swelling, inspection.leakage,
        inspection.unusual_odor, inspection.unexpected_warmth,
    ))
    if hazard and (
        inspection.charge_measured or inspection.voltage_measured
        or inspection.charge_percent is not None or inspection.voltage is not None
    ):
        errors.append("Stop the check after a safety concern; do not record measurements.")
    return errors
