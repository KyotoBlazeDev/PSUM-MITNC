# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Capacity and cycle-count trends from saved Lenovo WMI observations."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from psum.battery.lenovo_snapshot import LenovoBatterySnapshot
from psum.gui.dashboard import BACKGROUND, CREAM, MUTED, ORANGE
from psum.battery.snapshot_metrics import battery_key, significant_snapshot_changes, trend_points


class SnapshotTrends(ttk.Frame):
    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master)
        self.canvas = tk.Canvas(self, height=260, bg=BACKGROUND, highlightthickness=1,
                                highlightbackground=ORANGE)
        self.canvas.pack(fill="both", expand=True)
        self.points: list[tuple[str, float | None, float | None]] = []
        self.identity = "--"
        self.canvas.bind("<Configure>", lambda _event: self._draw())

    def show(self, snapshots: list[LenovoBatterySnapshot], selected: LenovoBatterySnapshot | None) -> None:
        self.points = trend_points(snapshots, selected) if selected is not None else []
        self.identity = (
            str(selected.data.get("BarCode") or selected.data.get("BatteryID") or "--")
            if selected is not None else "--"
        )
        self._draw()

    def _draw(self) -> None:
        canvas = self.canvas
        canvas.delete("all")
        width, height = max(canvas.winfo_width(), 500), max(canvas.winfo_height(), 220)
        canvas.create_text(16, 17, anchor="w", text="02 / SNAPSHOT TRENDS",
                           fill=ORANGE, font=("Consolas", 11, "bold"))
        canvas.create_text(width - 16, 17, anchor="e", text=f"BATTERY {self.identity}",
                           fill=CREAM, font=("Consolas", 9, "bold"))
        canvas.create_line(8, 35, width - 8, 35, fill=ORANGE)
        if not self.points:
            canvas.create_text(width / 2, height / 2, text="NO SAVED TREND FOR THIS BATTERY",
                               fill=MUTED, font=("Consolas", 11))
            return
        self._series("CAPACITY HEALTH %", 1, 52, (height - 78) / 2, width)
        self._series("CYCLE COUNT", 2, 52 + (height - 78) / 2, (height - 78) / 2, width)
        canvas.create_text(16, height - 10, anchor="w",
                           text="X-AXIS: PSUM QUERY DATES  /  VANTAGE UPDATE TIME UNKNOWN",
                           fill=MUTED, font=("Consolas", 8))

    def _series(self, label: str, value_index: int, top: float, span: float, width: int) -> None:
        canvas = self.canvas
        left, right = 165, width - 25
        bottom = top + span - 18
        canvas.create_text(16, top + 8, anchor="w", text=label,
                           fill=ORANGE, font=("Consolas", 9, "bold"))
        values = [point[value_index] for point in self.points if point[value_index] is not None]
        if not values:
            canvas.create_text(left, top + 12, anchor="w", text="UNAVAILABLE",
                               fill=MUTED, font=("Consolas", 9))
            return
        low, high = min(values), max(values)
        if low == high:
            low, high = low - 1, high + 1
        canvas.create_line(left, bottom, right, bottom, fill=MUTED)
        canvas.create_text(left, bottom + 10, anchor="w", text=self.points[0][0][5:],
                           fill=MUTED, font=("Consolas", 8))
        canvas.create_text(right, bottom + 10, anchor="e", text=self.points[-1][0][5:],
                           fill=MUTED, font=("Consolas", 8))
        previous = None
        for index, point in enumerate(self.points):
            value = point[value_index]
            if value is None:
                previous = None
                continue
            x = left + (right - left) * (index / max(1, len(self.points) - 1))
            y = bottom - 7 - (value - low) / (high - low) * max(10, span - 38)
            if previous is not None:
                canvas.create_line(previous[0], previous[1], x, y, fill=ORANGE, width=2)
            canvas.create_rectangle(x - 3, y - 3, x + 3, y + 3, fill=ORANGE, outline=ORANGE)
            previous = (x, y)
        latest = next((point[value_index] for point in reversed(self.points)
                       if point[value_index] is not None), None)
        if latest is not None:
            suffix = "%" if value_index == 1 else ""
            canvas.create_text(16, top + 28, anchor="w", text=f"LATEST {latest:.1f}{suffix}" if suffix
                               else f"LATEST {latest:g}", fill=CREAM, font=("Consolas", 9))
