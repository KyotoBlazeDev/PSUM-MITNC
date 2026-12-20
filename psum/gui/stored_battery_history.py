# SPDX-License-Identifier: LicenseRef-MITNC-1.0
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from psum.checkin.history_filter import in_date_range, parse_date_range
from psum.checkin.csv_export import INSPECTION_COLUMNS, inspection_rows
from psum.checkin.model import StoredBatteryInspection
from psum.checkin.storage import CheckInStorage
from psum.checkin.text_export import render_inspection_text, save_text_export
from psum.gui.history_compare import HistoryComparison
from psum.gui.csv_export import save_csv_export
from psum.utils.datetime_utils import display_datetime


class StoredBatteryHistoryDialog(tk.Toplevel):
    """Show the append-only physical inspection history for one battery profile."""

    def __init__(self, master: tk.Misc, profile_id: str, storage: CheckInStorage) -> None:
        super().__init__(master)
        self.title(f"Inspection history — {profile_id}")
        self.geometry("900x460")
        self.minsize(720, 360)
        self.transient(master)

        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)
        frame.rowconfigure(4, minsize=42)
        ttk.Label(
            frame, text=f"Stored battery inspection history: {profile_id}",
            style="Heading.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(0, 10))

        filters = ttk.Frame(frame)
        filters.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self.result_filter = tk.StringVar(value="All results")
        self.from_date = tk.StringVar()
        self.to_date = tk.StringVar()
        ttk.Label(filters, text="Result").pack(side="left")
        result_selector = ttk.Combobox(
            filters, textvariable=self.result_filter, state="readonly", width=19,
            values=("All results", "CHECK COMPLETE", "CHECK INCOMPLETE", "STOP CHECK"),
        )
        result_selector.pack(side="left", padx=(5, 12))
        ttk.Label(filters, text="From").pack(side="left")
        ttk.Entry(filters, textvariable=self.from_date, width=12).pack(side="left", padx=(5, 10))
        ttk.Label(filters, text="To").pack(side="left")
        ttk.Entry(filters, textvariable=self.to_date, width=12).pack(side="left", padx=(5, 10))
        ttk.Button(filters, text="Apply", command=self._apply_filters).pack(side="left")

        table_frame = ttk.Frame(frame)
        table_frame.grid(row=2, column=0, sticky="nsew")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)
        columns = ("checked", "result", "physical", "conditions", "charge", "voltage")
        self.tree = ttk.Treeview(table_frame, columns=columns, show="headings")
        definitions = (
            ("checked", "Checked", 145), ("result", "Result", 145),
            ("physical", "Inspected", 80), ("conditions", "Physical condition", 245),
            ("charge", "Charge", 120), ("voltage", "Voltage", 130),
        )
        for column, title, width in definitions:
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, anchor="w", stretch=False)
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        horizontal = ttk.Scrollbar(table_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=scrollbar.set, xscrollcommand=horizontal.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")

        records = storage.stored_inspections(profile_id, limit=1_000_000)
        self.records = {str(record.id): record for record in records}
        self.tree.tag_configure("STOP CHECK", background="#492225", foreground="#ffe2dc")
        self.tree.tag_configure("CHECK INCOMPLETE", background="#43331a", foreground="#ffe0a0")

        if not records:
            ttk.Label(frame, text="No inspections have been recorded for this battery.").grid(
                row=3, column=0, sticky="w", pady=(8, 0))
        actions = ttk.Frame(frame)
        actions.grid(row=4, column=0, sticky="e", pady=(10, 0))
        self.export_button = ttk.Button(actions, text="Export selected .txt…", command=self._export_selected, state="disabled")
        self.export_button.pack(side="left", padx=(0, 8))
        self.compare_button = ttk.Button(actions, text="Compare two…", command=self._compare_selected,
                                         state="disabled")
        self.compare_button.pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Export shown .csv…", command=self._export_shown).pack(
            side="left", padx=(0, 8))
        ttk.Button(actions, text="Close", command=self.destroy).pack(side="left")
        self.tree.bind("<<TreeviewSelect>>", self._selection_changed)
        self._apply_filters()

    def _selection_changed(self, *_: object) -> None:
        selection = self.tree.selection()
        self.export_button.configure(state="normal" if len(selection) == 1 else "disabled")
        self.compare_button.configure(state="normal" if len(selection) == 2 else "disabled")

    def _apply_filters(self) -> None:
        try:
            first, last = parse_date_range(self.from_date.get(), self.to_date.get())
        except ValueError as error:
            messagebox.showerror("Invalid date filter", str(error), parent=self)
            return
        self.tree.delete(*self.tree.get_children())
        for inspection in self.records.values():
            if self.result_filter.get() != "All results" and inspection.result != self.result_filter.get():
                continue
            if not in_date_range(inspection.checked_at, first, last):
                continue
            self.tree.insert("", "end", iid=str(inspection.id),
                             values=_history_values(inspection), tags=(inspection.result,))
        self._selection_changed()

    def _compare_selected(self) -> None:
        selection = self.tree.selection()
        if len(selection) != 2:
            return
        first, second = (self.records[key] for key in selection)
        HistoryComparison(
            self, "Stored battery inspection comparison",
            display_datetime(first.checked_at), display_datetime(second.checked_at),
            inspection_comparison_rows(first, second),
        )

    def _export_selected(self) -> None:
        selection = self.tree.selection()
        if selection and (record := self.records.get(selection[0])) is not None:
            save_text_export(self, record.evidence_id, "inspection", render_inspection_text(record))

    def _export_shown(self) -> None:
        records = [self.records[key] for key in self.tree.get_children()]
        save_csv_export(self, "psum-inspections.csv", INSPECTION_COLUMNS, inspection_rows(records))


def _history_values(inspection: StoredBatteryInspection) -> tuple[str, ...]:
    return (
        display_datetime(inspection.checked_at),
        inspection.result,
        "Yes" if inspection.physically_inspected else "No",
        _condition_summary(inspection),
        f"{inspection.charge_percent}%" if inspection.charge_measured and inspection.charge_percent is not None else "Not checked",
        f"{inspection.voltage:g} V" if inspection.voltage_measured and inspection.voltage is not None else "Not checked",
    )


def _condition_summary(inspection: StoredBatteryInspection) -> str:
    if not inspection.physically_inspected:
        return "Not inspected"
    hazards: list[str] = []
    if inspection.swelling:
        hazards.append("swelling/deformation")
    if inspection.leakage:
        hazards.append("leakage")
    if inspection.unusual_odor:
        hazards.append("unusual odor")
    if inspection.unexpected_warmth:
        hazards.append("unexpected warmth")
    return ", ".join(hazards) if hazards else "No hazards reported"


def inspection_comparison_rows(
    first: StoredBatteryInspection, second: StoredBatteryInspection
) -> list[tuple[str, str, str]]:
    def fields(item: StoredBatteryInspection) -> dict[str, str]:
        return {
            "Evidence ID": item.evidence_id or "Unavailable",
            "Result": item.result,
            "Physically inspected": "Yes" if item.physically_inspected else "No",
            "Swelling/deformation": _answer(item.swelling),
            "Leakage": _answer(item.leakage),
            "Unusual odor": _answer(item.unusual_odor),
            "Unexpected warmth": _answer(item.unexpected_warmth),
            "Charge": f"{item.charge_percent}%" if item.charge_measured and item.charge_percent is not None else "Not checked",
            "Voltage": f"{item.voltage:g} V" if item.voltage_measured and item.voltage is not None else "Not checked",
        }
    left, right = fields(first), fields(second)
    return [(field, value, right[field]) for field, value in left.items()]


def _answer(value: bool | None) -> str:
    return "Not checked" if value is None else "Yes" if value else "No"
