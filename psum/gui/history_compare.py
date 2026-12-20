# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Side-by-side saved-record comparison."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk


class HistoryComparison(tk.Toplevel):
    def __init__(self, master: tk.Misc, title: str,
                 left_name: str, right_name: str,
                 rows: list[tuple[str, str, str]]) -> None:
        super().__init__(master)
        self.title(title)
        self.geometry("900x540")
        self.minsize(700, 360)
        self.transient(master)
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        frame.rowconfigure(1, weight=1)
        frame.rowconfigure(2, minsize=42)
        frame.columnconfigure(0, weight=1)
        ttk.Label(frame, text=title, style="Heading.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 8))
        table_frame = ttk.Frame(frame)
        table_frame.grid(row=1, column=0, sticky="nsew")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)
        table = ttk.Treeview(table_frame, columns=("field", "left", "right"), show="headings")
        for key, heading, width in (
            ("field", "Field", 220), ("left", left_name, 310), ("right", right_name, 310)
        ):
            table.heading(key, text=heading)
            table.column(key, width=width, anchor="w", stretch=False)
        for row in rows:
            table.insert("", "end", values=row)
        table.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=table.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(table_frame, orient="horizontal", command=table.xview)
        horizontal.grid(row=1, column=0, sticky="ew")
        table.configure(yscrollcommand=scrollbar.set, xscrollcommand=horizontal.set)
        ttk.Button(frame, text="Close", command=self.destroy).grid(
            row=2, column=0, sticky="e", pady=(8, 0))
