# SPDX-License-Identifier: LicenseRef-MITNC-1.0
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from psum.checkin.model import StoredBatteryInspection
from psum.checkin.storage import CheckInStorage
from psum.utils.datetime_utils import local_now


class StoredBatteryCheckDialog(tk.Toplevel):
    def __init__(self, master: tk.Misc, profile_id: str, storage: CheckInStorage) -> None:
        super().__init__(master)
        self.title(f"Check stored battery {profile_id}")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self.profile_id = profile_id
        self.storage = storage
        self.answers: dict[str, tk.StringVar] = {}
        self.condition_buttons: list[ttk.Radiobutton] = []
        self.measurement_buttons: list[ttk.Radiobutton] = []

        frame = ttk.Frame(self, padding=16)
        frame.grid(sticky="nsew")
        ttk.Label(frame, text=f"Battery profile: {profile_id}", style="Heading.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 10)
        )
        questions = (
            ("inspected", "Battery physically inspected?"),
            ("swelling", "Swelling or deformation?"),
            ("leakage", "Leakage?"),
            ("odor", "Unusual odor?"),
            ("warmth", "Unexpected warmth while stored?"),
            ("charge", "Charge measured?"),
            ("voltage", "Voltage measured?"),
        )
        for row, (key, label) in enumerate(questions, start=1):
            variable = tk.StringVar(value="")
            self.answers[key] = variable
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=3)
            yes_button = ttk.Radiobutton(frame, text="Yes", value="yes", variable=variable,
                                         command=self._update_fields)
            no_button = ttk.Radiobutton(frame, text="No", value="no", variable=variable,
                                        command=self._update_fields)
            yes_button.grid(row=row, column=1, padx=6)
            no_button.grid(row=row, column=2, padx=6)
            if key in {"swelling", "leakage", "odor", "warmth"}:
                self.condition_buttons.extend((yes_button, no_button))
            elif key in {"charge", "voltage"}:
                self.measurement_buttons.extend((yes_button, no_button))

        self.charge_value = tk.StringVar()
        self.voltage_value = tk.StringVar()
        ttk.Label(frame, text="Charge").grid(row=8, column=0, sticky="w", pady=(10, 3))
        self.charge_entry = ttk.Entry(frame, textvariable=self.charge_value, width=10, state="disabled")
        self.charge_entry.grid(row=8, column=1, sticky="e")
        ttk.Label(frame, text="%").grid(row=8, column=2, sticky="w")
        ttk.Label(frame, text="Voltage").grid(row=9, column=0, sticky="w", pady=3)
        self.voltage_entry = ttk.Entry(frame, textvariable=self.voltage_value, width=10, state="disabled")
        self.voltage_entry.grid(row=9, column=1, sticky="e")
        ttk.Label(frame, text="V").grid(row=9, column=2, sticky="w")

        self.safety_notice = tk.StringVar(value="If a hazard is observed, stop the check and skip measurements.")
        ttk.Label(frame, textvariable=self.safety_notice, wraplength=430,
                  foreground="#ffb13b").grid(row=10, column=0, columnspan=3,
                                               sticky="w", pady=(10, 0))

        buttons = ttk.Frame(frame)
        buttons.grid(row=11, column=0, columnspan=3, sticky="e", pady=(14, 0))
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="Save Check", command=self._save).pack(side="right", padx=8)

    def _update_fields(self) -> None:
        inspected = self.answers["inspected"].get()
        condition_state = "disabled" if inspected == "no" else "normal"
        for button in self.condition_buttons:
            button.configure(state=condition_state)
        if inspected == "no":
            for key in ("swelling", "leakage", "odor", "warmth"):
                self.answers[key].set("")
        hazard = inspected == "yes" and any(
            self.answers[key].get() == "yes" for key in ("swelling", "leakage", "odor", "warmth")
        )
        measurement_state = "disabled" if hazard else "normal"
        for button in self.measurement_buttons:
            button.configure(state=measurement_state)
        if hazard:
            self.safety_notice.set(
                "STOP CHECK · Do not measure, charge, or use this battery. "
                "Arrange help from a Lenovo-authorized service provider."
            )
            self.answers["charge"].set("no")
            self.answers["voltage"].set("no")
            self.charge_value.set("")
            self.voltage_value.set("")
        else:
            self.safety_notice.set("If a hazard is observed, stop the check and skip measurements.")
        self.charge_entry.configure(
            state="normal" if not hazard and self.answers["charge"].get() == "yes" else "disabled"
        )
        self.voltage_entry.configure(
            state="normal" if not hazard and self.answers["voltage"].get() == "yes" else "disabled"
        )

    def _save(self) -> None:
        required = ["inspected", "charge", "voltage"]
        if self.answers["inspected"].get() == "yes":
            required.extend(("swelling", "leakage", "odor", "warmth"))
        if any(not self.answers[key].get() for key in required):
            messagebox.showerror("Incomplete check", "Answer every Yes/No question.", parent=self)
            return
        try:
            charge = _optional_int(self.charge_value.get()) if self.answers["charge"].get() == "yes" else None
            voltage = _optional_float(self.voltage_value.get()) if self.answers["voltage"].get() == "yes" else None
        except ValueError as error:
            messagebox.showerror("Invalid measurement", str(error), parent=self)
            return
        inspected = self.answers["inspected"].get() == "yes"
        inspection = StoredBatteryInspection(
            profile_id=self.profile_id, checked_at=local_now(), physically_inspected=inspected,
            swelling=_answer(self.answers["swelling"]) if inspected else None,
            leakage=_answer(self.answers["leakage"]) if inspected else None,
            unusual_odor=_answer(self.answers["odor"]) if inspected else None,
            unexpected_warmth=_answer(self.answers["warmth"]) if inspected else None,
            charge_measured=self.answers["charge"].get() == "yes",
            voltage_measured=self.answers["voltage"].get() == "yes",
            charge_percent=charge, voltage=voltage,
        )
        try:
            self.storage.add_stored_inspection(inspection)
        except ValueError as error:
            messagebox.showerror("Invalid check", str(error), parent=self)
            return
        self.master.event_generate("<<StoredBatteryChecked>>")
        self.destroy()


def _answer(variable: tk.StringVar) -> bool:
    return variable.get() == "yes"


def _optional_int(value: str) -> int | None:
    if not value.strip():
        return None
    try:
        return int(value)
    except ValueError as error:
        raise ValueError("Charge must be a whole number.") from error


def _optional_float(value: str) -> float | None:
    if not value.strip():
        return None
    try:
        return float(value.replace(",", "."))
    except ValueError as error:
        raise ValueError("Voltage must be a number.") from error
