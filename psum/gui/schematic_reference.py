# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Read-only parts map for the user-supplied L15 Gen 2 HMM illustration."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from psum.gui.assets import SCHEMATIC
from psum.gui.mousewheel import scroll_units
from psum.gui.dashboard import BACKGROUND, CREAM, MUTED, ORANGE


from psum.gui.hardware_parts import PARTS


def open_schematic_reference(parent: tk.Misc) -> tk.Toplevel:
    window = tk.Toplevel(parent)
    window.title("L15 Gen 2 / HMM parts reference")
    window.geometry("870x630")
    window.minsize(760, 580)
    window.configure(bg=BACKGROUND)
    window.transient(parent.winfo_toplevel())
    window.bind("<Escape>", lambda _event: window.destroy())
    ttk.Label(window, text="HMM / POWER SYSTEM PARTS", style="Heading.TLabel").pack(
        anchor="w", padx=16, pady=(12, 4))
    ttk.Label(window, text="L15 Gen 2 exploded view · parts reference only · no automatic fault diagnosis").pack(
        anchor="w", padx=16, pady=(0, 10))
    tk.Label(
        window, text="Only use a Lenovo-authorized service provider to repair your product.",
        bg=BACKGROUND, fg=ORANGE, anchor="w", font=("Consolas", 10, "bold"),
    ).pack(fill="x", padx=16, pady=(0, 10))
    body = ttk.Frame(window)
    body.pack(fill="both", expand=True, padx=16, pady=(0, 12))
    body.columnconfigure(1, weight=1)
    body.rowconfigure(0, weight=1)
    image_frame = ttk.Frame(body)
    image_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
    image_frame.rowconfigure(0, weight=1)
    image_frame.columnconfigure(0, weight=1)
    image_canvas = tk.Canvas(image_frame, width=407, bg=CREAM, highlightthickness=1,
                             highlightbackground=ORANGE)
    image_canvas.grid(row=0, column=0, sticky="nsew")
    image_scroll = ttk.Scrollbar(image_frame, orient="vertical", command=image_canvas.yview)
    image_scroll.grid(row=0, column=1, sticky="ns")
    image_canvas.configure(yscrollcommand=image_scroll.set)
    image = tk.PhotoImage(file=str(SCHEMATIC))
    image_canvas.image = image
    image_canvas.create_image(0, 0, image=image, anchor="nw")
    image_canvas.configure(scrollregion=(0, 0, image.width(), image.height()))

    legend_frame = ttk.Frame(body)
    legend_frame.grid(row=0, column=1, sticky="nsew")
    legend_frame.rowconfigure(0, weight=1)
    legend_frame.columnconfigure(0, weight=1)
    legend_canvas = tk.Canvas(legend_frame, bg=BACKGROUND, highlightthickness=0)
    legend_canvas.grid(row=0, column=0, sticky="nsew")
    legend_scroll = ttk.Scrollbar(legend_frame, orient="vertical", command=legend_canvas.yview)
    legend_scroll.grid(row=0, column=1, sticky="ns")
    legend_canvas.configure(yscrollcommand=legend_scroll.set)
    legend = tk.Frame(legend_canvas, bg=BACKGROUND)
    legend_window = legend_canvas.create_window((0, 0), window=legend, anchor="nw")
    legend.bind("<Configure>", lambda _event: legend_canvas.configure(
        scrollregion=legend_canvas.bbox("all")))
    legend_canvas.bind("<Configure>", lambda event: legend_canvas.itemconfigure(
        legend_window, width=event.width))
    for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        image_canvas.bind(sequence, lambda event: image_canvas.yview_scroll(scroll_units(event), "units"))
        legend_canvas.bind(sequence, lambda event: legend_canvas.yview_scroll(scroll_units(event), "units"))
    for index, (number, title, detail) in enumerate(PARTS):
        emphasis = index < 2
        row = tk.Frame(legend, bg=BACKGROUND, highlightbackground=ORANGE if emphasis else MUTED,
                       highlightthickness=1)
        row.pack(fill="x", pady=(0, 7))
        tk.Label(row, text=number, bg=ORANGE if emphasis else BACKGROUND,
                 fg=BACKGROUND if emphasis else ORANGE, width=7,
                 font=("Consolas", 11, "bold")).pack(side="left", fill="y")
        text = tk.Frame(row, bg=BACKGROUND)
        text.pack(side="left", fill="x", expand=True, padx=9, pady=5)
        tk.Label(text, text=title, bg=BACKGROUND, fg=CREAM, anchor="w",
                 font=("Consolas", 10, "bold")).pack(fill="x")
        tk.Label(text, text=detail, bg=BACKGROUND, fg=MUTED, anchor="w",
                 justify="left", wraplength=180, font=("Consolas", 9)).pack(fill="x")
    ttk.Label(window, text="Source: ThinkPad L14/L15 Gen 2 Hardware Maintenance Manual, major FRUs and CRUs.").pack(
        anchor="w", padx=16, pady=(0, 10))
    window.image_canvas = image_canvas
    window.legend_canvas = legend_canvas
    return window
