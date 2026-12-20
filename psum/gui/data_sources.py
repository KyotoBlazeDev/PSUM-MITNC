# SPDX-License-Identifier: LicenseRef-MITNC-1.0
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from psum.battery.linux import LINUX_POWER_SOURCE
from psum.battery.charging_state import charging_state
from psum.battery.cell_voltage import cell_group_voltage_label
from psum.battery.registry_profiles import current_profile
from psum.battery.telemetry import BatteryTelemetry
from psum.checkin.storage import CheckInStorage


class BatteryDataSources(ttk.Frame):
    """Present battery values alongside their actual provider and freshness class."""

    def __init__(self, master: tk.Misc, storage: CheckInStorage) -> None:
        super().__init__(master, padding=16)
        self.storage = storage
        ttk.Label(self, text="BATTERY DATA SOURCES", style="Heading.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 10)
        )
        self.table = ttk.Treeview(
            self, columns=("field", "value", "source"), show="headings", height=13
        )
        for column, title, width in (
            ("field", "Field", 190), ("value", "Value", 340), ("source", "Source", 300)
        ):
            self.table.heading(column, text=title)
            self.table.column(column, width=width, anchor="w")
        self.table.grid(row=1, column=0, columnspan=3, sticky="nsew")
        horizontal_scroll = ttk.Scrollbar(self, orient="horizontal", command=self.table.xview)
        horizontal_scroll.grid(row=2, column=0, columnspan=3, sticky="ew")
        self.table.configure(xscrollcommand=horizontal_scroll.set)
        self.rowconfigure(1, weight=1)
        self.columnconfigure(2, weight=1)

    def update_telemetry(self, telemetry: BatteryTelemetry) -> None:
        self.table.delete(*self.table.get_children())
        profile = current_profile(list(telemetry.registry_profiles))
        threshold = _threshold(profile)
        rows = (
            ("Battery matching", telemetry.per_battery_issue or "No conflicting rows", "WMI device identities"),
            ("Charge", _percent(telemetry.charge_percent), "Windows battery status"),
            ("Remaining capacity", _wh(telemetry.remaining_capacity_mwh), "Windows WMI BatteryStatus"),
            ("Voltage", _volts(telemetry.voltage_mv), "Windows WMI BatteryStatus"),
            ("Reported voltage", _volts(telemetry.reported_voltage_mv), telemetry.voltage_warning or "Windows WMI BatteryStatus; accepted"),
            ("Design voltage", _volts(telemetry.design_voltage_mv), telemetry.design_voltage_source or "Unavailable from Windows WMI BatteryStaticData"),
            ("Lenovo design reference", _volts(telemetry.lenovo_design_reference_mv), telemetry.lenovo_design_reference_source or telemetry.lenovo_design_reference_issue or "Unavailable"),
            ("Average series-group voltage", cell_group_voltage_label(telemetry), "PSUM estimate; individual voltages and imbalance unknown"),
            ("Temperature", _temperature(telemetry.temperature_c), "Windows WMI BatteryTemperature"),
            ("State", charging_state(telemetry).value, "Windows battery status"),
            ("Rate", _rate(telemetry.rate_mw), "Windows WMI BatteryStatus"),
            ("", "", ""),
            ("Design capacity", _wh(telemetry.design_capacity_mwh), telemetry.design_capacity_source or "Unavailable"),
            ("Full charge", _wh(telemetry.full_charge_capacity_mwh), telemetry.full_charge_capacity_source or "Unavailable"),
            ("Cycle count", _plain(telemetry.cycle_count), telemetry.cycle_count_source or "Unavailable"),
            ("", "", ""),
            ("Cached slot barcode", profile.profile_id if profile else "Unavailable", "Lenovo cache; freshness unknown"),
            ("FRU", _fru(telemetry.name), "Lenovo battery identity"),
            ("Cached threshold", threshold, "Lenovo cache; freshness unknown"),
        )
        if telemetry.source == LINUX_POWER_SOURCE:
            sources = {
                "Remaining capacity": telemetry.remaining_capacity_source or "Unavailable",
                "Voltage": "Linux power_supply voltage_now",
                "Reported voltage": telemetry.voltage_warning or "Linux power_supply voltage_now",
                "Design voltage": telemetry.design_voltage_source or "Unavailable",
                "Temperature": "Linux power_supply temp",
            }
            rows = tuple(
                (field, value, sources.get(field, telemetry.source if "WMI" in source or "Windows" in source else source))
                for field, value, source in rows
                if field not in {"Cached slot barcode", "FRU", "Cached threshold"}
            ) + (
                ("Charge start threshold", _percent(telemetry.charge_control_start_percent),
                 "Linux power_supply charge_control_start_threshold"),
                ("Charge end threshold", _percent(telemetry.charge_control_end_percent),
                 "Linux power_supply charge_control_end_threshold"),
            )
        for field, value, source in rows:
            self.table.insert("", "end", values=(field, value, source))


def _plain(value: object | None) -> str:
    return "Unavailable" if value is None else str(value)


def _percent(value: int | None) -> str:
    return "Unavailable" if value is None else f"{value}%"


def _wh(value: int | None) -> str:
    return "Unavailable" if value is None else f"{value / 1000:.2f} Wh"


def _volts(value: int | None) -> str:
    return "Unavailable" if value is None else f"{value / 1000:.2f} V"


def _temperature(value: float | None) -> str:
    return "Unavailable" if value is None else f"{value:.1f} °C"


def _rate(value: int | None) -> str:
    if value is None:
        return "Unavailable"
    direction = "discharge" if value < 0 else "charge"
    return f"{abs(value) / 1000:.2f} W ({direction})"


def _fru(name: str | None) -> str:
    if not name:
        return "Unavailable"
    return name[4:] if name.upper().startswith("LNV-") else name


def _threshold(profile: object | None) -> str:
    if profile is None:
        return "Unavailable"
    start = getattr(profile, "charge_start_percent", None)
    stop = getattr(profile, "charge_stop_percent", None)
    if start is None and stop is None:
        return "Unavailable"
    def flag(value: bool | None) -> str:
        return "unknown" if value is None else "enabled" if value else "disabled"

    return (
        f"Start {_percent(start)} ({flag(getattr(profile, 'charge_start_enabled', None))}); "
        f"stop {_percent(stop)} ({flag(getattr(profile, 'charge_stop_enabled', None))}); cached"
    )
