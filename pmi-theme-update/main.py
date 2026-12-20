# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""PSUM-PMI — Power Management Info, a member of the PSUM family."""
from pathlib import Path
import csv
import queue
import subprocess
import sys
import threading
import time

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from psum.pmi import (
    HISTORY, LINUX, POWER_SOURCE, SETTINGS, battery_list, capacity, chemistry_label,
    decode_status, load_local_data, power_status, read_json, write_json,
)

if __name__ == "__main__" and "--gtk" in sys.argv[1:]:
    from psum.gui.launch import run_gtk
    raise SystemExit(run_gtk(pmi=True))


import tkinter as tk
from tkinter import ttk, messagebox, filedialog


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("PSUM-PMI · Power Management Info")
        self.geometry("1080x740")
        self.minsize(850, 620)
        saved = load_local_data(SETTINGS, {})
        self.settings = saved if isinstance(saved, dict) else {}
        self.style = ttk.Style(self)
        self.theme_choices = ("Dark", "Light", *sorted(self.style.theme_names()))
        for name in ("psum_dark", "psum_light"):
            self.style.theme_create(name, parent="clam")
        self.theme = tk.StringVar(value=self.settings.get("theme", "Dark"))
        if self.theme.get() not in self.theme_choices:
            self.theme.set("Dark")
        interval = self.settings.get("interval", 5)
        self.interval = tk.IntVar(value=interval if interval in (2, 5, 10, 30, 60) else 5)
        self.record = tk.BooleanVar(value=bool(self.settings.get("record", True)))
        history = load_local_data(HISTORY, [])
        self.history = [r for r in history if isinstance(r, dict) and
                        all(k in r for k in ("time", "source", "state", "percent"))][-2000:] if isinstance(history, list) else []
        self.events = queue.Queue()
        self.syncing = False
        self.batteries = []
        self.current = None
        self.started = time.time()
        self.last_record = 0
        self.build()
        self.apply_theme()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(100, self.poll)
        self.after(100, self.sync)
        self.after(100, self.consume)

    def build(self):
        header = ttk.Frame(self, padding=(28, 20))
        header.pack(fill="x")
        ttk.Label(header, text="PSUM / PMI", style="Brand.TLabel").pack(side="left")
        ttk.Label(header, text="POWER MANAGEMENT INFO  ·  PREVIEW 1.0", style="Muted.TLabel").pack(side="left", padx=22)
        self.sync_button = ttk.Button(header, text="PMISync ↻", command=self.sync)
        self.sync_button.pack(side="right")
        self.book = ttk.Notebook(self)
        self.book.pack(fill="both", expand=True, padx=28, pady=(0, 12))
        self.tabs = {}
        for name in ("Power", "Stats", "Exp", "Info", "List", "Timeline", "Calibrate", "Settings"):
            frame = ttk.Frame(self.book, padding=22)
            self.book.add(frame, text=f"  {name}  ")
            self.tabs[name] = frame
        power = self.tabs["Power"]
        ttk.Label(power, text="Your power, at a glance", style="Title.TLabel").pack(anchor="w")
        ttk.Label(power, text=f"Live readings from {POWER_SOURCE}", style="Muted.TLabel").pack(anchor="w", pady=(5, 20))
        self.level = ttk.Label(power, text="—", style="Level.TLabel")
        self.level.pack(anchor="w")
        self.bar = ttk.Progressbar(power, maximum=100)
        self.bar.pack(fill="x", pady=(8, 24))
        self.power_values = {}
        for label in ("Power state", "Power source", "Estimated remaining", "Battery saver", "Last updated"):
            row = ttk.Frame(power)
            row.pack(fill="x", pady=8)
            ttk.Label(row, text=label, style="Muted.TLabel", width=24).pack(side="left")
            value = ttk.Label(row, text="Waiting for power data…", style="Value.TLabel")
            value.pack(side="left")
            self.power_values[label] = value
        self.stats = self.text_panel("Stats", "Battery statistics")
        self.exp = self.text_panel("Exp", "Your power journey")
        info = self.tabs["Info"]
        ttk.Label(info, text="Battery information", style="Title.TLabel").pack(anchor="w")
        self.selector = ttk.Combobox(info, state="readonly")
        self.selector.pack(fill="x", pady=15)
        self.selector.bind("<<ComboboxSelected>>", lambda e: self.render_info())
        self.info = tk.Text(info, wrap="word", relief="flat", font=("Segoe UI", 11), padx=14, pady=14)
        self.info.pack(fill="both", expand=True)
        self.inventory = self.table("List", ("Battery", "Device ID", "Chemistry", "Charge", "Status"))
        ttk.Label(self.tabs["List"], text="Displays up to four installed batteries. PMISync refreshes the inventory.", style="Muted.TLabel").pack(anchor="w", pady=12)
        timeline = self.tabs["Timeline"]
        ttk.Button(timeline, text="Export CSV…", command=self.export).pack(anchor="e", pady=(0, 12))
        self.timeline = self.table("Timeline", ("Time", "Source", "State", "Charge"))
        self.chart = tk.Canvas(timeline, height=150, highlightthickness=0)
        self.chart.pack(fill="x", pady=(15, 0))
        self.chart.bind("<Configure>", lambda e: self.draw_chart())
        calibration = self.text_panel("Calibrate", "Calibration guidance")
        self.set_text(calibration, "PSUM-PMI observes the battery; calibration is performed through your device manufacturer's procedure.\n\n"
                      "1. Open the manufacturer's support instructions for your exact laptop or battery model.\n\n"
                      "2. If available, use its battery gauge reset or calibration utility and follow its instructions.\n\n"
                      "3. Keep PSUM-PMI open to observe charge and power state, and review the Timeline afterward.\n\n"
                      "Calibration adjusts a charge estimate; it does not restore lost capacity. PSUM-PMI does not force a discharge or change charging controls.")
        settings = self.tabs["Settings"]
        ttk.Label(settings, text="Make PMI yours", style="Title.TLabel").pack(anchor="w", pady=(0, 20))
        ttk.Label(settings, text="Theme").pack(anchor="w")
        self.theme_picker = ttk.Combobox(settings, textvariable=self.theme, values=self.theme_choices, state="readonly", width=22)
        self.theme_picker.pack(anchor="w", pady=(6, 18))
        self.theme_picker.bind("<<ComboboxSelected>>", lambda e: self.apply_theme())
        ttk.Label(settings, text="Refresh interval (seconds)").pack(anchor="w")
        ttk.Combobox(settings, textvariable=self.interval, values=(2, 5, 10, 30, 60), state="readonly", width=22).pack(anchor="w", pady=(6, 18))
        ttk.Checkbutton(settings, text="Save a local timeline (one sample per minute, up to 2,000)", variable=self.record).pack(anchor="w", pady=8)
        ttk.Button(settings, text="Save settings", command=self.save_settings).pack(anchor="w", pady=18)
        ttk.Label(settings, text=f"Screen resolution: {self.winfo_screenwidth()} × {self.winfo_screenheight()} px", style="Muted.TLabel").pack(anchor="w")
        ttk.Label(settings, text="PSUM-PMI · A member of the PSUM family\nBased on Power Management Info by Felisitas Faya Paramesthi\nEnglish · Free · Preview 1.0\nData stays on this computer. No network sync or telemetry.", style="Muted.TLabel", justify="left").pack(anchor="w", pady=24)
        self.footer = ttk.Label(self, text="Reading system power…", style="Muted.TLabel", padding=(28, 8))
        self.footer.pack(fill="x")
        self.render_history()

    def text_panel(self, tab, title):
        frame = self.tabs[tab]
        ttk.Label(frame, text=title, style="Title.TLabel").pack(anchor="w", pady=(0, 16))
        text = tk.Text(frame, wrap="word", relief="flat", font=("Segoe UI", 12), padx=16, pady=16)
        text.pack(fill="both", expand=True)
        return text

    def table(self, tab, columns):
        container = ttk.Frame(self.tabs[tab])
        container.pack(fill="both", expand=True)
        tree = ttk.Treeview(container, columns=columns, show="headings", height=9)
        for col in columns:
            tree.heading(col, text=col)
            tree.column(col, width=150, minwidth=70)
        scroll = ttk.Scrollbar(container, command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        return tree

    @staticmethod
    def set_text(widget, content):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", content)
        widget.configure(state="disabled")

    def apply_theme(self):
        s = self.style
        selected = self.theme.get()
        if selected not in ("Dark", "Light"):
            s.theme_use(selected)
            self.bg = s.lookup("TFrame", "background") or "#f0f0f0"
            self.panel = s.lookup("Treeview", "fieldbackground") or "#ffffff"
            self.fg = s.lookup("TLabel", "foreground") or "#000000"
            self.muted = self.fg
            self.accent = s.lookup("TLabel", "foreground") or self.fg
            self.selection_bg = s.lookup("Treeview", "background", ("selected",)) or "#0078d7"
            self.selection_fg = s.lookup("Treeview", "foreground", ("selected",)) or "#ffffff"
            self.configure(bg=self.bg)
            for name, font in (("Brand.TLabel", ("Segoe UI", 22, "bold")),
                               ("Title.TLabel", ("Segoe UI", 22, "bold")),
                               ("Level.TLabel", ("Segoe UI", 64, "bold")),
                               ("Value.TLabel", ("Segoe UI", 13, "bold"))):
                s.configure(name, font=font)
            s.configure("Treeview", rowheight=32)
            self.paint_plain_widgets()
            return
        s.theme_use("psum_dark" if selected == "Dark" else "psum_light")
        dark = self.theme.get() == "Dark"
        self.bg, self.panel, self.fg, self.muted = ("#111923", "#1b2735", "#ecf2f8", "#a5b5c7") if dark else ("#edf2f7", "#ffffff", "#152538", "#52677d")
        self.accent = "#36bda7" if dark else "#087f70"
        self.selection_bg, self.selection_fg = "#287d72", "#ffffff"
        self.configure(bg=self.bg)
        s.configure(".", background=self.bg, foreground=self.fg, font=("Segoe UI", 10))
        s.configure("TFrame", background=self.bg)
        s.configure("TLabel", background=self.bg, foreground=self.fg)
        s.configure("Muted.TLabel", foreground=self.muted)
        s.configure("Brand.TLabel", font=("Segoe UI", 22, "bold"), foreground=self.accent)
        s.configure("Title.TLabel", font=("Segoe UI", 22, "bold"))
        s.configure("Level.TLabel", font=("Segoe UI", 64, "bold"), foreground=self.accent)
        s.configure("Value.TLabel", font=("Segoe UI", 13, "bold"))
        s.configure("TButton", background=self.panel, padding=(14, 9))
        s.map("TButton", background=[("disabled", self.panel), ("pressed", "#20665e"), ("active", "#287d72")],
              foreground=[("disabled", self.muted), ("active", "#ffffff")])
        s.configure("TCheckbutton", background=self.bg, foreground=self.fg)
        s.map("TCheckbutton", background=[("active", self.bg)],
              foreground=[("disabled", self.muted), ("active", self.fg)])
        s.configure("TNotebook", background=self.bg, borderwidth=0)
        s.configure("TNotebook.Tab", background=self.panel, padding=(5, 10))
        s.map("TNotebook.Tab", background=[("selected", "#287d72")], foreground=[("selected", "#ffffff")])
        s.configure("Treeview", background=self.panel, fieldbackground=self.panel, foreground=self.fg, rowheight=32)
        s.configure("Treeview.Heading", background=self.bg, foreground=self.muted, padding=8)
        s.map("Treeview", background=[("selected", "#287d72")], foreground=[("selected", "#ffffff")])
        s.configure("TCombobox", fieldbackground=self.panel, foreground=self.fg,
                    background=self.panel, arrowcolor=self.fg, bordercolor=self.muted,
                    selectbackground=self.selection_bg, selectforeground=self.selection_fg)
        s.map("TCombobox", fieldbackground=[("readonly", self.panel)],
              foreground=[("disabled", self.muted), ("readonly", self.fg)],
              background=[("active", self.panel), ("readonly", self.panel)],
              arrowcolor=[("disabled", self.muted), ("active", self.fg)])
        s.configure("Vertical.TScrollbar", background=self.panel, troughcolor=self.bg,
                    arrowcolor=self.fg, bordercolor=self.bg)
        s.map("Vertical.TScrollbar", background=[("active", self.selection_bg)])
        s.configure("Horizontal.TProgressbar", background=self.accent, troughcolor=self.panel)
        self.paint_plain_widgets()

    def paint_plain_widgets(self):
        # Combobox popup listboxes are classic Tk widgets, outside the ttk theme.
        self.option_add("*TCombobox*Listbox.background", self.panel)
        self.option_add("*TCombobox*Listbox.foreground", self.fg)
        self.option_add("*TCombobox*Listbox.selectBackground", self.selection_bg)
        self.option_add("*TCombobox*Listbox.selectForeground", self.selection_fg)

        def paint(parent):
            for child in parent.winfo_children():
                if isinstance(child, tk.Text):
                    child.configure(bg=self.panel, fg=self.fg, insertbackground=self.fg,
                                    selectbackground=self.selection_bg, selectforeground=self.selection_fg,
                                    inactiveselectbackground=self.selection_bg)
                if isinstance(child, ttk.Combobox):
                    # Restyle already-created popups as well as future ones.
                    popup = self.tk.call("ttk::combobox::PopdownWindow", str(child))
                    self.tk.call(str(popup) + ".f.l", "configure",
                                 "-background", self.panel, "-foreground", self.fg,
                                 "-selectbackground", self.selection_bg,
                                 "-selectforeground", self.selection_fg)
                paint(child)
        paint(self)
        self.chart.configure(bg=self.panel)
        self.draw_chart()

    def poll(self):
        try:
            self.current = power_status()
            p = self.current
            self.level.configure(text=f"{p['percent']}%" if p['percent'] is not None else "—")
            self.bar['value'] = p['percent'] or 0
            seconds = p['seconds']
            remaining = f"{seconds // 3600}h {(seconds % 3600) // 60}m" if seconds is not None else "Not reported"
            for key, value in {"Power state": p['state'], "Power source": p['source'],
                               "Estimated remaining": remaining, "Battery saver": ("Not reported" if p["saver"] is None else "On" if p["saver"] else "Off"),
                               "Last updated": time.strftime("%H:%M:%S")}.items():
                self.power_values[key].configure(text=value)
            self.footer.configure(text=f"Live · {POWER_SOURCE} · PSUM-PMI")
            if self.record.get() and time.time() - self.last_record >= 60:
                self.history.append(dict(time=time.strftime("%Y-%m-%d %H:%M:%S"), **p))
                self.history = self.history[-2000:]
                self.last_record = time.time()
                try:
                    write_json(HISTORY, self.history)
                except OSError as exc:
                    self.footer.configure(text=f"Live · Timeline could not be saved: {exc}")
                self.render_history()
        except OSError as exc:
            self.current = None
            self.level.configure(text="—")
            self.bar['value'] = 0
            for value in self.power_values.values():
                value.configure(text="Unavailable")
            self.footer.configure(text=f"Monitoring unavailable: {exc}")
        self.render_stats()
        self.after(self.interval.get() * 1000, self.poll)

    def sync(self):
        if self.syncing:
            return
        self.syncing = True
        self.sync_button.configure(text="Syncing…", state="disabled")
        def worker():
            try:
                self.events.put((battery_list(), None))
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                self.events.put(([], str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def consume(self):
        try:
            batteries, error = self.events.get_nowait()
            self.syncing = False
            self.sync_button.configure(text="PMISync ↻", state="normal")
            self.batteries = batteries[:4]
            self.inventory.delete(*self.inventory.get_children())
            for b in self.batteries:
                percent = b.get('EstimatedChargeRemaining')
                self.inventory.insert("", "end", values=(b.get("Name") or "Battery", b.get("DeviceID") or "—",
                    chemistry_label(b.get("Chemistry")),
                    f"{percent}%" if isinstance(percent, (int, float)) and 0 <= percent <= 100 else "—", b.get("Status") or "Unknown"))
            self.selector['values'] = [b.get("Name") or f"Battery {i+1}" for i, b in enumerate(self.batteries)]
            if self.batteries:
                self.selector.current(0)
            else:
                self.selector.set("")
            self.render_info(error)
            if error:
                messagebox.showwarning("PMISync", f"Could not refresh battery inventory.\n\n{error}")
            elif len(batteries) > 4:
                self.footer.configure(text=f"PMISync found {len(batteries)} batteries; displaying the first four.")
        except queue.Empty:
            pass
        self.after(200, self.consume)

    def render_info(self, error=None):
        index = self.selector.current()
        if not self.batteries or index < 0:
            self.set_text(self.info, error or "No installed batteries were reported by the operating system. AC-only computers can still show power status.")
            return
        b = self.batteries[index]
        design, full = b.get("DesignCapacity"), b.get("FullChargeCapacity")
        health = f"{full / design * 100:.1f}%" if design and full else "Not reported"
        voltage_label = "Minimum design voltage" if LINUX else "Design voltage"
        self.set_text(self.info, f"{b.get('Name') or 'Battery'}\n\nDevice ID: {b.get('DeviceID') or 'Not reported'}\n\n"
                      f"Chemistry: {chemistry_label(b.get('Chemistry'))}\n\n"
                      f"Design capacity: {capacity(design)}\n\nFull charge capacity: {capacity(full)}\n\n"
                      f"Capacity ratio (full / design): {health}\n\n{voltage_label}: {capacity(b.get('DesignVoltage'), 'mV')}\n\n"
                      "Details refresh with PMISync. Available details depend on the battery driver and firmware.")

    def render_stats(self):
        levels = [r['percent'] for r in self.history if isinstance(r['percent'], (int, float))]
        summary = f"Recorded samples: {len(self.history):,}\n\n"
        if levels:
            summary += (f"Lowest recorded charge: {min(levels)}%\n\n"
                        f"Highest recorded charge: {max(levels)}%\n\n"
                        f"Average recorded charge: {sum(levels) / len(levels):.1f}%\n\n")
        else:
            summary += "Charge statistics will appear when the system reports battery levels."
        self.set_text(self.stats, summary)
        elapsed = int(time.time() - self.started)
        first = self.history[0]['time'] if self.history else "No saved samples yet"
        self.set_text(self.exp, f"PSUM-PMI · Your power journey\n\nSession duration: {elapsed // 3600}h {(elapsed % 3600) // 60}m\n\n"
                      f"First retained sample: {first}\n\nRetained observations: {len(self.history):,}\n\n"
                      f"Current state: {self.current['state'] if self.current else 'Unavailable'}\n\n"
                      "Follow changes in power source and charge in the Timeline. Export your observations as CSV to keep a longer record.\n\n"
                      "The timeline records observations while this app is open; gaps are not estimates of battery usage.")

    def render_history(self):
        self.timeline.delete(*self.timeline.get_children())
        for r in reversed(self.history[-200:]):
            self.timeline.insert("", "end", values=(r['time'], r['source'], r['state'],
                                                       f"{r['percent']}%" if r['percent'] is not None else "—"))
        if hasattr(self, "panel"):
            self.draw_chart()

    def draw_chart(self):
        if not hasattr(self, "panel"):
            return
        self.chart.delete("all")
        width, height = max(self.chart.winfo_width(), 300), 150
        for level in (0, 50, 100):
            y = 120 - level
            self.chart.create_line(40, y, width-15, y, fill=self.muted)
            self.chart.create_text(20, y, text=str(level), fill=self.muted, font=("Segoe UI", 8))
        samples = self.history[-100:]
        segment = []
        for i, r in enumerate(samples):
            if isinstance(r['percent'], (int, float)):
                segment.extend((40 + i * (width-55) / max(len(samples)-1, 1), 120 - r['percent']))
            else:
                if len(segment) >= 4:
                    self.chart.create_line(*segment, fill=self.accent, width=3)
                segment = []
        if len(segment) >= 4:
            self.chart.create_line(*segment, fill=self.accent, width=3)
        elif len(segment) == 2:
            x, y = segment
            self.chart.create_oval(x-3, y-3, x+3, y+3, fill=self.accent, outline="")
        self.chart.create_text(width/2, 140, text="Charge % · last 100 observations (equally spaced)", fill=self.muted, font=("Segoe UI", 9))

    def save_settings(self):
        self.apply_theme()
        try:
            write_json(SETTINGS, dict(theme=self.theme.get(), interval=self.interval.get(), record=self.record.get()))
            self.footer.configure(text="Settings saved · Applied to PSUM-PMI")
        except OSError as exc:
            messagebox.showerror("Settings", str(exc))

    def export(self):
        path = filedialog.asksaveasfilename(title="Export timeline", defaultextension=".csv", filetypes=[("CSV", "*.csv")], initialfile="PSUM-PMI-timeline.csv")
        if path:
            try:
                with open(path, "w", newline="", encoding="utf-8-sig") as stream:
                    writer = csv.DictWriter(stream, fieldnames=("time", "source", "state", "percent", "seconds", "saver", "present"), extrasaction="ignore")
                    writer.writeheader()
                    writer.writerows(self.history)
                self.footer.configure(text=f"Timeline exported to {path}")
            except OSError as exc:
                messagebox.showerror("Export", str(exc))

    def close(self):
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
