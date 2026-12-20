# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Save filtered history as a UTF-8 CSV file."""

from __future__ import annotations

from pathlib import Path
from tkinter import filedialog, messagebox
from tkinter import Misc

from psum.checkin.csv_export import render_csv


def save_csv_export(parent: Misc, filename: str, columns: tuple[str, ...],
                    rows: list[tuple[object, ...]]) -> None:
    destination = filedialog.asksaveasfilename(
        parent=parent, title="Export shown records as CSV", initialfile=filename,
        defaultextension=".csv", filetypes=[("CSV files", "*.csv")],
    )
    if not destination:
        return
    try:
        with Path(destination).open("w", encoding="utf-8-sig", newline="") as stream:
            stream.write(render_csv(columns, rows))
    except OSError as error:
        messagebox.showerror("CSV export failed", str(error), parent=parent)
