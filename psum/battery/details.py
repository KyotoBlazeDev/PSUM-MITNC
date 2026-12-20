# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Display rows for a battery reading and its data sources."""

from psum.battery.linux import LINUX_POWER_SOURCE
from psum.battery.health import calculate_health
from psum.battery.telemetry import BatteryTelemetry
from psum.battery.charging_state import charging_state
from psum.battery.cell_voltage import cell_group_voltage_label


def detail_rows(t: BatteryTelemetry) -> list[tuple[str, str, str]]:
    health = calculate_health(t)
    def show(value, suffix=""):
        return "Unavailable" if value is None else f"{value}{suffix}"
    def energy(value):
        return "Unavailable" if value is None else f"{value:g} mWh ({value / 1000:.2f} Wh)"
    rows = [
        ("Battery name", show(t.name), "Windows WMI Win32_Battery"),
        ("Device name / reported part code", show(t.device_name), "Windows WMI BatteryStaticData; not a verified FRU"),
        ("Manufacturer", show(t.manufacturer), "Windows WMI BatteryStaticData"),
        ("Chemistry", show(t.chemistry), "Windows WMI BatteryStaticData"),
        ("Firmware", show(t.firmware_version), "Not exposed by current Windows collector"),
        ("Reported charge", show(t.charge_percent, "%"), "Windows API; aggregate system gauge"),
        ("Power state", charging_state(t).value, "Windows API + WMI"),
        ("Remaining energy", energy(t.remaining_capacity_mwh), "Windows WMI BatteryStatus"),
        ("Full charge capacity", energy(t.full_charge_capacity_mwh), t.full_charge_capacity_source or "Unavailable"),
        ("Design capacity", energy(t.design_capacity_mwh), t.design_capacity_source or "Unavailable"),
        ("Capacity health", show(health.percent, "%") if health.percent is not None else health.label,
         health.uncertainty_reason or "Derived: full / design capacity"),
        ("Capacity wear", show(health.wear_percent, "%"), "Derived: 100 - capacity health"),
        ("Warning energy level", energy(t.default_alert2_mwh), "Manufacturer DefaultAlert2; not a Windows notification setting"),
        ("Low energy level", energy(t.default_alert1_mwh), "Manufacturer DefaultAlert1; not a Windows notification setting"),
        ("Capacity units", "Relative; energy values withheld" if t.relative_capacity_units else "mWh when reported", "Windows WMI BatteryStaticData capabilities"),
        ("Cycle count", show(t.cycle_count), t.cycle_count_source or "Unavailable"),
        ("Voltage", show(t.voltage_mv / 1000 if t.voltage_mv is not None else None, " V"), t.voltage_warning or "Windows WMI BatteryStatus"),
        ("Design voltage", show(t.design_voltage_mv / 1000 if t.design_voltage_mv is not None else None, " V"), t.design_voltage_source or "Unavailable from Windows WMI BatteryStaticData"),
        ("Lenovo design reference", show(t.lenovo_design_reference_mv / 1000 if t.lenovo_design_reference_mv is not None else None, " V"), t.lenovo_design_reference_source or t.lenovo_design_reference_issue or "Unavailable"),
        ("Average series-group voltage", cell_group_voltage_label(t), "Estimated: pack / inferred series count; individual voltages and imbalance unknown"),
        ("Temperature", show(t.temperature_c, " °C"), "Windows WMI BatteryTemperature"),
        ("Battery matching", t.per_battery_issue or "No conflicting WMI rows detected", "Windows WMI; not physical identity verification"),
    ]
    if t.source == LINUX_POWER_SOURCE:
        overrides = {
            "Device name / reported part code": "Linux power_supply model_name",
            "Remaining energy": t.remaining_capacity_source or "Unavailable",
            "Design voltage": t.design_voltage_source or "Unavailable",
            "Voltage": t.voltage_warning or "Linux power_supply voltage_now",
        }
        rows = [
            (field, "Single pack readings" if field == "Battery matching" and not t.per_battery_issue else value,
             overrides.get(field, t.source if "Windows" in source else source))
            for field, value, source in rows
        ]
    return rows
