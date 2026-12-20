# SPDX-License-Identifier: LicenseRef-MITNC-1.0
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from psum.battery.telemetry import BatteryTelemetry
from psum.battery.thresholds import ChargeThresholds, diagnose_thresholds


class ThresholdDiagnostics(ttk.LabelFrame):
    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master, text="Compare with entered thresholds (actual settings unverified)", padding=8)
        self.start = tk.IntVar(value=40)
        self.stop = tk.IntVar(value=80)
        ttk.Label(self, text="Start %").grid(row=0, column=0, sticky="w")
        self.start_input = ttk.Spinbox(self, from_=0, to=99, textvariable=self.start, width=7)
        self.start_input.grid(row=0, column=1, padx=8)
        ttk.Label(self, text="Stop %").grid(row=0, column=2, sticky="w")
        ttk.Spinbox(self, from_=1, to=100, textvariable=self.stop, width=7).grid(row=0, column=3, padx=8)
        self.result = ttk.Label(self, text="Refresh telemetry to evaluate.", wraplength=500)
        self.result.grid(row=1, column=0, columnspan=4, sticky="w", pady=(6, 0))
        self._telemetry: BatteryTelemetry | None = None
        self.start.trace_add("write", lambda *_: self._render())
        self.stop.trace_add("write", lambda *_: self._render())

    def update_telemetry(self, telemetry: BatteryTelemetry) -> None:
        self._telemetry = telemetry
        self._render()

    def _render(self) -> None:
        if self._telemetry is None:
            return
        try:
            thresholds = ChargeThresholds(self.start.get(), self.stop.get())
            diagnostic = diagnose_thresholds(self._telemetry, thresholds)
            self.result.configure(text=diagnostic.message)
        except (ValueError, tk.TclError) as error:
            self.result.configure(text=str(error))
