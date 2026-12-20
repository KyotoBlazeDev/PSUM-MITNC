# SPDX-License-Identifier: LicenseRef-MITNC-1.0
from __future__ import annotations

import sys
import threading
from queue import Empty, SimpleQueue
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from psum.battery.linux import LinuxBatteryProvider
from psum.battery.telemetry import BatteryTelemetry, WindowsBatteryProvider
from psum.battery.polling import has_live_reading, polling_delay_ms
from psum.battery.design_reference import with_lenovo_design_reference
from psum.gui.assets import APP_ICON
from psum.gui.battery_info import BatteryInfo
from psum.gui.mousewheel import scroll_units
from psum.gui.teletext import TeletextWindow
from psum.battery.thresholds import ChargeThresholds
from psum.battery.lenovo_snapshot import LenovoBatteryProvider
from psum.checkin.storage import CheckInStorage
from psum.checkin.database_backup import backup_database, restore_database
from psum.gui.battery_check_dialog import BatteryCheckDialog
from psum.gui.battery_history import BatteryHistory
from psum.gui.battery_storage import BatteryStorageView
from psum.gui.dashboard import BACKGROUND, CREAM, DEEP, MUTED, ORANGE, PANEL, Dashboard, display_scale
from psum.gui.data_sources import BatteryDataSources
from psum.gui.lenovo_snapshot import LenovoSnapshotView
from psum.gui.snapshot_trends import significant_snapshot_changes
from psum.gui.schematic_reference import open_schematic_reference
from psum.gui.threshold_diagnostics import ThresholdDiagnostics
from psum.gui.tip_flashcards import TipFlashcards
from psum.gui.settings import SettingsDialog
from psum.utils.paths import database_path


LENOVO_BATTERY_QA_URL = "https://support.lenovo.com/solutions/ht509084"
REFRESH_INTERVALS_MS = {
    "10 sec": 10_000,
    "30 sec": 30_000,
    "1 min": 60_000,
    "2 min": 120_000,
    "5 min": 300_000,
}


def _saved_refresh_label(value: str | None) -> str:
    return next(
        (label for label, milliseconds in REFRESH_INTERVALS_MS.items()
         if value == str(milliseconds // 1000)),
        "10 sec",
    )


def _saved_thresholds(start: str | None, stop: str | None) -> ChargeThresholds:
    try:
        return ChargeThresholds(int(start), int(stop))
    except (TypeError, ValueError):
        return ChargeThresholds()


def _can_record_checkin(telemetry: BatteryTelemetry) -> bool:
    return telemetry.per_battery_issue is None and telemetry.battery_present is not False


class MainWindow(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("PSUM Check Interrogation")
        self._app_icon = tk.PhotoImage(file=str(APP_ICON))
        self.iconphoto(True, self._app_icon)
        scale = display_scale(self)
        self.geometry(f"{round(1000 * scale)}x{round(760 * scale)}")
        self.minsize(round(820 * scale), round(640 * scale))
        self.configure(bg=BACKGROUND)
        linux = sys.platform.startswith("linux")
        self.provider = LinuxBatteryProvider() if linux else WindowsBatteryProvider()
        self.lenovo_provider = None if linux else LenovoBatteryProvider()
        self.storage = CheckInStorage(database_path())
        self.telemetry: BatteryTelemetry | None = None
        self._last_updated: str | None = None
        self._reading = False
        self._refresh_pending = False
        self._poll_failures = 0
        self._teletext = None
        self._telemetry_state = "WAITING FOR READING"
        self._lenovo_reference_rows = []
        self._lenovo_reference_time = None
        self._auto_inhibit = tk.BooleanVar(value=False)
        self._display_brightness = tk.IntVar(value=100)
        self._panel_brightness = tk.IntVar(value=100)
        self._dim_items = {}
        self._results: SimpleQueue[tuple[BatteryTelemetry | None, str | None]] = SimpleQueue()
        self._snapshot_results: SimpleQueue[
            tuple[list[dict[str, object]] | None, datetime | None, str | None]
        ] = SimpleQueue()
        self._closing = False
        self._refresh_job: str | None = None
        self._refresh_interval = tk.StringVar(
            value=_saved_refresh_label(self.storage.get_setting("refresh_interval_seconds"))
        )
        self._error_shown = False
        self._compact = False
        self._launch_reminder_shown = False
        self._launch_reminders = tk.BooleanVar(value=self.storage.get_setting("launch_reminders") == "1")
        self._build()
        self._apply_theme(self.storage.get_setting("theme") or "PSUM cockpit")
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<<CheckInSaved>>", self.history.refresh)
        self.bind("<<BatteryInfoRequested>>", lambda _event: self.open_battery_info())
        self.refresh()
        if self.lenovo_provider is not None:
            threading.Thread(target=self._read_lenovo_snapshot_in_background, daemon=True).start()
            self.after(100, self._collect_lenovo_snapshot)

    def _build(self) -> None:
        menu = tk.Menu(self)
        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(label="Settings…", accelerator="Ctrl+,", command=self.open_settings)
        file_menu.add_separator()
        file_menu.add_command(label="Back up database…", command=self._backup_database)
        file_menu.add_command(label="Restore database…", command=self._restore_database)
        menu.add_cascade(label="File", menu=file_menu)
        view_menu = tk.Menu(menu, tearoff=False)
        view_menu.add_command(label="Battery Info…", command=self.open_battery_info)
        view_menu.add_command(label="Teletext mode…", command=self.open_teletext)
        menu.add_cascade(label="View", menu=view_menu)
        self.configure(menu=menu)
        self.bind("<Control-comma>", lambda _event: self._invoke_key(self.open_settings))
        style = ttk.Style(self)
        self._builtin_themes = tuple(sorted(style.theme_names()))
        style.theme_create("psum_cockpit", parent="clam")
        style.theme_use("psum_cockpit")
        style.configure("TFrame", background=BACKGROUND)
        style.configure("TLabel", background=BACKGROUND, foreground=CREAM, font=("Consolas", 10))
        style.configure("Heading.TLabel", font=("Consolas", 11, "bold"), foreground=ORANGE)
        style.configure("TButton", background=PANEL, foreground=CREAM, bordercolor=MUTED,
                        darkcolor=PANEL, lightcolor=PANEL, font=("Consolas", 10, "bold"), padding=7)
        style.map("TButton", background=[("active", ORANGE), ("disabled", DEEP)],
                  foreground=[("active", BACKGROUND), ("disabled", MUTED)])
        style.configure("TNotebook", background=BACKGROUND, borderwidth=0)
        style.layout("W8.TNotebook.Tab", [])
        style.configure("W8.TNotebook", background=BACKGROUND, borderwidth=0)
        style.configure("TNotebook.Tab", background=DEEP, foreground=MUTED,
                        bordercolor=MUTED, font=("Consolas", 10, "bold"), padding=(14, 9))
        style.map("TNotebook.Tab", background=[("selected", ORANGE), ("active", PANEL)],
                  foreground=[("selected", BACKGROUND), ("active", CREAM)])
        style.configure("TLabelframe", background=BACKGROUND, foreground=ORANGE, bordercolor=MUTED)
        style.configure("TLabelframe.Label", background=BACKGROUND, foreground=ORANGE, font=("Consolas", 10, "bold"))
        style.configure("Treeview", background=DEEP, foreground=CREAM, fieldbackground=DEEP,
                        bordercolor=MUTED, rowheight=25, font=("Consolas", 10))
        style.configure("Treeview.Heading", background=PANEL, foreground=ORANGE,
                        bordercolor=MUTED, font=("Consolas", 10, "bold"))
        style.map("Treeview", background=[("selected", ORANGE)], foreground=[("selected", BACKGROUND)])
        style.map("Treeview.Heading", background=[("active", PANEL)])
        style.configure("TEntry", fieldbackground=DEEP, foreground=CREAM, insertcolor=ORANGE)
        style.configure("TCombobox", fieldbackground=DEEP, background=PANEL, foreground=CREAM,
                        arrowcolor=ORANGE)
        style.map("TCombobox", fieldbackground=[("readonly", DEEP)],
                  foreground=[("readonly", CREAM)])
        style.configure("TSpinbox", fieldbackground=DEEP, background=PANEL, foreground=CREAM,
                        arrowcolor=ORANGE, insertcolor=ORANGE, arrowsize=16,
                        padding=(5, 4), font=("Consolas", 11))
        style.configure("Vertical.TScrollbar", background=PANEL, troughcolor=DEEP,
                        arrowcolor=ORANGE)
        style.configure("Horizontal.TScrollbar", background=PANEL, troughcolor=DEEP,
                        arrowcolor=ORANGE)
        toolbar = ttk.Frame(self, padding=(16, 12))
        toolbar.pack(fill="x")
        self._toolbar = toolbar
        ttk.Label(toolbar, text="PSUM  /  POWER SYSTEMS", font=("Consolas", 16, "bold"), foreground=ORANGE).pack(side="left")
        ttk.Button(toolbar, text="REFRESH", command=self.refresh).pack(side="right")
        self.interval_selector = ttk.Combobox(
            toolbar, textvariable=self._refresh_interval,
            values=tuple(REFRESH_INTERVALS_MS), state="readonly", width=7,
        )
        self.interval_selector.pack(side="right", padx=(5, 10))
        self.interval_selector.bind("<<ComboboxSelected>>", self._change_refresh_interval)
        ttk.Label(toolbar, text="AUTO", foreground=ORANGE).pack(side="right")
        ttk.Button(
            toolbar, text="Lenovo Battery Q&A", command=self.open_lenovo_battery_qa
        ).pack(side="right", padx=(0, 8))
        ttk.Checkbutton(toolbar, text="Remind at launch", variable=self._launch_reminders,
                        command=self._save_reminder_preference).pack(side="right", padx=(0, 8))
        self.check_button = ttk.Button(toolbar, text="Record check-in", command=self.open_checkin, state="disabled")
        self.check_button.pack(side="right", padx=8)
        notebook = ttk.Notebook(self, style="W8.TNotebook")
        overview = ttk.Frame(notebook)
        overview.columnconfigure(0, weight=1)
        overview.rowconfigure(0, weight=1)
        overview_canvas = tk.Canvas(overview, bg=BACKGROUND, highlightthickness=0, borderwidth=0)
        overview_scrollbar = tk.Scrollbar(
            overview, orient="vertical", command=overview_canvas.yview,
            bg=PANEL, activebackground=ORANGE, troughcolor=DEEP,
            borderwidth=0, highlightthickness=0, width=14,
        )
        def update_overview_scrollbar(*_: object) -> None:
            overview_canvas.configure(scrollregion=overview_canvas.bbox("all"))
            content_height = overview_content.winfo_reqheight()
            if content_height > overview_canvas.winfo_height():
                overview_scrollbar.grid()
            else:
                overview_scrollbar.grid_remove()
                overview_canvas.yview_moveto(0)

        overview_canvas.configure(yscrollcommand=overview_scrollbar.set)
        overview_canvas.grid(row=0, column=0, sticky="nsew")
        overview_scrollbar.grid(row=0, column=1, sticky="ns")
        overview_content = ttk.Frame(overview_canvas)
        overview_window = overview_canvas.create_window((0, 0), window=overview_content, anchor="nw")
        overview_content.bind(
            "<Configure>",
            update_overview_scrollbar,
        )
        overview_canvas.bind(
            "<Configure>",
            lambda event: (overview_canvas.itemconfigure(overview_window, width=event.width),
                           update_overview_scrollbar()),
        )
        self._overview_canvas = overview_canvas
        self._overview_tab = overview
        self._notebook = notebook
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind_all(sequence, self._scroll_overview, add="+")
        self.dashboard = Dashboard(overview_content)
        self.dashboard.pack(fill="x", padx=8, pady=(8, 0))
        self.tips = TipFlashcards(overview_content)
        self.tips.pack(fill="x", padx=16, pady=(6, 0))
        self.thresholds = ThresholdDiagnostics(overview_content)
        saved_thresholds = _saved_thresholds(
            self.storage.get_setting("threshold_start"),
            self.storage.get_setting("threshold_stop"),
        )
        self.thresholds.start.set(saved_thresholds.start_percent)
        self.thresholds.stop.set(saved_thresholds.stop_percent)
        ttk.Button(
            self.thresholds, text="Save comparison", command=self._save_thresholds
        ).grid(row=0, column=4, padx=(8, 0))
        self.threshold_save_status = ttk.Label(self.thresholds, text="")
        self.threshold_save_status.grid(row=2, column=0, columnspan=5, sticky="w")
        self.thresholds.start.trace_add(
            "write", lambda *_: self.threshold_save_status.configure(text="")
        )
        self.thresholds.stop.trace_add(
            "write", lambda *_: self.threshold_save_status.configure(text="")
        )
        self.thresholds.pack(fill="x", padx=16, pady=8)
        self.dashboard.bind_thresholds(self.thresholds.start, self.thresholds.stop)
        notebook.add(overview, text="LIVE")
        self.data_sources = BatteryDataSources(notebook, self.storage)
        notebook.add(self.data_sources, text="DATA SOURCES")
        self.history = BatteryHistory(notebook, self.storage)
        notebook.add(self.history, text="HISTORY")
        self.battery_storage = BatteryStorageView(notebook, self.storage)
        notebook.add(self.battery_storage, text="BATTERY STORAGE")
        self.lenovo_snapshots = LenovoSnapshotView(notebook, self.storage)
        notebook.add(self.lenovo_snapshots, text="LENOVO SNAPSHOTS")
        cockpit_controls = tk.Frame(self, bg=DEEP)
        cockpit_controls.pack(side='bottom', fill='x', padx=12)
        tk.Checkbutton(cockpit_controls, text='AUTO POLLING / INHIBIT', variable=self._auto_inhibit,
                       command=self._change_inhibit, bg=DEEP, fg=CREAM, selectcolor=PANEL,
                       activebackground=DEEP, activeforeground=ORANGE).pack(side='left')
        for label, variable in (('PANEL', self._panel_brightness), ('DISPLAY', self._display_brightness)):
            tk.Label(cockpit_controls, text=label, bg=DEEP, fg=ORANGE).pack(side='left', padx=(15, 4))
            tk.Scale(cockpit_controls, from_=35, to=100, orient='horizontal', variable=variable,
                     command=lambda _value: self._apply_cockpit_brightness(), bg=DEEP, fg=CREAM,
                     troughcolor=PANEL, highlightthickness=0, length=110).pack(side='left')
        self.status = tk.StringVar(value="Ready")
        ttk.Label(self, textvariable=self.status, anchor="w", padding=(12, 6)).pack(fill="x", side="bottom")
        mode_bar = tk.Frame(self, bg=DEEP, highlightbackground=ORANGE,
                            highlightcolor=ORANGE, highlightthickness=1)
        mode_bar.pack(side="bottom", fill="x", padx=12, pady=(0, 5))
        self._key_strip = tk.Label(
            self,
            text="F1 INST  |  F2 STORAGE  |  F3 HMM  |  F4 THRESH  |  F5 READ  |  "
                 "F6 HISTORY  |  F7 ALERTS  |  F8 SOURCE  |  F9 COMPACT  |  "
                 "F10 CHECK  |  F11 FULL",
            bg=DEEP, fg=ORANGE, anchor="center", font=("Consolas", 8, "bold"),
        )
        self._key_strip.pack(side="bottom", fill="x", padx=12)
        self._mode_buttons: list[tk.Button] = []
        for index, title in enumerate((
            "1  LIVE", "2  DATA SOURCES", "3  HISTORY", "4  BATTERY STORAGE", "5  LENOVO SNAPSHOTS",
        )):
            button = tk.Button(
                mode_bar, text=title, command=lambda i=index: notebook.select(i),
                bg=DEEP, fg=CREAM, activebackground=ORANGE, activeforeground=DEEP,
                relief="flat", bd=0, highlightthickness=0, cursor="hand2",
                font=("Consolas", 10, "bold"), pady=7,
            )
            button.pack(side="left", fill="x", expand=True)
            self._mode_buttons.append(button)
        notebook.pack(fill="both", expand=True, padx=12, pady=(0, 5))
        notebook.bind("<<NotebookTabChanged>>", self._mode_changed)
        for index in range(5):
            key = str(index + 1)
            self.bind(f"<KeyPress-{key}>",
                      lambda event, i=index: self._select_mode_key(event, i), add="+")
            self.bind(f"<Alt-KeyPress-{key}>",
                      lambda event, i=index: self._select_mode_key(event, i, alt=True), add="+")
        cockpit_keys = {
            "F1": self._show_instruments,
            "F2": lambda: self._notebook.select(3),
            "F3": lambda: open_schematic_reference(self),
            "F4": self._show_thresholds,
            "F5": self.refresh,
            "F6": lambda: self._notebook.select(2),
            "F7": self._show_alerts,
            "F8": lambda: self._notebook.select(1),
            "F9": self._toggle_compact,
            "F10": self.open_checkin,
            "F11": self._toggle_fullscreen,
        }
        for key, action in cockpit_keys.items():
            self.bind(f"<{key}>", lambda _event, command=action: self._invoke_key(command), add="+")
        self.bind("<Control-r>", lambda _event: self._invoke_key(self.refresh), add="+")
        self.bind("<Control-h>", lambda _event: self._invoke_key(lambda: self._notebook.select(2)), add="+")
        self.bind("<Control-Shift-C>", lambda _event: self._invoke_key(self._mark_checked), add="+")
        self.bind("<Escape>", self._escape_cockpit, add="+")
        self._mode_changed()
        self.battery_storage.bind("<<StoredBatteryChecked>>", self._stored_battery_checked)
        self.battery_storage.bind("<<BatteryProfileSelected>>", self._battery_profile_selected)

    def _scroll_overview(self, event: tk.Event) -> None:
        if self._notebook.select() != str(self._overview_tab):
            return
        pointer_x, pointer_y = self.winfo_pointerxy()
        canvas = self._overview_canvas
        if not (canvas.winfo_rootx() <= pointer_x < canvas.winfo_rootx() + canvas.winfo_width()
                and canvas.winfo_rooty() <= pointer_y < canvas.winfo_rooty() + canvas.winfo_height()):
            return
        canvas.yview_scroll(scroll_units(event), "units")

    def _mode_changed(self, *_: object) -> None:
        current = self._notebook.index("current")
        if current == 4:
            self.lenovo_snapshots.refresh_policy()
        for index, button in enumerate(self._mode_buttons):
            selected = index == current
            button.configure(bg=ORANGE if selected else DEEP,
                             fg=DEEP if selected else CREAM)
        self._apply_cockpit_brightness()

    def _select_mode_key(self, event: tk.Event, index: int, *, alt: bool = False) -> str | None:
        if not alt and event.widget.winfo_class() in {
            "Entry", "TEntry", "Spinbox", "TSpinbox", "Text", "TCombobox"
        }:
            return None
        self._notebook.select(index)
        return "break"

    def _invoke_key(self, command: Callable[[], object]) -> str:
        command()
        return "break"

    def _show_instruments(self) -> None:
        self._notebook.select(0)
        self._overview_canvas.yview_moveto(0)

    def _show_thresholds(self) -> None:
        if self._compact:
            self._toggle_compact()
        self._notebook.select(0)
        self.update_idletasks()
        self._overview_canvas.yview_moveto(1)
        self.thresholds.start_input.focus_set()

    def _toggle_compact(self) -> None:
        self._compact = not self._compact
        self.dashboard.set_compact(self._compact)
        if self._compact:
            self.tips.pack_forget()
            self.thresholds.pack_forget()
            self._notebook.select(0)
            self._overview_canvas.yview_moveto(0)
        else:
            self.tips.pack(fill="x", padx=16, pady=(6, 0))
            self.thresholds.pack(fill="x", padx=16, pady=8)
        self.status.set("Instrument-only mode" if self._compact else "Full instrument panel")

    def _toggle_fullscreen(self) -> None:
        self.attributes("-fullscreen", not bool(self.attributes("-fullscreen")))

    def _show_alerts(self) -> None:
        window = tk.Toplevel(self)
        window.title("PSUM / Alerts")
        window.configure(bg=BACKGROUND)
        window.transient(self)
        window.geometry("680x340")
        tk.Label(window, text="ALERTS / ACTIVE", bg=BACKGROUND, fg=ORANGE,
                 font=("Consolas", 14, "bold"), anchor="w").pack(fill="x", padx=16, pady=(16, 10))
        messages = list(self.dashboard.alert_messages())
        reminders = self.battery_storage.reminders()
        if reminders:
            messages.append("STORED BATTERY CHECKS")
            messages.extend(
                f"{item.status.upper()}  {item.profile_id}  "
                + (item.due.astimezone().strftime("%Y-%m-%d") if item.due else "now")
                for item in reminders
            )
        snapshots = self.storage.recent_lenovo_snapshots(limit=1000)
        snapshot_changes = significant_snapshot_changes(snapshots)
        for snapshot in snapshots:
            if snapshot.id in snapshot_changes:
                identity = snapshot.data.get("BarCode") or snapshot.data.get("BatteryID") or "Unknown"
                messages.append(
                    f"SAVED LENOVO CACHE / {identity}: "
                    + "; ".join(snapshot_changes[snapshot.id])
                    + " (Vantage update time unknown)"
                )
        list_frame = tk.Frame(window, bg=BACKGROUND)
        list_frame.pack(fill="both", expand=True, padx=16)
        alert_text = tk.Text(
            list_frame, bg=BACKGROUND, fg=CREAM, font=("Consolas", 10),
            wrap="word", borderwidth=0, highlightthickness=0,
            padx=0, pady=0, takefocus=False,
        )
        alert_scroll = ttk.Scrollbar(list_frame, orient="vertical", command=alert_text.yview)
        alert_text.configure(yscrollcommand=alert_scroll.set)
        alert_text.pack(side="left", fill="both", expand=True)
        alert_scroll.pack(side="right", fill="y")
        alert_text.insert("1.0", "\n\n".join(messages) if messages else "NO ACTIVE ALERTS")
        alert_text.configure(state="disabled")
        ttk.Button(window, text="CLOSE / ESC", command=window.destroy).pack(anchor="e", padx=16, pady=12)
        window.bind("<Escape>", lambda _event: window.destroy())
        window.focus_set()

    def _apply_theme(self, name: str) -> None:
        style = ttk.Style(self)
        if name not in ("PSUM cockpit", *self._builtin_themes):
            name = "PSUM cockpit"
        self._theme = name
        style.theme_use("psum_cockpit" if name == "PSUM cockpit" else name)
        # The instrument graphics have their own diagnostic colors. Theme the
        # surrounding controls without overriding the built-in ttk palettes.
        background = BACKGROUND if name == "PSUM cockpit" else (style.lookup("TFrame", "background") or "#f0f0f0")
        self.configure(bg=background)
        self._overview_canvas.configure(bg=background)
        if name != "PSUM cockpit":
            style.configure("Heading.TLabel", font=("Consolas", 11, "bold"))
            style.configure("Treeview", rowheight=25)
            style.layout("W8.TNotebook.Tab", [])
        def update_widgets(parent: tk.Misc) -> None:
            for child in parent.winfo_children():
                if isinstance(child, ttk.Label):
                    original = getattr(child, "_cockpit_foreground", None)
                    if original is None:
                        original = child.cget("foreground")
                        child._cockpit_foreground = original
                    child.configure(foreground=original if name == "PSUM cockpit" else "")
                if isinstance(child, tk.Toplevel):
                    child.configure(bg=background)
                update_widgets(child)
        update_widgets(self)

    def open_settings(self) -> None:
        existing = getattr(self, "_settings_dialog", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_set()
            return
        thresholds = _saved_thresholds(
            self.storage.get_setting("threshold_start"),
            self.storage.get_setting("threshold_stop"),
        )
        self._settings_dialog = SettingsDialog(
            self, REFRESH_INTERVALS_MS, self._refresh_interval.get(),
            self._launch_reminders.get(), thresholds, self.storage.database,
            self._apply_settings, self._backup_database, self._restore_database,
            themes=("PSUM cockpit", *self._builtin_themes), theme=self._theme,
        )

    def _apply_settings(self, interval: str, reminders: bool, thresholds: ChargeThresholds, theme: str = "PSUM cockpit") -> None:
        self.storage.set_settings({
            "refresh_interval_seconds": str(REFRESH_INTERVALS_MS[interval] // 1000),
            "launch_reminders": "1" if reminders else "0",
            "threshold_start": str(thresholds.start_percent),
            "threshold_stop": str(thresholds.stop_percent),
            "theme": theme,
        })
        self._apply_theme(theme)
        self._refresh_interval.set(interval)
        self._launch_reminders.set(reminders)
        self.thresholds.start.set(thresholds.start_percent)
        self.thresholds.stop.set(thresholds.stop_percent)
        self.threshold_save_status.configure(text="Comparison values saved for both editions.")
        if not self._reading:
            self._schedule_refresh()
        self.status.set("Settings saved")

    def _save_reminder_preference(self) -> None:
        self.storage.set_setting("launch_reminders", "1" if self._launch_reminders.get() else "0")

    def _backup_database(self) -> None:
        filename = filedialog.asksaveasfilename(
            parent=self, title="Back up PSUM database", defaultextension=".sqlite3",
            filetypes=[("SQLite database", "*.sqlite3")],
            initialfile=f"psum-backup-{datetime.now():%Y%m%d-%H%M%S}.sqlite3",
        )
        if not filename:
            return
        try:
            backup_database(self.storage.database, Path(filename))
        except Exception as error:
            messagebox.showerror("Backup failed", str(error), parent=self)
        else:
            messagebox.showinfo("Backup complete", f"Saved to {filename}", parent=self)

    def _restore_database(self) -> None:
        filename = filedialog.askopenfilename(
            parent=self, title="Select PSUM database backup",
            filetypes=[("SQLite database", "*.sqlite3"), ("All files", "*.*")],
        )
        if not filename:
            return
        if not messagebox.askyesno(
            "Restore database?",
            "This replaces the current PSUM records. A safety copy will be saved next to "
            "the active database. PSUM will close after restoring; reopen it to load the records.",
            parent=self,
        ):
            return
        try:
            safety = restore_database(self.storage.database, Path(filename))
        except Exception as error:
            messagebox.showerror("Restore failed", str(error), parent=self)
            return
        messagebox.showinfo("Restore complete", f"Previous database saved to {safety}\nReopen PSUM now.", parent=self)
        self._close()

    def _mark_checked(self) -> None:
        self._notebook.select(3)
        if str(self.battery_storage.check_button.cget("state")) == "disabled":
            self.status.set("Select an eligible stored battery before marking it checked")
            return
        self.battery_storage._mark_checked()

    def _escape_cockpit(self, event: tk.Event) -> str | None:
        if bool(self.attributes("-fullscreen")):
            self.attributes("-fullscreen", False)
        elif self._compact:
            self._toggle_compact()
        elif self._notebook.index("current") != 0:
            self._show_instruments()
        else:
            return None
        return "break"

    def refresh(self) -> None:
        if self._reading:
            self._refresh_pending = True
            return
        if self._refresh_job is not None:
            self.after_cancel(self._refresh_job)
            self._refresh_job = None
        self._reading = True
        self._update_teletext("UPDATING")
        self.status.set(
            f"Updating telemetry · showing reading from {self._last_updated}"
            if self._last_updated else "Reading battery telemetry…"
        )
        if self._last_updated:
            self.dashboard.freshness.configure(
                text=f"UPDATING · LAST SUCCESSFUL READING {self._last_updated}", fg=MUTED
            )
        threading.Thread(target=self._read_in_background, daemon=True).start()
        self.after(100, self._collect_result)

    def _schedule_refresh(self) -> None:
        if self._refresh_job is not None:
            self.after_cancel(self._refresh_job)
            self._refresh_job = None
        if self._auto_inhibit.get():
            return
        delay = polling_delay_ms(REFRESH_INTERVALS_MS[self._refresh_interval.get()],
                                 self.state() == "iconic", self._poll_failures)
        self._refresh_job = self.after(delay, self._automatic_refresh)

    def _automatic_refresh(self) -> None:
        self._refresh_job = None
        self.refresh()

    def _change_refresh_interval(self, _event: tk.Event) -> None:
        self.storage.set_setting(
            "refresh_interval_seconds",
            str(REFRESH_INTERVALS_MS[self._refresh_interval.get()] // 1000),
        )
        if not self._reading:
            self._schedule_refresh()
        self.status.set(f"Automatic refresh interval: {self._refresh_interval.get()}")

    def _save_thresholds(self) -> None:
        try:
            values = ChargeThresholds(self.thresholds.start.get(), self.thresholds.stop.get())
        except (ValueError, tk.TclError):
            self.threshold_save_status.configure(text="Enter whole percentages with 0 ≤ start < stop ≤ 100.")
            return
        self.storage.set_setting("threshold_start", str(values.start_percent))
        self.storage.set_setting("threshold_stop", str(values.stop_percent))
        self.threshold_save_status.configure(text="Comparison values saved for both editions.")

    def _read_in_background(self) -> None:
        try:
            telemetry = self.provider.read()
        except Exception as error:
            self._results.put((None, str(error)))
            return
        self._results.put((telemetry, None))

    def _collect_result(self) -> None:
        if self._closing:
            return
        try:
            telemetry, error = self._results.get_nowait()
        except Empty:
            self.after(100, self._collect_result)
            return
        if error is not None:
            self._poll_failures += 1
            self._show_error(error)
        elif telemetry is not None:
            self._poll_failures = 0 if has_live_reading(telemetry) else self._poll_failures + 1
            self._apply_telemetry(telemetry)
        if self._refresh_pending:
            self._refresh_pending = False
            self.refresh()

    def _read_lenovo_snapshot_in_background(self) -> None:
        try:
            rows = self.lenovo_provider.read()
            self._snapshot_results.put((rows, datetime.now().astimezone(), None))
        except Exception as error:
            self._snapshot_results.put((None, None, str(error)))

    def _collect_lenovo_snapshot(self) -> None:
        if self._closing:
            return
        try:
            rows, captured_at, error = self._snapshot_results.get_nowait()
        except Empty:
            self.after(100, self._collect_lenovo_snapshot)
            return
        if error is not None:
            self.lenovo_snapshots.status.set(f"Launch query unavailable: {error}")
        elif rows and captured_at is not None:
            self._lenovo_reference_rows = rows
            self._lenovo_reference_time = captured_at.isoformat(timespec="seconds")
            if self.telemetry is not None:
                self.telemetry = with_lenovo_design_reference(
                    self.telemetry, rows, self._lenovo_reference_time)
                self.dashboard.update_telemetry(self.telemetry)
                self._apply_cockpit_brightness()
                self.data_sources.update_telemetry(self.telemetry)
                self._update_teletext(self._telemetry_state)
            try:
                count = self.storage.add_lenovo_snapshot_batch(rows, captured_at)
            except Exception as storage_error:
                self.lenovo_snapshots.status.set(f"Could not save Lenovo snapshot: {storage_error}")
            else:
                self.lenovo_snapshots.refresh()
                self.lenovo_snapshots.status.set(
                    f"Updated {count} daily Lenovo battery record(s) at launch."
                )
        else:
            self.lenovo_snapshots.status.set("No Lenovo_Battery records returned at launch.")

    def _close(self) -> None:
        self._closing = True
        if self._refresh_job is not None:
            self.after_cancel(self._refresh_job)
        self.destroy()


    def _apply_telemetry(self, telemetry: BatteryTelemetry) -> None:
        self._reading = False
        telemetry = with_lenovo_design_reference(
            telemetry, self._lenovo_reference_rows, self._lenovo_reference_time)
        self.telemetry = telemetry
        self.dashboard.update_telemetry(telemetry)
        self._apply_cockpit_brightness()
        self.thresholds.update_telemetry(telemetry)
        self.data_sources.update_telemetry(telemetry)
        self.battery_storage.update_profiles(telemetry.registry_profiles)
        self._update_service_alert()
        if not self._launch_reminder_shown:
            self._launch_reminder_shown = True
            if self._launch_reminders.get() and self.battery_storage.reminders():
                self.after(200, self._show_alerts)
        self.check_button.configure(state="disabled" if not _can_record_checkin(telemetry) else "normal")
        updated = datetime.now().astimezone().strftime("%H:%M:%S")
        live_available = has_live_reading(telemetry)
        if live_available:
            self._last_updated = updated
        self.dashboard.freshness.configure(
            text=(f"READ {updated} · {telemetry.source.upper()}"
                  if live_available else "NO LIVE READING · AUTOMATIC RETRY BACKOFF ACTIVE"),
            fg=CREAM,
        )
        self.status.set(("Live telemetry unavailable; retry backoff active" if not live_available else None) or telemetry.per_battery_issue or
                        f"Updated {updated} · automatic refresh every {self._refresh_interval.get()}")
        self._update_teletext("CURRENT READING" if live_available else "NO LIVE READING")
        self._schedule_refresh()

    def _battery_profile_selected(self, *_: object) -> None:
        self._update_service_alert()
        profile = self.battery_storage.selected_profile
        if profile is not None and not profile.is_current:
            self.status.set("Cached Lenovo record loaded; freshness unknown")
        elif profile is not None:
            self.status.set("Cached Lenovo slot record loaded; installed identity unverified")

    def _stored_battery_checked(self, *_: object) -> None:
        self.battery_storage.refresh_inspection()
        self._update_service_alert()

    def _update_service_alert(self) -> None:
        self.dashboard.update_service_alert(self.battery_storage.service_attention_profiles())

    def _show_error(self, message: str) -> None:
        self._reading = False
        self._update_teletext("READ FAILED / PREVIOUS DATA")
        self.status.set(f"Unable to read battery telemetry: {message}")
        self.dashboard.freshness.configure(
            text=(f"READ FAILED · LAST SUCCESSFUL READING {self._last_updated}"
                  if self._last_updated else "READ FAILED · NO CURRENT READING"),
            fg=ORANGE,
        )
        if not self._error_shown:
            messagebox.showerror("Telemetry error", message, parent=self)
            self._error_shown = True
        self._schedule_refresh()

    def open_checkin(self) -> None:
        if self.telemetry is not None and _can_record_checkin(self.telemetry):
            BatteryCheckDialog(self, self.telemetry, self.storage)
        else:
            self.status.set("Check interrogation unavailable until a valid battery reading is ready")

    def _change_inhibit(self) -> None:
        self._schedule_refresh()
        self.status.set('Automatic polling INHIBITED; manual Refresh available' if self._auto_inhibit.get()
                        else 'Automatic polling enabled')

    def _apply_cockpit_brightness(self) -> None:
        if not hasattr(self, '_mode_buttons'):
            return
        def dim(color, percent):
            return '#' + ''.join(f'{round(int(color[n:n+2], 16)*percent/100):02x}' for n in (1, 3, 5))
        colors = (ORANGE, CREAM, MUTED, '#443724', '#ff655a')
        active_items = {}
        for canvas in self.dashboard.instrument_gauges:
            for item in canvas.find_all():
                for option in ('fill', 'outline'):
                    try:
                        current = canvas.itemcget(item, option)
                    except tk.TclError:
                        continue
                    key = (str(canvas), item, option)
                    base = current if current in colors else self._dim_items.get(key)
                    if base and current:
                        active_items[key] = base
                        canvas.itemconfigure(item, **{option: dim(base, self._display_brightness.get())})
        self._dim_items = active_items
        for index, button in enumerate(self._mode_buttons):
            selected = self._notebook.index('current') == index
            button.configure(bg=dim(ORANGE, self._panel_brightness.get()) if selected else DEEP,
                             fg=DEEP if selected else dim(CREAM, self._panel_brightness.get()))
        self._key_strip.configure(fg=dim(ORANGE, self._panel_brightness.get()))

    def open_battery_info(self) -> None:
        if self.telemetry is None:
            self.status.set("Battery Info is available after the first telemetry reading")
            return
        BatteryInfo(self, self.telemetry, self._last_updated)

    def open_teletext(self) -> None:
        if self._teletext is not None and self._teletext.winfo_exists():
            self._teletext.lift()
            self._teletext.focus_set()
            return
        self._teletext = TeletextWindow(self, self.telemetry, self._last_updated, self.refresh)
        self._update_teletext(self._telemetry_state)

    def _update_teletext(self, state: str) -> None:
        self._telemetry_state = state
        if self._teletext is not None and self._teletext.winfo_exists():
            self._teletext.update_reading(self.telemetry, self._last_updated, state)

    def open_lenovo_battery_qa(self) -> None:
        if webbrowser.open_new_tab(LENOVO_BATTERY_QA_URL):
            self.status.set("Opened Lenovo Battery Q&A")
        else:
            messagebox.showerror(
                "Unable to open Lenovo support",
                f"Open this address in your browser:\n\n{LENOVO_BATTERY_QA_URL}",
                parent=self,
            )


def run() -> None:
    MainWindow().mainloop()
