# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Read-only metrics derived from saved Lenovo snapshots."""

import re

from psum.battery.lenovo_snapshot import LenovoBatterySnapshot


def _number(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = re.search(r"[-+]?\d+(?:[.,]\d+)?", str(value))
    if not match:
        return None
    return float(match.group().replace(",", "."))


def gauge_values(data: dict[str, object]) -> list[tuple[str, str, float | None, float]]:
    charge = _number(data.get("RemainingPercentage"))
    full = _number(data.get("FullChargeCapacity"))
    design = _number(data.get("DesignCapacity"))
    health = 100 * full / design if full is not None and design and design > 0 else None
    voltage = _number(data.get("Voltage"))
    temperature = _number(data.get("Temperature"))
    return [
        ("CHARGE %", f"{charge:g}%" if charge is not None else "--", charge, 100),
        ("CAPACITY %", f"{health:.1f}%" if health is not None else "--", health, 100),
        ("VOLTS", f"{voltage:g} V" if voltage is not None else "--", voltage, 20),
        ("TEMP C", f"{temperature:g} C" if temperature is not None else "--", temperature, 60),
    ]


def battery_key(data: dict[str, object]) -> str | None:
    barcode = str(data.get("BarCode") or "").strip()
    if barcode:
        return "barcode:" + barcode.casefold()
    battery_id = str(data.get("BatteryID") or "").strip()
    return "battery-id:" + battery_id.casefold() if battery_id else None


def trend_points(
    snapshots: list[LenovoBatterySnapshot], selected: LenovoBatterySnapshot
) -> list[tuple[str, float | None, float | None]]:
    key = battery_key(selected.data)
    if key is None:
        return []
    points = []
    for snapshot in sorted(snapshots, key=lambda item: item.captured_at):
        if battery_key(snapshot.data) != key:
            continue
        full = _number(snapshot.data.get("FullChargeCapacity"))
        design = _number(snapshot.data.get("DesignCapacity"))
        health = 100 * full / design if full is not None and design and design > 0 else None
        cycles = _number(snapshot.data.get("CycleCount"))
        points.append((snapshot.captured_at.date().isoformat(), health, cycles))
    return points


def significant_snapshot_changes(
    snapshots: list[LenovoBatterySnapshot],
) -> dict[int, tuple[str, ...]]:
    """Compare the newest saved observation with the previous one per battery."""
    by_battery: dict[str, list[LenovoBatterySnapshot]] = {}
    for snapshot in snapshots:
        key = battery_key(snapshot.data)
        if key is not None:
            by_battery.setdefault(key, []).append(snapshot)
    changes: dict[int, tuple[str, ...]] = {}
    for observations in by_battery.values():
        observations.sort(key=lambda item: item.captured_at, reverse=True)
        if len(observations) < 2:
            continue
        current, previous = observations[:2]
        findings = []
        current_full = _number(current.data.get("FullChargeCapacity"))
        current_design = _number(current.data.get("DesignCapacity"))
        previous_full = _number(previous.data.get("FullChargeCapacity"))
        previous_design = _number(previous.data.get("DesignCapacity"))
        if (current_full is not None and current_design is not None and current_design > 0
                and previous_full is not None and previous_design is not None
                and previous_design > 0):
            delta = 100 * current_full / current_design - 100 * previous_full / previous_design
            if abs(delta) >= 5:
                findings.append(f"capacity ratio {delta:+.1f} points")
        current_cycles = _number(current.data.get("CycleCount"))
        previous_cycles = _number(previous.data.get("CycleCount"))
        if current_cycles is not None and previous_cycles is not None:
            delta_cycles = current_cycles - previous_cycles
            if abs(delta_cycles) >= 50:
                findings.append(f"cycle count {delta_cycles:+g}")
        if findings:
            changes[current.id] = tuple(findings)
    return changes
