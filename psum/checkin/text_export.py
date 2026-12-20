# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Human-readable exports of saved PSUM evidence."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tkinter import Misc

from .model import BatteryCheckIn, StoredBatteryInspection


def render_checkin_text(checkin: BatteryCheckIn) -> str:
    return "\n".join((
        "PSUM CHECK INTERROGATION",
        "Battery check-in evidence",
        "",
        f"Evidence ID: {checkin.evidence_id or 'Unavailable'}",
        f"Local record ID: {checkin.id if checkin.id is not None else 'Unavailable'}",
        f"Battery identity: {checkin.battery_id}",
        f"Saved at: {checkin.recorded_at.isoformat()}",
        "Telemetry acquisition time: Not recorded",
        "Original field sources: Not recorded with this check-in",
        "",
        f"Charge: {_number(checkin.charge_percent, '%')}",
        f"State: {checkin.state}",
        f"Health: {_number(checkin.health_percent, '%')}",
        f"Cycle count: {_number(checkin.cycle_count)}",
        f"Note: {checkin.note or 'None'}",
        "",
    ))


def render_inspection_text(inspection: StoredBatteryInspection) -> str:
    return "\n".join((
        "PSUM CHECK INTERROGATION",
        "Stored battery inspection evidence",
        "",
        f"Evidence ID: {inspection.evidence_id or 'Unavailable'}",
        f"Local record ID: {inspection.id if inspection.id is not None else 'Unavailable'}",
        f"Battery profile: {inspection.profile_id}",
        f"Check entry time: {inspection.checked_at.isoformat()}",
        "Source: User-entered physical inspection and measurements",
        "Actual observation time: Not separately recorded",
        "",
        f"Physically inspected: {_yes_no(inspection.physically_inspected)}",
        f"Swelling or deformation: {_yes_no(inspection.swelling)}",
        f"Leakage: {_yes_no(inspection.leakage)}",
        f"Unusual odor: {_yes_no(inspection.unusual_odor)}",
        f"Unexpected warmth: {_yes_no(inspection.unexpected_warmth)}",
        f"Measured charge: {_number(inspection.charge_percent, '%') if inspection.charge_measured else 'Not checked'}",
        f"Measured voltage: {_number(inspection.voltage, ' V') if inspection.voltage_measured else 'Not checked'}",
        f"Result (derived): {inspection.result}",
        "",
    ))


def save_text_export(parent: Misc, evidence_id: str | None, kind: str, content: str) -> None:
    from tkinter import filedialog, messagebox

    path = filedialog.asksaveasfilename(
        parent=parent,
        title="Export evidence as text",
        defaultextension=".txt",
        filetypes=[("Text files", "*.txt")],
        initialfile=f"psum-{kind}-{evidence_id or 'record'}.txt",
    )
    if not path:
        return
    try:
        Path(path).write_text(content, encoding="utf-8")
    except OSError as error:
        messagebox.showerror("Export failed", str(error), parent=parent)


def _number(value: int | float | None, unit: str = "") -> str:
    return "Unavailable" if value is None else f"{value}{unit}"


def _yes_no(value: bool | None) -> str:
    return "Not checked" if value is None else "Yes" if value else "No"
