# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Read-only battery illustration with saved Lenovo_Battery callouts."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from psum.gui.assets import CHASSIS_IMAGE
from psum.gui.dashboard import BACKGROUND, CREAM, MUTED, ORANGE
from psum.gui.snapshot_gauges import gauge_values




def _saved_value(value: object) -> str:
    return str(value).strip() if value not in (None, "") and str(value).strip() else "Not available"


def chassis_values(data: dict[str, object]) -> list[tuple[str, str]]:
    """Only the selected saved WMI row supplies values; capacity follows Performance."""
    capacity = gauge_values(data)[1][1]
    return [
        ("STATUS", _saved_value(data.get("Status"))),
        ("LENOVO HEALTH", _saved_value(data.get("BatteryHealth"))),
        ("CAPACITY HEALTH", capacity if capacity != "--" else "Not available"),
        ("VOLTAGE", _saved_value(data.get("Voltage"))),
        ("TEMPERATURE", _saved_value(data.get("Temperature"))),
        ("POWER", _saved_value(data.get("Wattage"))),
        ("ADAPTER", _saved_value(data.get("Adapter"))),
    ]


class SnapshotChassis(ttk.Frame):
    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master)
        self._chassis_image = tk.PhotoImage(file=str(CHASSIS_IMAGE)).subsample(3, 3)
        self.canvas = tk.Canvas(
            self, height=430, bg=BACKGROUND, highlightthickness=1,
            highlightbackground=ORANGE,
        )
        self.canvas.pack(fill="both", expand=True)
        self.data: dict[str, object] = {}
        self.identity = "--"
        self.canvas.bind("<Configure>", lambda _event: self._draw())

    def show(self, data: dict[str, object]) -> None:
        self.data = data
        self.identity = str(data.get("BarCode") or data.get("BatteryID") or "--")
        self._draw()

    def _draw(self) -> None:
        canvas = self.canvas
        canvas.delete("all")
        width = max(canvas.winfo_width(), 1)
        height = max(canvas.winfo_height(), 1)
        canvas.create_text(
            16, 17, anchor="w", text="04 / CHASSIS  ·  BATTERY DIAGNOSTICS",
            fill=ORANGE, font=("Consolas", 11, "bold"),
        )
        canvas.create_text(
            width - 16, 17, anchor="e", text=self.identity,
            fill=CREAM, font=("Consolas", 9, "bold"),
        )
        canvas.create_line(8, 35, width - 8, 35, fill=ORANGE)

        # The illustration stays monochrome. Leaders terminate at its border,
        # so endpoints cannot imply a sensor or internal component location.
        image_width, image_height = self._chassis_image.width(), self._chassis_image.height()
        plate_width, plate_height = image_width + 18, image_height + 60
        center_x, center_y = width / 2, height / 2 - 6
        image_left, image_right = center_x - plate_width / 2, center_x + plate_width / 2
        image_top, image_bottom = center_y - plate_height / 2, center_y + plate_height / 2
        canvas.create_rectangle(
            image_left, image_top, image_right, image_bottom,
            fill="white", outline=MUTED,
        )
        canvas.create_image(center_x, center_y - 21, image=self._chassis_image)
        canvas.create_text(
            center_x, image_bottom - 31,
            text="BMS: TOP  /  CONNECTOR: LEFT CENTER",
            fill=BACKGROUND, font=("Consolas", 8, "bold"),
        )
        canvas.create_text(
            center_x, image_bottom - 13,
            text="BATTERY ILLUSTRATION / REFERENCE ONLY",
            fill=BACKGROUND, font=("Consolas", 8, "bold"),
        )

        values = chassis_values(self.data)
        first_line, last_line = 76, height - 91
        sides = ((values[:3], "left"), (values[3:], "right"))
        for entries, side in sides:
            count = len(entries)
            for index, (label, value) in enumerate(entries):
                line_y = first_line + (last_line - first_line) * index / (count - 1)
                anchor_y = image_top + 29 + (plate_height - 58) * index / (count - 1)
                if side == "left":
                    text_x, text_width = 16, max(80, image_left - 42)
                    edge_x, elbow_x = image_left, image_left - 16
                    line_end = text_x
                else:
                    text_x = image_right + 28
                    text_width = max(80, width - text_x - 16)
                    edge_x, elbow_x = image_right, image_right + 16
                    line_end = text_x + text_width
                canvas.create_line(
                    line_end, line_y, elbow_x, line_y, edge_x, anchor_y,
                    fill=MUTED, width=1, tags=("leader",),
                )
                canvas.create_oval(
                    edge_x - 2, anchor_y - 2, edge_x + 2, anchor_y + 2,
                    fill=ORANGE, outline="", tags=("endpoint",),
                )
                canvas.create_text(
                    text_x, line_y + 8, anchor="w", text=label,
                    fill=ORANGE, font=("Consolas", 9, "bold"), tags=("callout_label",),
                )
                canvas.create_text(
                    text_x, line_y + 27, anchor="nw", text=value,
                    width=text_width, fill=CREAM if value != "Not available" else MUTED,
                    font=("Consolas", 10, "bold"), tags=("callout_value",),
                )

        canvas.create_line(8, height - 28, width - 8, height - 28, fill=ORANGE)
        canvas.create_text(
            16, height - 14, anchor="w",
            text="SAVED LENOVO_BATTERY DATA  /  NOT LIVE  /  NO SAFETY VERDICT",
            fill=MUTED, font=("Consolas", 8),
        )
