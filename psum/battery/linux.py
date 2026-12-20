# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Read Linux power supplies through the kernel's read-only sysfs interface."""

from dataclasses import dataclass, replace
from pathlib import Path

from .telemetry import BatteryTelemetry, _checked_voltage

LINUX_POWER_SOURCE = "Linux power_supply"
ACPI_DESIGN_VOLTAGE_SOURCE = "Linux ACPI nominal design voltage"
SYSFS_ROOT = Path("/sys/class/power_supply")


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip() or None
    except OSError:
        return None


@dataclass(frozen=True)
class _Supply:
    path: Path

    def text(self, attribute: str) -> str | None:
        return _read(self.path / attribute)

    def integer(self, attribute: str) -> int | None:
        try:
            value = self.text(attribute)
            return int(value) if value is not None else None
        except ValueError:
            return None

    def positive(self, attribute: str) -> int | None:
        value = self.integer(attribute)
        return value if value is not None and value > 0 else None

    def percent(self, attribute: str) -> int | None:
        value = self.integer(attribute)
        return value if value is not None and 0 <= value <= 100 else None

    def energy(self, suffix: str, reference_uv: int | None) -> tuple[float | None, str | None]:
        attribute = f"energy_{suffix}"
        energy = self.integer(attribute)
        if energy is not None and (energy > 0 or energy == 0 and suffix == "now"):
            return energy / 1000, f"{LINUX_POWER_SOURCE} {attribute}"
        attribute = f"charge_{suffix}"
        charge = self.integer(attribute)
        if (reference_uv and charge is not None
                and (charge > 0 or charge == 0 and suffix == "now")):
            return charge * reference_uv / 1_000_000_000, (
                f"{LINUX_POWER_SOURCE} estimate from {attribute} × voltage_min_design"
            )
        return None, None

    def battery(self) -> BatteryTelemetry:
        status = self.text("status")
        reference_uv = self.positive("voltage_min_design")
        design_source_label = None
        if reference_uv is not None:
            design_source_label = f"{LINUX_POWER_SOURCE} voltage_min_design"
            # The ACPI battery driver exposes _BIF/_BIX nominal voltage under this name.
            try:
                driver = (self.path / "device" / "driver").resolve(strict=True)
            except (OSError, RuntimeError):
                driver = None
            if driver is not None and driver.parts[-4:] == ("bus", "acpi", "drivers", "battery"):
                design_source_label = ACPI_DESIGN_VOLTAGE_SOURCE
        maximum_uv = self.positive("voltage_max_design")
        voltage_range_mv = None
        if (reference_uv is not None and maximum_uv is not None
                and design_source_label != ACPI_DESIGN_VOLTAGE_SOURCE):
            low_mv = round(reference_uv / 1000)
            high_mv = round(maximum_uv / 1000)
            if 0 < low_mv < high_mv:
                voltage_range_mv = (low_mv, high_mv)
        live_uv = self.integer("voltage_now")
        reported_mv = round(live_uv / 1000) if live_uv is not None else None
        voltage_mv, voltage_warning = _checked_voltage(reported_mv, None)
        remaining, remaining_source = self.energy("now", reference_uv)
        full, full_source = self.energy("full", reference_uv)
        design, design_source = self.energy("full_design", reference_uv)
        reported_charge = self.percent("capacity")
        charge_now, charge_full = self.integer("charge_now"), self.positive("charge_full")
        if reported_charge is None:
            if charge_now is not None and charge_full and 0 <= charge_now <= charge_full:
                reported_charge = round(100 * charge_now / charge_full)
            elif remaining is not None and full and remaining <= full:
                reported_charge = round(100 * remaining / full)
        power = self.integer("power_now")
        current = self.integer("current_now")
        if power is None and current is not None and voltage_mv is not None:
            power = round(current * voltage_mv / 1000)
        rate = None
        if power is not None and status in {"Charging", "Discharging"}:
            rate = round(abs(power) / 1000)
            if status == "Discharging":
                rate = -rate
        runtime = None
        if status == "Discharging":
            runtime = self.positive("time_to_empty_now")
            if runtime is None and remaining is not None and rate is not None and rate < 0:
                runtime = round(3600 * remaining / -rate)
        model = self.text("model_name")
        cycles = self.integer("cycle_count")
        temp = self.integer("temp")
        charging = {"Charging": True, "Discharging": False, "Not charging": False, "Full": False}
        return BatteryTelemetry(
            source=LINUX_POWER_SOURCE,
            battery_present=True,
            name=model or self.path.name,
            device_name=model,
            device_id=self.text("serial_number") or self.path.name,
            manufacturer=self.text("manufacturer"),
            chemistry=self.text("technology"),
            charge_percent=reported_charge,
            estimated_runtime_min=runtime // 60 if runtime is not None else None,
            status=status,
            charging=charging.get(status),
            design_capacity_mwh=round(design) if design is not None else None,
            full_charge_capacity_mwh=round(full) if full is not None else None,
            remaining_capacity_mwh=round(remaining) if remaining is not None else None,
            design_capacity_source=design_source,
            full_charge_capacity_source=full_source,
            remaining_capacity_source=remaining_source,
            cycle_count=cycles if cycles is not None and cycles >= 0 else None,
            cycle_count_source=f"{LINUX_POWER_SOURCE} cycle_count" if cycles is not None and cycles >= 0 else None,
            voltage_mv=voltage_mv,
            reported_voltage_mv=reported_mv,
            voltage_warning=voltage_warning,
            pack_voltage_range_mv=voltage_range_mv,
            design_voltage_mv=round(reference_uv / 1000) if reference_uv else None,
            design_voltage_source=design_source_label,
            temperature_c=temp / 10 if temp is not None and -500 <= temp <= 1500 else None,
            rate_mw=rate,
            charge_control_start_percent=self.percent("charge_control_start_threshold"),
            charge_control_end_percent=self.percent("charge_control_end_threshold"),
        )


class LinuxBatteryProvider:
    def __init__(self, root: Path = SYSFS_ROOT) -> None:
        self.root = root

    def _scan(self) -> tuple[list[BatteryTelemetry], bool | None, bool | None]:
        packs = []
        online = []
        presence_known = True
        for path in sorted(self.root.iterdir()):
            supply = _Supply(path)
            kind = supply.text("type")
            if kind is None:
                presence_known = False
                continue
            scope = supply.text("scope")
            if scope == "Device":
                continue
            if kind == "Battery":
                if supply.integer("present") != 0:
                    packs.append(supply.battery())
            elif kind != "UPS":
                connected = supply.integer("online")
                if connected in (0, 1):
                    online.append(bool(connected))
        present = True if packs else False if presence_known else None
        ac = any(online) if online else None
        return packs, ac, present

    def batteries(self) -> list[BatteryTelemetry]:
        """Return individual packs for the PMI inventory."""
        packs, _, _ = self._scan()
        return packs

    def read(self) -> BatteryTelemetry:
        packs, ac, present = self._scan()
        if len(packs) == 1:
            return replace(packs[0], ac_connected=ac)
        if not packs:
            return BatteryTelemetry(source=LINUX_POWER_SOURCE, ac_connected=ac, battery_present=present)

        charge = None
        if all(pack.charge_percent is not None and pack.full_charge_capacity_mwh for pack in packs):
            full = sum(pack.full_charge_capacity_mwh for pack in packs)
            charge = round(sum(pack.charge_percent * pack.full_charge_capacity_mwh for pack in packs) / full)
        charging = None
        if any(pack.charging is True for pack in packs):
            charging = True
        elif all(pack.charging is False for pack in packs):
            charging = False
        statuses = {pack.status for pack in packs}
        return BatteryTelemetry(
            source=LINUX_POWER_SOURCE,
            battery_present=True,
            charge_percent=charge,
            ac_connected=ac,
            charging=charging,
            status=statuses.pop() if len(statuses) == 1 else None,
            per_battery_issue="Multiple system batteries detected. Individual pack readings are withheld.",
        )
