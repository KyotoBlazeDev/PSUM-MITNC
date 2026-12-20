# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""W8-inspired display of values from a selected cached Lenovo snapshot."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from psum.gui.dashboard import BACKGROUND, CREAM, MUTED, ORANGE


from psum.battery.snapshot_metrics import gauge_values


class SnapshotGauges(ttk.Frame):
    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master)
        self.canvas = tk.Canvas(self, height=172, bg=BACKGROUND, highlightthickness=1,
                                highlightbackground=ORANGE)
        self.canvas.pack(fill="x", expand=True)
        self.data: dict[str, object] = {}
        self.canvas.bind("<Configure>", lambda _event: self._draw())

    def show(self, data: dict[str, object]) -> None:
        self.data = data
        self._draw()

    def _draw(self) -> None:
        canvas = self.canvas
        canvas.delete("all")
        width = max(canvas.winfo_width(), 600)
        canvas.create_text(18, 16, anchor="w", text="03 / PERFORMANCE  ·  SAVED WMI",
                           fill=ORANGE, font=("Consolas", 11, "bold"))
        canvas.create_text(width - 18, 16, anchor="e", text="NOT LIVE",
                           fill=MUTED, font=("Consolas", 9, "bold"))
        canvas.create_line(8, 35, width - 8, 35, fill=ORANGE)
        gauges = gauge_values(self.data)
        segment = (width - 24) / len(gauges)
        for index, (title, value, number, maximum) in enumerate(gauges):
            left = 12 + index * segment
            middle = left + segment / 2
            if index:
                canvas.create_line(left, 42, left, 145, fill=MUTED)
            canvas.create_text(middle, 49, text=title, fill=ORANGE,
                               font=("Consolas", 9, "bold"))
            top, bottom = 66, 127
            rail = middle - 46
            canvas.create_line(rail, top, rail, bottom, fill=CREAM, width=2)
            for tick in range(5):
                y = bottom - tick * (bottom - top) / 4
                canvas.create_line(rail, y, rail + 10, y, fill=CREAM)
            canvas.create_text(rail + 15, top, anchor="w", text=f"{maximum:g}",
                               fill=MUTED, font=("Consolas", 8))
            canvas.create_text(rail + 15, bottom, anchor="w", text="0",
                               fill=MUTED, font=("Consolas", 8))
            if number is not None:
                fraction = max(0.0, min(1.0, number / maximum))
                y = bottom - fraction * (bottom - top)
                canvas.create_polygon(rail - 3, y, rail - 13, y - 6,
                                      rail - 13, y + 6, fill=ORANGE)
            box_left, box_right = middle + 8, middle + 76
            canvas.create_rectangle(box_left, 91, box_right, 117, outline=ORANGE)
            canvas.create_text((box_left + box_right) / 2, 104, text=value, fill=CREAM,
                               font=("Consolas", 10, "bold"))
        canvas.create_line(8, 145, width - 8, 145, fill=ORANGE)
        canvas.create_text(18, 159, anchor="w", text="SAVED LENOVO_BATTERY VALUES  /  DISPLAY SCALES ONLY",
                           fill=MUTED, font=("Consolas", 8))
