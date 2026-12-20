# SPDX-License-Identifier: LicenseRef-MITNC-1.0
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from psum.checkin.model import BatteryCheckIn
from psum.checkin.history_filter import in_date_range, parse_date_range
from psum.checkin.csv_export import CHECKIN_COLUMNS, checkin_rows
from psum.checkin.storage import CheckInStorage
from psum.checkin.text_export import render_checkin_text, save_text_export
from psum.gui.csv_export import save_csv_export
from psum.utils.datetime_utils import display_datetime


class BatteryHistory(ttk.Frame):
    def __init__(self, master: tk.Misc, storage: CheckInStorage) -> None:
        super().__init__(master, padding=12)
        self.storage = storage
        self.records: dict[str, BatteryCheckIn] = {}
        self.battery_filter = tk.StringVar(value="All batteries")
        self.state_filter = tk.StringVar(value="All states")
        self.from_date = tk.StringVar()
        self.to_date = tk.StringVar()
        filters = ttk.Frame(self)
        filters.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(filters, text="Battery").pack(side="left")
        self.battery_selector = ttk.Combobox(filters, textvariable=self.battery_filter,
                                              state="readonly", width=17)
        self.battery_selector.pack(side="left", padx=(5, 10))
        ttk.Label(filters, text="State").pack(side="left")
        self.state_selector = ttk.Combobox(filters, textvariable=self.state_filter,
                                            state="readonly", width=16)
        self.state_selector.pack(side="left", padx=(5, 10))
        ttk.Label(filters, text="From").pack(side="left")
        ttk.Entry(filters, textvariable=self.from_date, width=11).pack(side="left", padx=(5, 8))
        ttk.Label(filters, text="To").pack(side="left")
        ttk.Entry(filters, textvariable=self.to_date, width=11).pack(side="left", padx=(5, 8))
        ttk.Button(filters, text="Apply", command=self._apply_filters).pack(side="left")
        columns = ("time", "charge", "state", "health", "cycles", "note")
        self.tree = ttk.Treeview(self, columns=columns, show="headings", height=10)
        for column, title, width in zip(columns, ("Time", "Charge", "State", "Health", "Cycles", "Note"), (130, 65, 100, 70, 60, 260)):
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, anchor="w")
        self.tree.grid(row=1, column=0, sticky="nsew")
        self.tree.bind("<<TreeviewSelect>>", self._selection_changed)
        actions = ttk.Frame(self)
        actions.grid(row=2, column=0, sticky="e", pady=(8, 0))
        self.delete_button = ttk.Button(actions, text="Delete selected…", command=self._delete_selected, state="disabled")
        self.delete_button.pack(side="left", padx=(0, 8))
        self.export_button = ttk.Button(actions, text="Export selected .txt…", command=self._export_selected, state="disabled")
        self.export_button.pack(side="left")
        ttk.Button(actions, text="Export shown .csv…", command=self._export_shown).pack(side="left", padx=(8, 0))
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)
        self.refresh()

    def refresh(self, *_: object) -> None:
        self.records = {}
        for item in self.storage.recent(limit=1_000_000):
            key = str(item.id)
            self.records[key] = item
        batteries = sorted({item.battery_id for item in self.records.values()})
        states = sorted({item.state for item in self.records.values()})
        self.battery_selector.configure(values=("All batteries", *batteries))
        self.state_selector.configure(values=("All states", *states))
        if self.battery_filter.get() not in ("All batteries", *batteries):
            self.battery_filter.set("All batteries")
        if self.state_filter.get() not in ("All states", *states):
            self.state_filter.set("All states")
        self._apply_filters()

    def _apply_filters(self) -> None:
        try:
            first, last = parse_date_range(self.from_date.get(), self.to_date.get())
        except ValueError as error:
            messagebox.showerror("Invalid date filter", str(error), parent=self)
            return
        self.tree.delete(*self.tree.get_children())
        for item in self.records.values():
            if self.battery_filter.get() != "All batteries" and item.battery_id != self.battery_filter.get():
                continue
            if self.state_filter.get() != "All states" and item.state != self.state_filter.get():
                continue
            if not in_date_range(item.recorded_at, first, last):
                continue
            key = str(item.id)
            self.tree.insert("", "end", iid=key, values=(
                display_datetime(item.recorded_at), _percent(item.charge_percent), item.state,
                _percent(item.health_percent), item.cycle_count if item.cycle_count is not None else "—", item.note,
            ))
        self.export_button.configure(state="disabled")
        self.delete_button.configure(state="disabled")

    def _selection_changed(self, *_: object) -> None:
        selection = self.tree.selection()
        state = "normal" if selection and selection[0] in self.records else "disabled"
        self.export_button.configure(state=state)
        self.delete_button.configure(state=state)

    def _delete_selected(self) -> None:
        selection = self.tree.selection()
        if not selection or (record := self.records.get(selection[0])) is None or record.id is None:
            return
        if not messagebox.askyesno(
            "Delete check-in?",
            f"Permanently delete the check-in from {display_datetime(record.recorded_at)}?",
            parent=self,
        ):
            return
        try:
            deleted = self.storage.delete(record.id)
        except Exception as error:
            messagebox.showerror("Delete failed", str(error), parent=self)
            return
        self.refresh()
        if not deleted:
            messagebox.showinfo("Check-in not found", "This check-in was already removed.", parent=self)

    def _export_selected(self) -> None:
        selection = self.tree.selection()
        if selection and (record := self.records.get(selection[0])) is not None:
            save_text_export(self, record.evidence_id, "checkin", render_checkin_text(record))

    def _export_shown(self) -> None:
        records = [self.records[key] for key in self.tree.get_children()]
        save_csv_export(self, "psum-checkins.csv", CHECKIN_COLUMNS, checkin_rows(records))


def _percent(value: int | float | None) -> str:
    return "—" if value is None else f"{value}%"
