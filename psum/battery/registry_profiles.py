# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Read Lenovo Power Manager's retained battery profiles without modifying them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

try:
    import winreg
except ImportError:  # pragma: no cover - non-Windows development hosts
    winreg = None  # type: ignore[assignment]


LENOVO_PROFILE_PATH = r"SOFTWARE\WOW6432Node\Lenovo\PWRMGRV\ConfKeys\Data"


@dataclass(frozen=True, slots=True)
class RegistryBatteryProfile:
    """Cached values; is_current means slot-associated, not verified installed."""

    profile_id: str
    is_current: bool
    slot: str | None
    design_capacity_mwh: int | None
    full_charge_before_reset_mwh: int | None
    charge_start_percent: int | None
    charge_stop_percent: int | None
    charge_start_enabled: bool | None
    charge_stop_enabled: bool | None
    error_code: int | None

    @property
    def stored_health_percent(self) -> float | None:
        if not self.design_capacity_mwh or not self.full_charge_before_reset_mwh:
            return None
        return round(self.full_charge_before_reset_mwh / self.design_capacity_mwh * 100, 1)


class RegistryReader(Protocol):
    def child_names(self, path: str) -> list[str]: ...
    def values(self, path: str) -> dict[str, object]: ...


class WindowsRegistryReader:
    """Minimal HKLM reader; all handles are opened with KEY_READ only."""

    def child_names(self, path: str) -> list[str]:
        if winreg is None:
            return []
        names: list[str] = []
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_READ) as key:
                index = 0
                while True:
                    try:
                        names.append(winreg.EnumKey(key, index))
                        index += 1
                    except OSError:
                        break
        except OSError:
            return []
        return names

    def values(self, path: str) -> dict[str, object]:
        if winreg is None:
            return {}
        result: dict[str, object] = {}
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_READ) as key:
                index = 0
                while True:
                    try:
                        name, value, _ = winreg.EnumValue(key, index)
                        result[name] = value
                        index += 1
                    except OSError:
                        break
        except OSError:
            return {}
        return result


def read_battery_profiles(reader: RegistryReader | None = None) -> list[RegistryBatteryProfile]:
    source = reader or WindowsRegistryReader()
    children = source.child_names(LENOVO_PROFILE_PATH)
    current_slots: dict[str, str] = {}
    for child in children:
        if not child.lower().startswith("battery"):
            continue
        values = source.values(f"{LENOVO_PROFILE_PATH}\\{child}")
        barcode = _text(values.get("Barcode Number"))
        if barcode:
            current_slots[barcode.casefold()] = child

    profiles: list[RegistryBatteryProfile] = []
    for child in children:
        values = source.values(f"{LENOVO_PROFILE_PATH}\\{child}")
        design = _positive_int(values.get("DesignCapacity"))
        full = _positive_int(values.get("FullChargeCapacityBeforeGaugeReset"))
        if design is None and full is None:
            continue
        slot = current_slots.get(child.casefold())
        profiles.append(
            RegistryBatteryProfile(
                profile_id=child,
                is_current=slot is not None,
                slot=slot,
                design_capacity_mwh=design,
                full_charge_before_reset_mwh=full,
                charge_start_percent=_percent(values.get("ChargeStartPercentage")),
                charge_stop_percent=_percent(values.get("ChargeStopPercentage")),
                charge_start_enabled=_flag(values.get("ChargeStartControl")),
                charge_stop_enabled=_flag(values.get("ChargeStopControl")),
                error_code=_nonnegative_int(values.get("ErrorCode")),
            )
        )
    return sorted(profiles, key=lambda profile: (not profile.is_current, profile.profile_id.casefold()))


def current_profile(profiles: list[RegistryBatteryProfile]) -> RegistryBatteryProfile | None:
    return next((profile for profile in profiles if profile.is_current), None)


def _text(value: object) -> str | None:
    text = "" if value is None else str(value).strip()
    return text or None


def _positive_int(value: object) -> int | None:
    number = _nonnegative_int(value)
    return number if number and number > 0 else None


def _nonnegative_int(value: object) -> int | None:
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _percent(value: object) -> int | None:
    number = _nonnegative_int(value)
    return number if number is not None and number <= 100 else None


def _flag(value: object) -> bool | None:
    number = _nonnegative_int(value)
    return None if number is None else number == 1
