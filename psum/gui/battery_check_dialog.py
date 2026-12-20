# SPDX-License-Identifier: LicenseRef-MITNC-1.0
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from psum.battery.charging_state import charging_state
from psum.battery.health import calculate_health
from psum.battery.identity import battery_identity
from psum.battery.telemetry import BatteryTelemetry
from psum.checkin.model import BatteryCheckIn
from psum.checkin.storage import CheckInStorage
from psum.gui.dashboard import CREAM, DEEP, ORANGE
from psum.utils.datetime_utils import local_now


class BatteryCheckDialog(tk.Toplevel):
    def __init__(self, master: tk.Misc, telemetry: BatteryTelemetry, storage: CheckInStorage) -> None:
        super().__init__(master)
        self.title("Record battery check-in")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self._telemetry = telemetry
        self._storage = storage
        frame = ttk.Frame(self, padding=16)
        frame.grid()
        charge = "Unknown" if telemetry.charge_percent is None else f"{telemetry.charge_percent}%"
        ttk.Label(frame, text=f"Charge: {charge}").grid(row=0, column=0, sticky="w")
        ttk.Label(frame, text="Note (optional)").grid(row=1, column=0, sticky="w", pady=(12, 4))
        self.note = tk.Text(frame, width=48, height=5, background=DEEP, foreground=CREAM,
                            insertbackground=ORANGE, selectbackground=ORANGE,
                            selectforeground=DEEP, font=("Consolas", 10))
        self.note.grid(row=2, column=0, columnspan=2)
        ttk.Button(frame, text="Cancel", command=self.destroy).grid(row=3, column=0, sticky="e", pady=(12, 0), padx=4)
        ttk.Button(frame, text="Save", command=self._save).grid(row=3, column=1, sticky="w", pady=(12, 0), padx=4)

    def _save(self) -> None:
        health = calculate_health(self._telemetry)
        checkin = BatteryCheckIn(
            recorded_at=local_now(), battery_id=battery_identity(self._telemetry),
            charge_percent=self._telemetry.charge_percent,
            state=charging_state(self._telemetry).value,
            health_percent=health.percent, cycle_count=self._telemetry.cycle_count,
            note=self.note.get("1.0", "end").strip(),
        )
        try:
            self._storage.add(checkin)
        except ValueError as error:
            messagebox.showerror("Invalid check-in", str(error), parent=self)
            return
        self.destroy()
        self.master.event_generate("<<CheckInSaved>>")
