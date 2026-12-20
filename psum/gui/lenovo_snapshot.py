# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""History of launch-time Lenovo_Battery WMI snapshots."""

from __future__ import annotations

import json
import sys
import tkinter as tk
from tkinter import messagebox, ttk

from psum.battery.lenovo_snapshot import FIELDS, LenovoBatterySnapshot
from psum.checkin.history_filter import in_date_range, parse_date_range
from psum.checkin.csv_export import SNAPSHOT_COLUMNS, snapshot_rows
from psum.battery.vantage_policy import read_vantage_battery_policy
from psum.checkin.storage import CheckInStorage
from psum.gui.snapshot_gauges import SnapshotGauges
from psum.gui.snapshot_chassis import SnapshotChassis
from psum.gui.schematic_reference import open_schematic_reference
from psum.gui.snapshot_trends import SnapshotTrends, significant_snapshot_changes
from psum.gui.history_compare import HistoryComparison
from psum.gui.csv_export import save_csv_export
from psum.gui.mousewheel import scroll_units
from psum.gui.dashboard import BACKGROUND
from psum.utils.datetime_utils import display_datetime


def _value(value: object) -> str:
    if value is None or value == "":
        return "Unavailable"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


class LenovoSnapshotView(ttk.Frame):
    """Keep cached Lenovo observations clearly separate from the live screen."""

    def __init__(self, master: tk.Misc, storage: CheckInStorage) -> None:
        super().__init__(master)
        self.storage = storage
        self._linux = sys.platform.startswith("linux")
        self.records: dict[str, LenovoBatterySnapshot] = {}
        self._snapshots: list[LenovoBatterySnapshot] = []
        self._submode = "performance"
        page = tk.Canvas(self, bg=BACKGROUND, highlightthickness=0, borderwidth=0)
        page.grid(row=0, column=0, sticky="nsew")
        page_scroll = ttk.Scrollbar(self, orient="vertical", command=page.yview)
        page_scroll.grid(row=0, column=1, sticky="ns")
        page.configure(yscrollcommand=page_scroll.set)
        body = ttk.Frame(page, padding=12)
        page_window = page.create_window((0, 0), window=body, anchor="nw")
        body.bind("<Configure>", lambda _event: page.configure(scrollregion=page.bbox("all")))
        page.bind("<Configure>", lambda event: page.itemconfigure(page_window, width=event.width))
        self._page_canvas = page
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind_all(sequence, self._scroll_page, add="+")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        ttk.Label(body, text="LENOVO_BATTERY / DAILY SNAPSHOTS",
                  style="Heading.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            body,
            text=("Saved Lenovo WMI snapshots can be viewed and exported on Linux."
                  if self._linux else "PSUM queries the read-only Lenovo WMI cache at launch and "
                  "shows one row per battery per local day. Vantage controls when the cache updates."),
            wraplength=800,
        ).grid(row=1, column=0, sticky="w", pady=(5, 8))
        self.policy_status = tk.StringVar()
        ttk.Label(body, textvariable=self.policy_status, wraplength=800).grid(
            row=2, column=0, sticky="w", pady=(0, 5))
        self.refresh_policy()
        self.status = tk.StringVar(value="" if self._linux else "Checking Lenovo_Battery at launch…")
        ttk.Label(body, textvariable=self.status).grid(row=3, column=0, sticky="w", pady=(0, 8))

        filters = ttk.Frame(body)
        filters.grid(row=4, column=0, sticky="w", pady=(0, 8))
        self.battery_filter = tk.StringVar(value="All batteries")
        self.from_date = tk.StringVar()
        self.to_date = tk.StringVar()
        ttk.Label(filters, text="Battery").pack(side="left")
        self.battery_selector = ttk.Combobox(
            filters, textvariable=self.battery_filter, state="readonly", width=22,
        )
        self.battery_selector.pack(side="left", padx=(5, 12))
        ttk.Label(filters, text="From").pack(side="left")
        ttk.Entry(filters, textvariable=self.from_date, width=12).pack(side="left", padx=(5, 10))
        ttk.Label(filters, text="To").pack(side="left")
        ttk.Entry(filters, textvariable=self.to_date, width=12).pack(side="left", padx=(5, 10))
        ttk.Button(filters, text="Apply", command=self._apply_filters).pack(side="left")
        self.compare_button = ttk.Button(filters, text="Compare two…",
                                         command=self._compare_selected, state="disabled")
        self.compare_button.pack(side="left", padx=(8, 0))

        self.list = ttk.Treeview(
            body, columns=("time", "barcode", "battery", "health", "state", "change"),
            show="headings", height=3,
        )
        for key, title, width in (
            ("time", "PSUM queried", 140), ("barcode", "Bar code", 120),
            ("battery", "Battery ID", 90), ("health", "Lenovo health", 110),
            ("state", "Status", 100),
            ("change", "Change vs prior", 220),
        ):
            self.list.heading(key, text=title)
            self.list.column(key, width=width, anchor="w")
        self.list.grid(row=5, column=0, sticky="nsew")
        self.list.bind("<<TreeviewSelect>>", self._selection_changed)

        switch = ttk.Frame(body)
        switch.grid(row=6, column=0, sticky="w", pady=(8, 0))
        ttk.Button(switch, text="2  SNAPSHOT TRENDS",
                   command=lambda: self._show_submode("trends")).pack(side="left")
        ttk.Button(switch, text="3  PERFORMANCE / FIELDS",
                   command=lambda: self._show_submode("performance")).pack(side="left", padx=(6, 0))
        ttk.Button(switch, text="4  CHASSIS",
                   command=lambda: self._show_submode("chassis")).pack(side="left", padx=(6, 0))
        ttk.Button(switch, text="HMM PARTS MAP",
                   command=lambda: open_schematic_reference(self)).pack(side="left", padx=(6, 0))

        export_bar = ttk.Frame(body)
        export_bar.grid(row=7, column=0, sticky="w", pady=(7, 0))
        ttk.Button(export_bar, text="EXPORT SHOWN .CSV…",
                   command=self._export_shown).pack(side="left")

        self.gauges = SnapshotGauges(body)
        self.gauges.grid(row=8, column=0, sticky="ew", pady=(8, 0))
        self.trends = SnapshotTrends(body)
        self.trends.grid(row=8, column=0, rowspan=3, sticky="nsew", pady=(8, 0))
        self.trends.grid_remove()
        self.chassis = SnapshotChassis(body)
        self.chassis.grid(row=8, column=0, rowspan=3, sticky="nsew", pady=(8, 0))
        self.chassis.grid_remove()

        self.detail_heading = ttk.Label(body, text="SAVED FIELDS / SELECT A CAPTURE",
                                        style="Heading.TLabel")
        self.detail_heading.grid(row=9, column=0, sticky="w", pady=(10, 5))
        detail_frame = ttk.Frame(body)
        detail_frame.grid(row=10, column=0, sticky="nsew")
        self.detail_frame = detail_frame
        detail_frame.rowconfigure(0, weight=1)
        detail_frame.columnconfigure(0, weight=1)
        self.detail = ttk.Treeview(
            detail_frame, columns=("field", "value"), show="headings", height=8,
        )
        self.detail.heading("field", text="Field")
        self.detail.heading("value", text="Captured value")
        self.detail.column("field", width=220, stretch=False)
        self.detail.column("value", width=560)
        self.detail.grid(row=0, column=0, sticky="nsew")
        detail_scroll = ttk.Scrollbar(detail_frame, orient="vertical", command=self.detail.yview)
        detail_scroll.grid(row=0, column=1, sticky="ns")
        self.detail.configure(yscrollcommand=detail_scroll.set)
        body.rowconfigure(10, weight=1)
        body.columnconfigure(0, weight=1)
        self.refresh()

    def _scroll_page(self, event: tk.Event) -> None:
        page = self._page_canvas
        if not page.winfo_ismapped() or event.widget in (self.list, self.detail):
            return
        x, y = self.winfo_pointerxy()
        if (page.winfo_rootx() <= x < page.winfo_rootx() + page.winfo_width()
                and page.winfo_rooty() <= y < page.winfo_rooty() + page.winfo_height()):
            page.yview_scroll(scroll_units(event), "units")

    def refresh_policy(self) -> None:
        if self._linux:
            self.policy_status.set("Live Lenovo WMI and Vantage policy require Windows.")
        else:
            self.policy_status.set(read_vantage_battery_policy().display())

    def refresh(self) -> None:
        selected = self.list.selection()[0] if self.list.selection() else None
        snapshots = self.storage.recent_lenovo_snapshots(limit=1_000_000)
        self._snapshots = snapshots
        self.records = {str(snapshot.id): snapshot for snapshot in snapshots}
        batteries = sorted({_battery_label(snapshot) for snapshot in snapshots})
        self.battery_selector.configure(values=("All batteries", *batteries))
        if self.battery_filter.get() not in ("All batteries", *batteries):
            self.battery_filter.set("All batteries")
        self._apply_filters(selected)

    def _apply_filters(self, selected: str | None = None) -> None:
        try:
            first, last = parse_date_range(self.from_date.get(), self.to_date.get())
        except ValueError as error:
            messagebox.showerror("Invalid date filter", str(error), parent=self)
            return
        changes = significant_snapshot_changes(self._snapshots)
        snapshots = [snapshot for snapshot in self._snapshots
                     if (self.battery_filter.get() == "All batteries"
                         or _battery_label(snapshot) == self.battery_filter.get())
                     and in_date_range(snapshot.captured_at, first, last)]
        self.list.delete(*self.list.get_children())
        for snapshot in snapshots:
            data = snapshot.data
            self.list.insert("", "end", iid=str(snapshot.id), values=(
                display_datetime(snapshot.captured_at), _value(data.get("BarCode")),
                _value(data.get("BatteryID")), _value(data.get("BatteryHealth")),
                _value(data.get("Status")),
                "; ".join(changes.get(snapshot.id, ())) or "—",
            ))
        visible = {str(snapshot.id) for snapshot in snapshots}
        selected = selected if selected in visible else str(snapshots[0].id) if snapshots else None
        if selected is not None:
            self.list.selection_set(selected)
        self._selection_changed()

    def _selection_changed(self, *_: object) -> None:
        self.detail.delete(*self.detail.get_children())
        selection = self.list.selection()
        self.compare_button.configure(state="normal" if len(selection) == 2 else "disabled")
        snapshot = self.records.get(selection[0]) if selection else None
        if snapshot is None:
            self.gauges.show({})
            self.trends.show(self._snapshots, None)
            self.chassis.show({})
            return
        self.gauges.show(snapshot.data)
        self.trends.show(self._snapshots, snapshot)
        self.chassis.show(snapshot.data)
        self.detail.insert("", "end", values=("PSUM queried at", display_datetime(snapshot.captured_at)))
        self.detail.insert("", "end", values=("Source", "root/Lenovo / Lenovo_Battery"))
        for field in FIELDS:
            self.detail.insert("", "end", values=(field, _value(snapshot.data.get(field))))

    def _compare_selected(self) -> None:
        selection = self.list.selection()
        if len(selection) != 2:
            return
        first, second = (self.records[key] for key in selection)
        rows = [("PSUM queried at", display_datetime(first.captured_at),
                 display_datetime(second.captured_at))]
        rows.extend((field, _value(first.data.get(field)), _value(second.data.get(field)))
                    for field in FIELDS)
        HistoryComparison(self, "Saved Lenovo snapshot comparison",
                          display_datetime(first.captured_at),
                          display_datetime(second.captured_at), rows)

    def _export_shown(self) -> None:
        records = [self.records[key] for key in self.list.get_children()]
        save_csv_export(self, "psum-lenovo-snapshots.csv", SNAPSHOT_COLUMNS,
                        snapshot_rows(records))

    def _show_submode(self, mode: str) -> None:
        self._submode = mode
        self.gauges.grid_remove()
        self.trends.grid_remove()
        self.chassis.grid_remove()
        self.detail_heading.grid_remove()
        self.detail_frame.grid_remove()
        if mode == "trends":
            self.trends.grid()
        elif mode == "chassis":
            self.chassis.grid()
        else:
            self.gauges.grid()
            self.detail_heading.grid()
            self.detail_frame.grid()


def _battery_label(snapshot: LenovoBatterySnapshot) -> str:
    return str(snapshot.data.get("BarCode") or snapshot.data.get("BatteryID") or "Unknown")
