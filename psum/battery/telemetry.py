# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Read aggregate Windows power status and optional per-battery WMI data."""

from __future__ import annotations

import ctypes
import json
import subprocess
from dataclasses import dataclass
from typing import Callable

from .registry_profiles import RegistryBatteryProfile, current_profile, read_battery_profiles


UNKNOWN_BYTE = 255
UNKNOWN_SECONDS = 0xFFFFFFFF


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = [
        ("ac_line_status", ctypes.c_ubyte),
        ("battery_flag", ctypes.c_ubyte),
        ("battery_percent", ctypes.c_ubyte),
        ("battery_saver", ctypes.c_ubyte),
        ("battery_life_seconds", ctypes.c_ulong),
        ("battery_full_life_seconds", ctypes.c_ulong),
    ]


@dataclass(frozen=True, slots=True)
class BatteryTelemetry:
    name: str | None = None
    device_id: str | None = None
    manufacturer: str | None = None
    charge_percent: int | None = None
    estimated_runtime_min: int | None = None
    battery_status: int | None = None
    status: str | None = None
    ac_connected: bool | None = None
    charging: bool | None = None
    battery_saver: bool | None = None
    design_capacity_mwh: int | None = None
    full_charge_capacity_mwh: int | None = None
    cycle_count: int | None = None
    remaining_capacity_mwh: int | None = None
    voltage_mv: int | None = None
    reported_voltage_mv: int | None = None
    design_voltage_mv: int | None = None
    design_voltage_source: str | None = None
    voltage_warning: str | None = None
    temperature_c: float | None = None
    rate_mw: int | None = None
    design_capacity_source: str | None = None
    full_charge_capacity_source: str | None = None
    cycle_count_source: str | None = None
    registry_profile_id: str | None = None
    registry_profiles: tuple[RegistryBatteryProfile, ...] = ()
    per_battery_issue: str | None = None
    confirmed_charging_pause: bool = False
    chemistry: str | None = None
    device_name: str | None = None
    firmware_version: str | None = None
    default_alert1_mwh: int | None = None
    default_alert2_mwh: int | None = None
    relative_capacity_units: bool = False
    lenovo_design_reference_mv: int | None = None
    lenovo_design_reference_source: str | None = None
    lenovo_design_reference_issue: str | None = None
    source: str = "Windows API + WMI"
    battery_present: bool | None = None
    remaining_capacity_source: str | None = None
    charge_control_start_percent: int | None = None
    charge_control_end_percent: int | None = None
    pack_voltage_range_mv: tuple[int, int] | None = None


def _run_powershell(script: str) -> str:
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (subprocess.TimeoutExpired, OSError):
        # WMI enrichment is optional; the Windows power API still supplies
        # charge, AC state, and runtime when a query stalls or is unavailable.
        return ""
    if completed.returncode != 0:
        return ""
    return completed.stdout.strip()


def _json_rows(raw: str) -> list[dict[str, object]]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if isinstance(value, dict):
        return [value]
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _per_battery_issue(groups: list[list[dict[str, object]]]) -> str | None:
    if any(len(rows) > 1 for rows in groups):
        return "Multiple batteries detected; per-battery readings are hidden"
    names = {
        name.casefold()
        for rows in groups[1:]
        for row in rows
        if (name := _text(row.get("InstanceName")))
    }
    if len(names) > 1:
        return "Battery WMI identities disagree; per-battery readings are hidden"
    return None


def _positive_int(value: object) -> int | None:
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if number > 0 and number != UNKNOWN_SECONDS else None


def _checked_voltage(reported_mv: int | None, design_mv: int | None) -> tuple[int | None, str | None]:
    """Reject implausible live voltage while retaining it as reported evidence."""
    if reported_mv is None:
        return None, None
    if not 0 < reported_mv < 100_000:
        return None, f"Reported voltage {reported_mv / 1000:.2f} V is invalid"
    if design_mv:
        ratio = reported_mv / design_mv
        if ratio < 0.70 or ratio > 1.30:
            return None, (
                f"Reported voltage {reported_mv / 1000:.2f} V differs greatly from "
                f"design voltage {design_mv / 1000:.2f} V"
            )
    return reported_mv, None


def _temperature_c(value: object) -> float | None:
    """WMI BatteryTemperature is reported in tenths of kelvin."""
    try:
        kelvin_tenths = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    celsius = kelvin_tenths / 10 - 273.15
    return round(celsius, 1) if -50 <= celsius <= 150 else None


class WindowsBatteryProvider:
    """Collect battery data while tolerating unsupported firmware fields."""

    def __init__(self, command_runner: Callable[[str], str] = _run_powershell) -> None:
        self._command_runner = command_runner

    def read(self) -> BatteryTelemetry:
        system = self._read_system_status()
        profiles = read_battery_profiles()
        installed_profile = current_profile(profiles)
        dynamic_rows = self._query(
            "Get-CimInstance -Namespace root/wmi BatteryStatus -ErrorAction SilentlyContinue | "
            "Select-Object InstanceName,Tag,RemainingCapacity,Voltage,ChargeRate,DischargeRate,PowerOnline,Charging,Discharging | "
            "ConvertTo-Json -Compress"
        )
        win32_rows = self._query(
            "Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | "
            "Select-Object Name,DeviceID,BatteryStatus,Status | ConvertTo-Json -Compress"
        )
        capacity_rows = self._query(
            "Get-CimInstance -Namespace root/wmi BatteryFullChargedCapacity -ErrorAction SilentlyContinue | "
            "Select-Object InstanceName,Tag,FullChargedCapacity | ConvertTo-Json -Compress"
        )
        cycle_rows = self._query(
            "Get-CimInstance -Namespace root/wmi BatteryCycleCount -ErrorAction SilentlyContinue | "
            "Select-Object InstanceName,Tag,CycleCount | ConvertTo-Json -Compress"
        )
        temperature_rows = self._query(
            "Get-CimInstance -Namespace root/wmi BatteryTemperature -ErrorAction SilentlyContinue | "
            "Select-Object InstanceName,Tag,Temperature | ConvertTo-Json -Compress"
        )
        # BatteryStaticData can fail through CIM with "Generic failure" while
        # legacy WMI succeeds. _run_powershell uses Windows PowerShell 5.1.
        static_rows = self._query(
            "Get-WmiObject -Namespace root/wmi -Class BatteryStaticData -ErrorAction SilentlyContinue | "
            "Select-Object InstanceName,Tag,DesignedCapacity,DesignedVoltage,DesignVoltage,ManufactureName,DeviceName,Chemistry,Capabilities,DefaultAlert1,DefaultAlert2 | ConvertTo-Json -Compress"
        )
        groups = [win32_rows, dynamic_rows, capacity_rows, cycle_rows, static_rows, temperature_rows]
        issue = _per_battery_issue(groups)
        win32, dynamic, capacities, cycles, static, temperature = (
            (rows[0] if rows else {}) if issue is None else {} for rows in groups
        )
        design_from_wmi = _positive_int(static.get("DesignedCapacity"))
        relative_units = bool((_positive_int(static.get("Capabilities")) or 0) & 0x40000000)
        # The Lenovo slot mapping and capacities are cached and may be stale.
        # Never mix an unverified cached capacity into live health calculations.
        design_capacity = design_from_wmi
        full_charge_capacity = _positive_int(capacities.get("FullChargedCapacity"))
        if relative_units:
            design_capacity = full_charge_capacity = None
        cycle_count = _positive_int(cycles.get("CycleCount"))
        design_voltage = None
        design_voltage_source = None
        for property_name in ("DesignedVoltage", "DesignVoltage"):
            value = _positive_int(static.get(property_name))
            if value is not None:
                design_voltage = value
                design_voltage_source = f"Windows WMI BatteryStaticData.{property_name}"
                break
        reported_voltage = _positive_int(dynamic.get("Voltage"))
        voltage, voltage_warning = _checked_voltage(reported_voltage, design_voltage)
        return BatteryTelemetry(
            name=_text(win32.get("Name")),
            device_id=_text(win32.get("DeviceID")),
            manufacturer=_text(static.get("ManufactureName")),
            charge_percent=system["charge_percent"],
            estimated_runtime_min=system["runtime_min"],
            battery_status=_positive_int(win32.get("BatteryStatus")),
            status=_text(win32.get("Status")),
            ac_connected=system["ac_connected"],
            charging=system["charging"],
            battery_saver=system["battery_saver"],
            design_capacity_mwh=design_capacity,
            full_charge_capacity_mwh=full_charge_capacity,
            cycle_count=cycle_count,
            remaining_capacity_mwh=None if relative_units else _nonnegative_int(dynamic.get("RemainingCapacity")),
            voltage_mv=voltage,
            reported_voltage_mv=reported_voltage,
            design_voltage_mv=design_voltage,
            design_voltage_source=design_voltage_source,
            voltage_warning=voltage_warning,
            temperature_c=_temperature_c(temperature.get("Temperature")),
            rate_mw=_battery_rate(dynamic.get("ChargeRate"), dynamic.get("DischargeRate")),
            design_capacity_source=(
                "Windows battery static data" if design_capacity
                else None
            ),
            full_charge_capacity_source=(
                "Windows battery static data" if full_charge_capacity else None
            ),
            cycle_count_source="Windows battery static data" if cycle_count else None,
            registry_profile_id=installed_profile.profile_id if installed_profile and issue is None else None,
            registry_profiles=tuple(profiles),
            per_battery_issue=issue,
            chemistry=_chemistry(static.get("Chemistry")),
            device_name=_text(static.get("DeviceName")),
            default_alert1_mwh=None if relative_units else _nonnegative_int(static.get("DefaultAlert1")),
            default_alert2_mwh=None if relative_units else _nonnegative_int(static.get("DefaultAlert2")),
            relative_capacity_units=relative_units,
        )

    def _query(self, script: str) -> list[dict[str, object]]:
        return _json_rows(self._command_runner(script))

    @staticmethod
    def _read_system_status() -> dict[str, int | bool | None]:
        status = _SystemPowerStatus()
        try:
            success = ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status))
        except (AttributeError, OSError):
            success = False
        if not success:
            return {"charge_percent": None, "runtime_min": None, "ac_connected": None,
                    "charging": None, "battery_saver": None}
        return {
            "charge_percent": int(status.battery_percent) if status.battery_percent <= 100 else None,
            "runtime_min": None if status.battery_life_seconds == UNKNOWN_SECONDS else int(status.battery_life_seconds // 60),
            "ac_connected": status.ac_line_status == 1 if status.ac_line_status in (0, 1) else None,
            "charging": None if status.battery_flag == UNKNOWN_BYTE or status.battery_flag & 128 else bool(status.battery_flag & 8),
            "battery_saver": status.battery_saver == 1 if status.battery_saver in (0, 1) else None,
        }


def _text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _nonnegative_int(value: object) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if 0 <= number < UNKNOWN_SECONDS else None


def _chemistry(value: object) -> str | None:
    if value is None:
        return None
    try:
        text = int(value).to_bytes(4, "little").decode("ascii").strip("\x00 ")
    except (ValueError, TypeError, OverflowError, UnicodeDecodeError):
        text = str(value).strip()
    return {"LION": "Lithium-ion", "LiP": "Lithium-polymer", "NiMH": "NiMH",
            "NiCd": "NiCd", "PbAc": "Lead acid"}.get(text, text or None)


def _battery_rate(charge_value: object, discharge_value: object) -> int | None:
    """Return positive charging or negative discharging power in mW."""
    charge = _rate_int(charge_value)
    discharge = _rate_int(discharge_value)
    if charge is not None and charge > 0:
        return charge
    if discharge is not None and discharge > 0:
        return -discharge
    return None


def _rate_int(value: object) -> int | None:
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return None if number in (0, UNKNOWN_SECONDS) else number
