# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Text pages shared by the desktop Teletext views."""

from psum.battery.telemetry import BatteryTelemetry
from psum.battery.health import calculate_health
from psum.battery.charging_state import charging_state
from psum.battery.cell_voltage import estimate_cell_group_voltage

PAGES = ("P100 Status", "P101 Pack", "P102 Health", "P103 Messages")


def page_lines(page: int, t: BatteryTelemetry | None) -> list[str]:
    if t is None:
        return ["NO BATTERY READING", "F5 requests the main PSUM refresh."]
    def value(item, suffix=""):
        return "--" if item is None else f"{item}{suffix}"
    def energy(item):
        return value(round(item / 1000, 2) if item is not None else None, " Wh")
    health = calculate_health(t)
    if page == 100:
        return ["BATTERY STATUS", "", f"Reported charge   {value(t.charge_percent, '%')}",
                f"State             {charging_state(t).value}",
                f"Remaining energy  {energy(t.remaining_capacity_mwh)}",
                f"Runtime           {value(t.estimated_runtime_min, ' min')}", "",
                f"Gauge: {t.source}", "Energy: single pack when available"]
    if page == 101:
        return ["BATTERY PACK", "", f"Name: {value(t.name)}", f"Maker: {value(t.manufacturer)}",
                f"Device: {value(t.device_name)}", f"Chemistry: {value(t.chemistry)}",
                f"Design capacity   {energy(t.design_capacity_mwh)}",
                f"Full capacity     {energy(t.full_charge_capacity_mwh)}",
                f"Cycle count       {value(t.cycle_count)}", "", f"Source: {t.source}; missing = --"]
    if page == 102:
        estimate = estimate_cell_group_voltage(t)
        lines = ["BATTERY HEALTH", "", f"Health            {value(health.percent, '%')}",
                 f"Assessment        {health.label}", f"Wear              {value(health.wear_percent, '%')}",
                 f"Temperature       {value(t.temperature_c, ' C')}",
                 f"Pack voltage      {value(t.voltage_mv / 1000 if t.voltage_mv is not None else None, ' V')}", ""]
        if estimate.average_voltage_v is not None:
            lines += ["ESTIMATED group average:", f"{estimate.average_voltage_v:.3f} V = pack / inferred groups"]
            if estimate.reference_source and estimate.reference_source.startswith('Cached Lenovo'):
                lines += ["Cached Lenovo design reference:", "freshness unknown; part-code matched."]
        else:
            lines += ["Group average unavailable:", estimate.reason]
        return lines + ["Individual voltages/imbalance unknown."]
    return ["SYSTEM MESSAGES", "", health.uncertainty_reason or "", t.voltage_warning or "",
            t.per_battery_issue or "", "Read-only view of the main dashboard.",
            "F5 uses its existing telemetry worker.", "-- means unavailable.",
            "Estimated voltage is a PSUM heuristic;", "it does not assess battery safety."]
