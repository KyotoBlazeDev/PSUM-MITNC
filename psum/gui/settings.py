# SPDX-License-Identifier: LicenseRef-MITNC-1.0
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Callable

from psum.battery.thresholds import ChargeThresholds
from psum.gui.dashboard import BACKGROUND


class SettingsDialog(tk.Toplevel):
    """Edit local preferences without changing them until Save succeeds."""

    def __init__(self, master: tk.Misc, intervals: dict[str, int], interval: str,
                 reminders: bool, thresholds: ChargeThresholds, database: Path,
                 save: Callable[[str, bool, ChargeThresholds, str], None],
                 backup: Callable[[], None], restore: Callable[[], None], *,
                 themes: tuple[str, ...] = ("PSUM cockpit",), theme: str = "PSUM cockpit") -> None:
        super().__init__(master)
        self.title("PSUM Settings")
        self.configure(bg=ttk.Style(self).lookup("TFrame", "background") or BACKGROUND)
        self.transient(master)
        self.resizable(False, False)
        self._save = save
        self._intervals = intervals
        self._themes = themes
        self.theme = tk.StringVar(self, value=theme)
        self.interval = tk.StringVar(self, value=interval)
        self.reminders = tk.BooleanVar(self, value=reminders)
        self.start = tk.StringVar(self, value=str(thresholds.start_percent))
        self.stop = tk.StringVar(self, value=str(thresholds.stop_percent))
        self.error = tk.StringVar(self)
        body = ttk.Frame(self, padding=20)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="SETTINGS", style="Heading.TLabel").pack(anchor="w")
        appearance = ttk.LabelFrame(body, text="Appearance", padding=12)
        appearance.pack(fill="x", pady=(14, 8))
        ttk.Label(appearance, text="Theme").pack(anchor="w")
        self.theme_picker = ttk.Combobox(appearance, textvariable=self.theme,
                                       values=themes, state="readonly", width=22)
        self.theme_picker.pack(anchor="w", pady=6)
        ttk.Label(appearance, text="Applies when saved. Instrument graphics retain their diagnostic colors.",
                  wraplength=490).pack(anchor="w")
        refresh = ttk.LabelFrame(body, text="Telemetry", padding=12)
        refresh.pack(fill="x", pady=(14, 8))
        ttk.Label(refresh, text="Automatic refresh interval").pack(anchor="w")
        self.interval_picker = ttk.Combobox(refresh, textvariable=self.interval,
                                          values=tuple(intervals), state="readonly", width=14)
        self.interval_picker.pack(anchor="w", pady=(6, 0))
        ttk.Checkbutton(body, text="Show stored-battery reminders at launch",
                        variable=self.reminders).pack(anchor="w", pady=8)
        comparison = ttk.LabelFrame(body, text="Charge threshold comparison", padding=12)
        comparison.pack(fill="x", pady=8)
        ttk.Label(comparison, text="Start %").grid(row=0, column=0, sticky="w")
        ttk.Spinbox(comparison, from_=0, to=99, textvariable=self.start,
                    width=7).grid(row=1, column=0, sticky="w", pady=6)
        ttk.Label(comparison, text="Stop %").grid(row=0, column=1, sticky="w", padx=20)
        ttk.Spinbox(comparison, from_=1, to=100, textvariable=self.stop,
                    width=7).grid(row=1, column=1, sticky="w", padx=20, pady=6)
        ttk.Label(comparison, text="Comparison values only; saving does not change battery charging controls.",
                  wraplength=490).grid(row=2, column=0, columnspan=2, sticky="w")
        data = ttk.LabelFrame(body, text="Local data", padding=12)
        data.pack(fill="x", pady=8)
        ttk.Label(data, text="Database location").pack(anchor="w")
        location = ttk.Entry(data, width=60)
        location.insert(0, str(database))
        location.configure(state="readonly")
        location.pack(fill="x", pady=6)
        actions = ttk.Frame(data)
        actions.pack(anchor="w")
        ttk.Button(actions, text="Back up database…", command=backup).pack(side="left")
        ttk.Button(actions, text="Restore database…", command=restore).pack(side="left", padx=8)
        ttk.Label(body, textvariable=self.error, wraplength=490).pack(anchor="w", pady=8)
        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Save settings", command=self.save).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right", padx=8)
        self.bind("<Escape>", lambda _event: self.destroy())
        self.interval_picker.focus_set()

    def save(self) -> None:
        try:
            thresholds = ChargeThresholds(int(self.start.get()), int(self.stop.get()))
            if self.theme.get() not in self._themes:
                raise ValueError("Select an available theme.")
            if self.interval.get() not in self._intervals:
                raise ValueError("Select an available refresh interval.")
        except (ValueError, tk.TclError):
            self.error.set("Select an available theme and refresh interval, and enter whole percentages with 0 ≤ start < stop ≤ 100.")
            return
        try:
            self._save(self.interval.get(), self.reminders.get(), thresholds, self.theme.get())
        except Exception as error:
            messagebox.showerror("Settings could not be saved", str(error), parent=self)
            return
        self.destroy()
