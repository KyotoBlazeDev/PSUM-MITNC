# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Normalize Tk wheel events across the window systems."""

import tkinter as tk


def scroll_units(event: tk.Event) -> int:
    if event.num == 4:
        return -1
    if event.num == 5:
        return 1
    return -int(event.delta / 120)
