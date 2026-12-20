# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Copyable details from the current reading; opening does not query hardware."""
import tkinter as tk
from tkinter import ttk

from psum.battery.details import detail_rows
from psum.battery.telemetry import BatteryTelemetry


class BatteryInfo(tk.Toplevel):
    def __init__(self, master, telemetry: BatteryTelemetry, reading_time: str | None):
        super().__init__(master)
        self.title("Battery Info")
        self.geometry("900x580")
        self.minsize(620, 360)
        self.transient(master)
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)
        ttk.Label(self, text=f"Reading captured at {reading_time or 'unknown'} · reopen for a newer reading",
                  wraplength=850).grid(row=0, column=0, sticky="w", padx=12, pady=12)
        self.rows = detail_rows(telemetry)
        self.table = ttk.Treeview(self, columns=("field", "value", "source"), show="headings")
        for name, width in (("field", 190), ("value", 250), ("source", 430)):
            self.table.heading(name, text=name.title())
            self.table.column(name, width=width, stretch=False)
        self.table.grid(row=1, column=0, sticky="nsew", padx=(12, 0))
        for row in self.rows:
            self.table.insert("", "end", values=row)
        vertical = ttk.Scrollbar(self, orient="vertical", command=self.table.yview)
        vertical.grid(row=1, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(self, orient="horizontal", command=self.table.xview)
        horizontal.grid(row=2, column=0, sticky="ew", padx=12)
        self.table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        buttons = ttk.Frame(self, padding=12)
        buttons.grid(row=3, column=0, sticky="ew")
        ttk.Button(buttons, text="Copy selected", command=self.copy_selected).pack(side="left")
        ttk.Button(buttons, text="Copy all", command=self.copy_all).pack(side="left", padx=8)
        ttk.Button(buttons, text="Close", command=self.destroy).pack(side="right")
        self.table.bind("<Control-c>", lambda _event: self.copy_selected())
        self.bind("<Escape>", lambda _event: self.destroy())
        self.reading_time = reading_time

    def _copy(self, rows):
        self.clipboard_clear()
        self.clipboard_append("\n".join("\t".join(map(str, row)) for row in rows))

    def copy_selected(self):
        self._copy([self.table.item(item, "values") for item in self.table.selection()])

    def copy_all(self):
        self._copy([("Reading time", self.reading_time or "Unknown", "PSUM acquisition time"), *self.rows])
