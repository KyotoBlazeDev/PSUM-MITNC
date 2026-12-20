# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Native GTK 3 frontends for Linux."""

from datetime import datetime
from math import isfinite
from pathlib import Path
import sqlite3
from threading import Thread
from time import monotonic

from gi.repository import Gdk, GdkPixbuf, GLib, Gtk

from psum import pmi
from psum.battery.charging_state import ChargingState, charging_state
from psum.battery.details import detail_rows
from psum.battery.health import calculate_health
from psum.battery.identity import battery_identity
from psum.battery.linux import LinuxBatteryProvider
from psum.battery.polling import has_live_reading, polling_delay_ms
from psum.battery.lenovo_snapshot import FIELDS
from psum.battery.snapshot_metrics import battery_key, gauge_values, significant_snapshot_changes, trend_points
from psum.battery.thresholds import ChargeThresholds, diagnose_thresholds
from psum.checkin.csv_export import (
    CHECKIN_COLUMNS, SNAPSHOT_COLUMNS, checkin_rows, render_csv, snapshot_rows,
)
from psum.checkin.database_backup import backup_database, restore_database
from psum.checkin.history_filter import in_date_range, parse_date_range
from psum.checkin.model import BatteryCheckIn
from psum.checkin.storage import CheckInStorage
from psum.checkin.text_export import render_checkin_text
from psum.gui.assets import APP_ICON, CHASSIS_IMAGE, SCHEMATIC
from psum.gui.gtk_cockpit import Cockpit, TipCards
from psum.gui.gtk_storage import StoragePage
from psum.gui.gtk_teletext import TeletextDialog
from psum.gui.hardware_parts import PARTS
from psum.utils.datetime_utils import local_now
from psum.utils.paths import database_path

TIMELINE_COLUMNS = ("time", "source", "state", "percent", "seconds", "saver", "present")
THEMES = ("System", "Light", "Dark")


def _display(value):
    return "—" if value is None else str(value)


def _apply_theme(theme):
    settings = Gtk.Settings.get_default()
    if theme in ("Dark", "Light"):
        settings.set_property("gtk-application-prefer-dark-theme", theme == "Dark")
    else:
        settings.reset_property("gtk-application-prefer-dark-theme")


class PowerWindow(Gtk.ApplicationWindow):
    def __init__(self, app, title):
        super().__init__(application=app, title=title)
        self.set_default_size(900, 630)
        self.set_icon_from_file(str(APP_ICON))
        self.provider = LinuxBatteryProvider()
        self.reading = None
        self.timer = None
        self.poll_interval = None
        self.poll_failures = 0
        self.worker_busy = False
        self.closed = False
        self.read_state = "WAITING FOR READING"
        self.read_time = None
        self.views = {}

        layout = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=18)
        self.add(layout)
        toolbar = self.toolbar = Gtk.Box(spacing=8)
        layout.pack_start(toolbar, False, False, 0)
        icon = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(APP_ICON), 32, 32, True)
        toolbar.pack_start(Gtk.Image.new_from_pixbuf(icon), False, False, 0)
        self.button(toolbar, "Refresh", self.refresh)

        self.charge = Gtk.ProgressBar(show_text=True)
        layout.pack_start(self.charge, False, False, 0)
        self.notebook = Gtk.Notebook()
        layout.pack_start(self.notebook, True, True, 0)
        self.live = self.table("Battery", ("Field", "Value", "Source"))
        self.status = Gtk.Label(xalign=0, wrap=True, selectable=True)
        layout.pack_start(self.status, False, False, 0)
        self.connect("destroy", self.close_polling)
        self.connect("key-press-event", self.window_key)

    def window_key(self, _window, event):
        if event.keyval == Gdk.KEY_F5:
            self.refresh()
            return True
        if event.keyval == Gdk.KEY_F11:
            if self.get_window().get_state() & Gdk.WindowState.FULLSCREEN:
                self.unfullscreen()
            else:
                self.fullscreen()
            return True
        return False

    @staticmethod
    def button(box, label, callback):
        button = Gtk.Button(label=label)
        button.connect("clicked", callback)
        box.pack_start(button, False, False, 0)
        return button

    def table(self, title, columns, action=None):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=8)
        self.notebook.append_page(page, Gtk.Label(label=title))
        if action:
            self.button(page, *action)
        model = Gtk.ListStore(*([str] * len(columns)))
        view = Gtk.TreeView(model=model)
        self.views[title] = view
        for index, title in enumerate(columns):
            column = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=index)
            column.set_resizable(True)
            view.append_column(column)
        scroll = Gtk.ScrolledWindow()
        scroll.add(view)
        page.pack_start(scroll, True, True, 0)
        return model

    def selected_index(self, title):
        model, row = self.views[title].get_selection().get_selected()
        return model.get_path(row).get_indices()[0] if row is not None else None

    @staticmethod
    def fill(model, rows):
        model.clear()
        for row in rows:
            model.append(tuple(_display(value) for value in row))

    def start_timer(self, seconds):
        self.schedule_timer(seconds)
        self.refresh()

    def schedule_timer(self, seconds):
        self.poll_interval = seconds
        self.arm_timer()

    def arm_timer(self):
        self.stop_timer()
        if not self.poll_interval or self.closed or self.worker_busy:
            return
        window = self.get_window()
        minimized = window is not None and bool(window.get_state() & Gdk.WindowState.ICONIFIED)
        interval = self.poll_interval * 1000
        delay = polling_delay_ms(interval, minimized, self.poll_failures) if minimized or self.poll_failures else interval
        self.timer = GLib.timeout_add(delay, self.auto_refresh)

    def stop_timer(self):
        if self.timer is not None:
            GLib.source_remove(self.timer)
            self.timer = None

    def close_polling(self, _window):
        self.closed = True
        self.stop_timer()

    def auto_refresh(self):
        self.timer = None
        self.refresh()
        return GLib.SOURCE_REMOVE

    def read_hardware(self):
        return self.provider.read(), None

    def read_in_background(self):
        try:
            reading, extra = self.read_hardware()
        except Exception as error:
            GLib.idle_add(self.complete_read, None, None, str(error))
        else:
            GLib.idle_add(self.complete_read, reading, extra, None)

    def refresh(self, *_args):
        if self.closed or self.worker_busy:
            return
        self.stop_timer()
        self.worker_busy = True
        self.read_state = "UPDATING"
        self.status.set_text("Reading battery telemetry…")
        Thread(target=self.read_in_background, daemon=True).start()

    def complete_read(self, reading, extra, error):
        self.worker_busy = False
        if self.closed:
            return GLib.SOURCE_REMOVE
        available = reading is not None and has_live_reading(reading)
        self.poll_failures = 0 if available else self.poll_failures + 1
        if reading is None:
            self.read_state = "READ FAILED"
            self.charge.set_fraction(0)
            self.charge.set_text("Charge unavailable")
            self.status.set_text(f"Reading failed · {error}")
            self.arm_timer()
            return GLib.SOURCE_REMOVE
        try:
            self.reading = reading
            self.read_state = "CURRENT READING" if available else "NO LIVE READING"
            self.read_time = datetime.now().strftime("%H:%M:%S")
            charge = reading.charge_percent
            self.charge.set_fraction((charge or 0) / 100)
            self.charge.set_text(f"{charge}%" if charge is not None else "Charge unavailable")
            adapter = {True: "External power connected", False: "External power offline"}.get(
                reading.ac_connected, "External power unknown"
            )
            runtime = reading.estimated_runtime_min
            remaining = f" · {runtime} min remaining" if runtime is not None else ""
            self.fill(self.live, [
                *detail_rows(reading),
                ("Power adapter", adapter, reading.source),
                ("Estimated runtime", f"{runtime} min" if runtime is not None else None, reading.source),
                ("Battery saver", {True: "On", False: "Off"}.get(reading.battery_saver), "System power settings"),
                ("Driver charge start (%)", reading.charge_control_start_percent,
                 "Linux power_supply charge_control_start_threshold"),
                ("Driver charge stop (%)", reading.charge_control_end_percent,
                 "Linux power_supply charge_control_end_threshold"),
            ])
            self.status.set_text(f"{charging_state(reading).value} · {adapter}{remaining}")
            self.update_reading(reading)
            self.update_extra(extra)
            if not available:
                self.status.set_text("Live telemetry unavailable. Automatic retry is active.")
        except (OSError, sqlite3.Error) as error:
            self.status.set_text(str(error))
        self.arm_timer()
        return GLib.SOURCE_REMOVE

    def update_extra(self, extra):
        pass

    def export(self, name, columns, rows):
        self.save_file(name, render_csv(columns, rows).encode("utf-8-sig"))

    def save_file(self, name, data):
        path = self.choose_file("Export", Gtk.FileChooserAction.SAVE, name, overwrite=True)
        if path is None:
            return
        try:
            path.write_bytes(data)
            self.status.set_text(f"Exported to {path}")
        except OSError as error:
            self.status.set_text(str(error))

    def choose_file(self, title, action, name=None, *, overwrite=False):
        dialog = Gtk.FileChooserDialog(
            title=title, transient_for=self, action=action
        )
        is_save = action == Gtk.FileChooserAction.SAVE
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL,
                           "Save" if is_save else "Open", Gtk.ResponseType.ACCEPT)
        if is_save:
            dialog.set_current_name(name)
            dialog.set_do_overwrite_confirmation(overwrite)
        try:
            if dialog.run() == Gtk.ResponseType.ACCEPT:
                return Path(dialog.get_filename())
        finally:
            dialog.destroy()

    def confirm(self, prompt, action):
        dialog = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.WARNING,
                                   buttons=Gtk.ButtonsType.NONE, text=prompt)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, action, Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        try:
            return dialog.run() == Gtk.ResponseType.ACCEPT
        finally:
            dialog.destroy()

    def show_rows(self, title, rows, columns=None):
        dialog = Gtk.Dialog(title=title, transient_for=self, modal=True)
        dialog.set_default_size(650, 420)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        copy = Gtk.Button(label="Copy")
        dialog.get_action_area().pack_start(copy, False, False, 0)
        rows = list(rows)
        text = "\n".join("  |  ".join(map(_display, row)) for row in rows)
        if columns is not None:
            model = Gtk.ListStore(*([str] * len(columns)))
            content = Gtk.TreeView(model=model)
            for index, name in enumerate(columns):
                column = Gtk.TreeViewColumn(name, Gtk.CellRendererText(), text=index)
                column.set_resizable(True)
                content.append_column(column)
            self.fill(model, rows)
            text = "  |  ".join(columns) + "\n" + text
        else:
            content = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                   left_margin=12, right_margin=12, top_margin=12)
            content.get_buffer().set_text(text)
        copy.connect("clicked", lambda *_: Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1))
        scroll = Gtk.ScrolledWindow()
        scroll.add(content)
        dialog.get_content_area().pack_start(scroll, True, True, 0)
        dialog.show_all()
        try:
            dialog.run()
        finally:
            dialog.destroy()


class CheckInWindow(PowerWindow):
    def __init__(self, app):
        super().__init__(app, "PSUM Check Interrogation")
        self.storage = CheckInStorage(database_path())
        self.button(self.toolbar, "Settings…", self.open_settings)
        self.button(self.toolbar, "Back up…", self.backup)
        self.button(self.toolbar, "Restore…", self.restore)
        live_page = self.notebook.get_nth_page(0)
        source_scroll = self.views["Battery"].get_parent()
        live_page.remove(source_scroll)
        self.notebook.set_tab_label_text(live_page, "Live")
        scroll = Gtk.ScrolledWindow()
        live_page.pack_start(scroll, True, True, 0)
        live_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=6)
        scroll.add(live_content)
        live_actions = Gtk.Box(spacing=8)
        for label, callback in (("Battery Info…", self.battery_info), ("Teletext…", self.teletext),
                                ("Alerts…", self.show_alerts)):
            self.button(live_actions, label, callback)
        self.record = self.button(live_actions, "Record check-in", self.record_checkin)
        live_content.pack_start(live_actions, False, False, 0)
        self.cockpit = Cockpit(self.battery_info)
        live_content.pack_start(self.cockpit, False, False, 0)
        self.diagnostic = Gtk.Label(xalign=0, wrap=True)
        live_content.pack_start(self.diagnostic, False, False, 0)
        self.tip_cards = TipCards()
        live_content.pack_start(self.tip_cards, False, False, 0)
        self.guide = Gtk.LinkButton.new_with_label("https://support.lenovo.com/solutions/ht509084", "Lenovo Battery Q&A")
        self.guide.set_halign(Gtk.Align.START)
        live_content.pack_start(self.guide, False, False, 0)
        self.inhibit = Gtk.CheckButton(label="Pause automatic refresh")
        self.inhibit.connect("toggled", lambda *_: self.schedule_timer(
            None if self.inhibit.get_active() else self.interval
        ))
        self.toolbar.pack_end(self.inhibit, False, False, 0)
        self.compact = Gtk.CheckButton(label="Compact")
        self.compact.connect("toggled", self.toggle_compact)
        self.toolbar.pack_end(self.compact, False, False, 0)
        self.history = self.table(
            "Check-ins", ("Recorded", "Battery ID", "Charge (%)", "State", "Health (%)", "Cycles", "Note"),
            ("Export check-ins…", self.export_checkins),
        )
        history_actions = Gtk.Box(spacing=8)
        for label, handler in (("Export selected text…", self.export_selected),
                               ("Delete selected…", self.delete_selected)):
            self.button(history_actions, label, handler)
        self.notebook.get_nth_page(1).pack_start(history_actions, False, False, 0)
        self.snapshots = self.table(
            "Lenovo snapshots", ("Queried", "Battery", "Charge", "Condition", "Cycles"),
            ("Export snapshots…", self.export_snapshots),
        )
        self.add_reference_page()
        self.storage_page = StoragePage(self)
        self.notebook.append_page(self.storage_page, Gtk.Label(label="Battery storage"))
        self.notebook.append_page(source_scroll, Gtk.Label(label="Data sources"))
        self.modes = (live_page, source_scroll, self.notebook.get_nth_page(1), self.storage_page,
                      self.notebook.get_nth_page(2))
        for index, page in enumerate(self.modes):
            self.notebook.reorder_child(page, index)
        snapshot_actions = Gtk.Box(spacing=8)
        self.button(snapshot_actions, "View saved fields…", self.snapshot_details)
        self.button(snapshot_actions, "Compare two…", self.compare_snapshots)
        self.button(snapshot_actions, "Battery trends…", self.snapshot_trends)
        self.modes[4].pack_start(snapshot_actions, False, False, 0)
        self.views["Lenovo snapshots"].get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)
        self.history_filter, self.history_battery = self.record_filters(
            self.modes[2], self.refresh_history
        )
        self.history_state = Gtk.ComboBoxText()
        self.history_state.append_text("All states")
        for state in ChargingState:
            self.history_state.append_text(state.value)
        self.history_state.set_active(0)
        history_filters = self.history_battery.get_parent()
        history_filters.pack_start(self.history_state, False, False, 0)
        history_filters.reorder_child(self.history_state, 1)
        self.snapshot_filter, self.snapshot_battery = self.record_filters(
            self.modes[4], self.refresh_snapshots
        )
        self.load_settings()
        self.refresh_history()
        self.refresh_snapshots()
        self.start_timer(self.interval)
        if self.remind and self.storage_page.reminder_lines():
            GLib.idle_add(self.show_reminders)

    def select_page(self, page):
        self.notebook.set_current_page(self.notebook.page_num(page))

    def toggle_compact(self, control):
        compact = control.get_active()
        self.tip_cards.set_visible(not compact)
        self.guide.set_visible(not compact)
        self.notebook.set_show_tabs(not compact)
        if compact:
            self.select_page(self.modes[0])

    def window_key(self, window, event):
        key = event.keyval
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        alt = bool(event.state & Gdk.ModifierType.MOD1_MASK)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        if Gdk.KEY_1 <= key <= Gdk.KEY_5 and not ctrl and (alt or not isinstance(self.get_focus(), Gtk.Editable)):
            self.compact.set_active(False)
            self.select_page(self.modes[key - Gdk.KEY_1])
            return True
        page = {
            Gdk.KEY_F1: self.modes[0], Gdk.KEY_F2: self.modes[3], Gdk.KEY_F3: self.reference_page,
            Gdk.KEY_F6: self.modes[2], Gdk.KEY_F8: self.modes[1],
        }.get(key)
        if ctrl and key == Gdk.KEY_h:
            page = self.modes[2]
        if page is not None:
            self.compact.set_active(False)
            self.select_page(page)
            return True
        action = {
            Gdk.KEY_F4: self.open_settings, Gdk.KEY_F7: self.show_alerts,
            Gdk.KEY_F9: lambda *_: self.compact.set_active(not self.compact.get_active()),
            Gdk.KEY_F10: self.record_checkin,
        }.get(key)
        if ctrl:
            action = {
                Gdk.KEY_r: self.refresh, Gdk.KEY_comma: self.open_settings,
            }.get(key, action)
            if shift and key in (Gdk.KEY_c, Gdk.KEY_C):
                action = lambda *_: self.storage_page.inspect_selected()
        if key == Gdk.KEY_Escape:
            self.compact.set_active(False)
            self.select_page(self.modes[0])
            return True
        if action is not None:
            action(None)
            return True
        return super().window_key(window, event)

    def show_reminders(self):
        self.show_rows("Stored battery reminders", [(line,) for line in self.storage_page.reminder_lines()])
        return GLib.SOURCE_REMOVE

    def load_settings(self):
        interval = self.storage.get_setting("refresh_interval_seconds")
        self.interval = int(interval) if interval in {"10", "30", "60", "120", "300"} else 10
        self.remind = self.storage.get_setting("launch_reminders") == "1"
        self.theme = self.storage.get_setting("gtk_theme") or "System"
        _apply_theme(self.theme)
        try:
            self.thresholds = ChargeThresholds(int(self.storage.get_setting("threshold_start")),
                                               int(self.storage.get_setting("threshold_stop")))
        except (TypeError, ValueError):
            self.thresholds = ChargeThresholds()

    def record_filters(self, page, refresh):
        box = Gtk.Box(spacing=6)
        battery = Gtk.ComboBoxText()
        box.pack_start(battery, False, False, 0)
        dates = [Gtk.Entry(placeholder_text=label) for label in ("From YYYY-MM-DD", "To YYYY-MM-DD")]
        for entry in dates:
            entry.connect("activate", lambda *_: refresh())
            box.pack_start(entry, True, True, 0)
        self.button(box, "Apply filters", lambda *_: refresh())
        page.pack_start(box, False, False, 0)
        page.reorder_child(box, 0)
        return dates, battery

    @staticmethod
    def populate_battery_filter(widget, batteries):
        active = widget.get_active_id()
        widget.remove_all()
        widget.append("", "All batteries")
        for key, name in sorted(batteries.items(), key=lambda item: item[1].casefold()):
            widget.append(key, name)
        if not active or not widget.set_active_id(active):
            widget.set_active(0)
        return widget.get_active_id()

    def filtered_records(self, fields, records, date_field):
        try:
            first, last = parse_date_range(*(entry.get_text() for entry in fields))
        except ValueError as error:
            self.status.set_text(str(error))
            return None
        return [record for record in records if in_date_range(getattr(record, date_field), first, last)]

    def refresh_snapshots(self):
        saved = self.storage.recent_lenovo_snapshots(1_000_000)
        batteries = {}
        for record in saved:
            key = battery_key(record.data)
            if key is not None:
                batteries[key] = str(record.data.get("BarCode") or record.data.get("BatteryID")).strip()
        battery = self.populate_battery_filter(self.snapshot_battery, batteries)
        records = self.filtered_records(self.snapshot_filter, saved, "captured_at")
        if records is None:
            return
        if battery:
            records = [record for record in records if battery_key(record.data) == battery]
        self.saved_snapshots = records
        self.fill(self.snapshots, (
            (item.captured_at.isoformat(sep=" ", timespec="seconds"),
             item.data.get("BarCode") or item.data.get("BatteryID"),
             item.data.get("RemainingPercentage"), item.data.get("Condition"), item.data.get("CycleCount"))
            for item in records
        ))

    def snapshot_selection(self):
        _, paths = self.views["Lenovo snapshots"].get_selection().get_selected_rows()
        return [self.saved_snapshots[path.get_indices()[0]] for path in paths]

    def snapshot_details(self, _button):
        records = self.snapshot_selection()
        if len(records) == 1:
            self.show_snapshot(records[0])
        else:
            self.status.set_text("Select one saved snapshot.")

    def show_snapshot(self, snapshot):
        dialog = Gtk.Dialog(title="Saved Lenovo snapshot", transient_for=self, modal=True)
        dialog.set_default_size(760, 560)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        body = dialog.get_content_area()
        body.pack_start(Gtk.Label(
            label=f"PSUM query time · {snapshot.captured_at.isoformat(sep=' ', timespec='seconds')}",
            xalign=0, margin=8,
        ), False, False, 0)
        book = Gtk.Notebook()
        body.pack_start(book, True, True, 0)
        performance = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
        for label, value, amount, maximum in gauge_values(snapshot.data):
            level = Gtk.ProgressBar(show_text=True, text=f"{label} · {value}")
            if amount is not None:
                level.set_fraction(min(1, max(0, amount / maximum)))
            performance.pack_start(level, False, False, 0)
        book.append_page(performance, Gtk.Label(label="Performance"))
        chassis = Gtk.Box(spacing=12, margin=12)
        image = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(CHASSIS_IMAGE), 300, 250, True)
        chassis.pack_start(Gtk.Image.new_from_pixbuf(image), False, False, 0)
        ratio = gauge_values(snapshot.data)[1][1]
        details = [("Capacity health", ratio), *((field, snapshot.data.get(field))
                   for field in ("Status", "BatteryHealth", "Voltage", "Temperature", "Wattage", "Adapter"))]
        chassis.pack_start(Gtk.Label(label="\n".join(f"{field} · {_display(value)}" for field, value in details),
                                    xalign=0, selectable=True, wrap=True), True, True, 0)
        book.append_page(chassis, Gtk.Label(label="Chassis"))
        scroll = Gtk.ScrolledWindow()
        raw = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                           left_margin=12, top_margin=12)
        raw.get_buffer().set_text("\n".join(f"{field} · {_display(snapshot.data.get(field))}" for field in FIELDS))
        scroll.add(raw)
        book.append_page(scroll, Gtk.Label(label="Raw WMI fields"))
        dialog.show_all()
        try:
            dialog.run()
        finally:
            dialog.destroy()

    def snapshot_trends(self, _button):
        records = self.snapshot_selection()
        if len(records) != 1:
            self.status.set_text("Select one saved snapshot to display its battery trend.")
            return
        points = trend_points(self.saved_snapshots, records[0])
        rows = [(day, f"{health:.1f}%" if health is not None else None, cycles)
                for day, health, cycles in points]
        if not rows:
            self.show_rows("Saved battery trend", [("No matching saved observations.",)])
            return
        import gi
        try:
            gi.require_foreign("cairo")
        except ImportError:
            self.show_rows("Saved battery trend", rows, columns=("Date", "Capacity ratio", "Cycle count"))
            return
        from psum.gui.gtk_chart import SeriesChart

        dialog = Gtk.Dialog(title="Saved battery trend", transient_for=self, modal=True)
        dialog.set_default_size(680, 430)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        body = dialog.get_content_area()
        for index, (label, floor) in enumerate((("Capacity ratio (%)", 100), ("Cycle count", 1)), 1):
            series = [(point[0], point[index]) for point in points]
            maximum = max([floor, *(amount for _, amount in series if amount is not None and isfinite(amount))])
            if not any(amount is not None and isfinite(amount) for _, amount in series):
                label += " · Unavailable"
            body.pack_start(SeriesChart(label, series, maximum), True, True, 0)
        controls = Gtk.Box(margin=8)
        body.pack_start(controls, False, False, 0)
        self.button(controls, "Show values…", lambda *_: self.show_rows(
            "Saved battery trend values", rows, columns=("Date", "Capacity ratio", "Cycle count"),
        ))
        dialog.show_all()
        try:
            dialog.run()
        finally:
            dialog.destroy()

    def compare_snapshots(self, _button):
        records = self.snapshot_selection()
        if len(records) != 2:
            self.status.set_text("Select two saved snapshots using Ctrl or Shift.")
            return
        newer, older = records
        self.show_rows("Compare Lenovo snapshots",
                       [(field, older.data.get(field), newer.data.get(field)) for field in FIELDS],
                       columns=("Field", older.captured_at.isoformat(), newer.captured_at.isoformat()))

    def battery_info(self, _button):
        if self.reading is not None:
            self.show_rows("Battery Info", [
                ("Captured at", self.read_time, self.read_state), *detail_rows(self.reading)
            ], columns=("Field", "Value", "Source"))

    def teletext(self, _button):
        dialog = TeletextDialog(self)
        try:
            dialog.run()
        finally:
            dialog.destroy()

    def show_alerts(self, _button):
        lines = self.storage_page.reminder_lines()
        for item in significant_snapshot_changes(self.saved_snapshots).values():
            lines.extend(item)
        if self.reading is not None:
            health = calculate_health(self.reading)
            live = [self.reading.per_battery_issue, self.reading.voltage_warning, health.uncertainty_reason]
            if self.reading.charge_percent is not None and self.reading.charge_percent <= 10:
                live.append(f"Low charge · {self.reading.charge_percent}%")
            if health.label == "Critical":
                live.append("Battery replacement alert · Capacity health is below 30%.")
            lines.extend(line for line in live if line)
        self.show_rows("Battery alerts", ((line,) for line in dict.fromkeys(lines or ["No battery alerts."])))

    def open_settings(self, _button):
        dialog = Gtk.Dialog(title="PSUM settings", transient_for=self, modal=True)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.ACCEPT)
        grid = Gtk.Grid(row_spacing=8, column_spacing=12, margin=12)
        dialog.get_content_area().add(grid)
        interval = Gtk.ComboBoxText()
        for seconds in (10, 30, 60, 120, 300):
            interval.append(str(seconds), f"{seconds} seconds")
        interval.set_active_id(str(self.interval))
        start = Gtk.SpinButton.new_with_range(0, 99, 1)
        stop = Gtk.SpinButton.new_with_range(1, 100, 1)
        start.set_value(self.thresholds.start_percent)
        stop.set_value(self.thresholds.stop_percent)
        theme = Gtk.ComboBoxText()
        for name in THEMES:
            theme.append(name, name)
        theme.set_active_id(self.theme if self.theme in THEMES else "System")
        reminders = Gtk.CheckButton(label="Show storage reminders at launch", active=self.remind)
        for index, (label, widget) in enumerate((
            ("Refresh interval", interval), ("Compare charge start (%)", start),
            ("Compare charge stop (%)", stop), ("GTK appearance", theme)
        )):
            grid.attach(Gtk.Label(label=label, xalign=0), 0, index, 1, 1)
            grid.attach(widget, 1, index, 1, 1)
        grid.attach(reminders, 0, 4, 2, 1)
        error_label = Gtk.Label(xalign=0, wrap=True)
        grid.attach(error_label, 0, 5, 2, 1)
        dialog.show_all()
        try:
            while dialog.run() == Gtk.ResponseType.ACCEPT:
                try:
                    thresholds = ChargeThresholds(start.get_value_as_int(), stop.get_value_as_int())
                    self.storage.set_settings({
                        "refresh_interval_seconds": interval.get_active_id(),
                        "threshold_start": str(thresholds.start_percent),
                        "threshold_stop": str(thresholds.stop_percent),
                        "gtk_theme": theme.get_active_id(),
                        "launch_reminders": "1" if reminders.get_active() else "0",
                    })
                except (ValueError, sqlite3.Error) as error:
                    error_label.set_text(str(error))
                    continue
                self.load_settings()
                if self.reading is not None:
                    self.update_reading(self.reading)
                self.schedule_timer(None if self.inhibit.get_active() else self.interval)
                self.status.set_text("Settings saved.")
                break
        finally:
            dialog.destroy()

    def backup(self, _button):
        path = self.choose_file("Back up PSUM database", Gtk.FileChooserAction.SAVE, "PSUM-backup.sqlite3")
        if path is not None:
            try:
                backup_database(self.storage.database, path)
                self.status.set_text(f"Database backed up to {path}")
            except (OSError, sqlite3.Error, ValueError) as error:
                self.status.set_text(str(error))

    def restore(self, _button):
        path = self.choose_file("Choose PSUM database backup", Gtk.FileChooserAction.OPEN)
        if path is None or not self.confirm("Replace the active database with this backup?", "Restore"):
            return
        try:
            safety = restore_database(self.storage.database, path)
            CheckInStorage(self.storage.database)
            self.load_settings()
            self.schedule_timer(None if self.inhibit.get_active() else self.interval)
            self.refresh_history()
            self.refresh_snapshots()
            self.storage_page.reload()
            self.status.set_text(f"Database restored. Previous database saved to {safety}")
        except (OSError, sqlite3.Error, ValueError) as error:
            self.status.set_text(str(error))

    def add_reference_page(self):
        scroll = Gtk.ScrolledWindow()
        self.reference_page = scroll
        self.notebook.append_page(scroll, Gtk.Label(label="Hardware reference"))
        artwork = Gtk.Box(spacing=16, margin=12)
        scroll.add(artwork)
        for title, path, width in (
            ("Battery chassis illustration", CHASSIS_IMAGE, 380),
            ("ThinkPad L15 Gen 2 exploded view", SCHEMATIC, 360),
        ):
            frame = Gtk.Frame(label=title, valign=Gtk.Align.START)
            image = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), width, -1, True)
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=8)
            frame.add(content)
            content.pack_start(Gtk.Image.new_from_pixbuf(image), False, False, 0)
            if path == SCHEMATIC:
                for number, name, note in PARTS:
                    content.pack_start(Gtk.Label(label=f"{number} · {name}\n{note}", xalign=0, wrap=True,
                                                 max_width_chars=42), False, False, 0)
                content.pack_start(Gtk.Label(
                    label="Only use a Lenovo-authorized service provider to repair your product.",
                    xalign=0, wrap=True, max_width_chars=42,
                ), False, False, 0)
            artwork.pack_start(frame, True, True, 0)

    def refresh_history(self):
        saved = self.storage.recent(1_000_000)
        battery = self.populate_battery_filter(self.history_battery,
                                               {record.battery_id: record.battery_id for record in saved})
        records = self.filtered_records(self.history_filter, saved, "recorded_at")
        if records is not None:
            if battery:
                records = [record for record in records if record.battery_id == battery]
            if self.history_state.get_active() > 0:
                state = self.history_state.get_active_text()
                records = [record for record in records if record.state == state]
            self.saved_checkins = records
            self.fill(self.history, (row[1:] for row in checkin_rows(records)))

    def selected_checkin(self):
        index = self.selected_index("Check-ins")
        if index is None:
            self.status.set_text("Select a saved check-in.")
            return None
        return self.saved_checkins[index]

    def export_selected(self, _button):
        record = self.selected_checkin()
        if record is not None:
            self.save_file(f"PSUM-check-in-{record.evidence_id or record.id}.txt",
                           render_checkin_text(record).encode("utf-8"))

    def delete_selected(self, _button):
        record = self.selected_checkin()
        if record is not None and self.confirm("Permanently delete this check-in?", "Delete"):
            try:
                removed = self.storage.delete(record.id)
                self.refresh_history()
                self.status.set_text("Check-in deleted." if removed else "Check-in already removed.")
            except sqlite3.Error as error:
                self.status.set_text(str(error))

    def update_reading(self, reading):
        self.record.set_sensitive(reading.battery_present is True and reading.per_battery_issue is None)
        self.diagnostic.set_text(diagnose_thresholds(reading, self.thresholds).message)
        self.cockpit.update(reading)

    def record_checkin(self, _button):
        reading = self.reading
        if (reading is None or reading.battery_present is not True or reading.per_battery_issue
                or self.read_state == "READ FAILED"):
            return
        dialog = Gtk.Dialog(title="Record battery check-in", transient_for=self, modal=True)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.ACCEPT)
        note = Gtk.Entry(placeholder_text="Optional note", margin=12, activates_default=True)
        dialog.get_content_area().add(note)
        dialog.set_default_response(Gtk.ResponseType.ACCEPT)
        dialog.show_all()
        try:
            if dialog.run() == Gtk.ResponseType.ACCEPT:
                health = calculate_health(reading)
                self.storage.add(BatteryCheckIn(
                    recorded_at=local_now(), battery_id=battery_identity(reading),
                    charge_percent=reading.charge_percent, state=charging_state(reading).value,
                    health_percent=health.percent, cycle_count=reading.cycle_count, note=note.get_text().strip(),
                ))
                self.refresh_history()
                self.status.set_text("Check-in saved")
        except (ValueError, sqlite3.Error) as error:
            self.status.set_text(str(error))
        finally:
            dialog.destroy()

    def export_checkins(self, _button):
        self.export("PSUM-check-ins.csv", CHECKIN_COLUMNS, checkin_rows(self.saved_checkins))

    def export_snapshots(self, _button):
        self.export("PSUM-Lenovo-snapshots.csv", SNAPSHOT_COLUMNS,
                    snapshot_rows(self.saved_snapshots))


class PmiWindow(PowerWindow):
    def __init__(self, app):
        super().__init__(app, "PSUM-PMI · Power Management Info")
        settings = pmi.load_local_data(pmi.SETTINGS, {})
        settings = settings if isinstance(settings, dict) else {}
        history = pmi.load_local_data(pmi.HISTORY, [])
        self.samples = [
            row for row in history if isinstance(row, dict)
            and all(field in row for field in TIMELINE_COLUMNS[:4])
        ][-2000:] if isinstance(history, list) else []
        self.settings = settings
        self.last_sample = None
        self.packs = []
        self.inventory = self.table("Inventory", ("Battery", "Manufacturer", "Chemistry", "Charge (%)", "State"),
                                    ("Battery details…", self.show_pack))
        self.views["Inventory"].connect("row-activated", lambda *_: self.show_pack())
        self.timeline = self.table(
            "Timeline", ("Time", "Power source", "State", "Charge (%)"),
            ("Export timeline…", self.export_timeline),
        )
        timeline_page = self.notebook.get_nth_page(2)
        record = Gtk.CheckButton(label="Record timeline")
        record.set_active(bool(settings.get("record", True)))
        record.connect("toggled", self.toggle_recording)
        timeline_page.pack_start(record, False, False, 0)
        self.chart = Gtk.DrawingArea()
        self.chart.set_size_request(-1, 145)
        self.chart.set_tooltip_text("Charge percentage for the last 100 samples, equally spaced")
        self.chart.get_accessible().set_name("Charge timeline chart")
        self.chart.connect("draw", self.draw_chart)
        timeline_page.pack_start(self.chart, False, False, 0)
        timeline_page.reorder_child(self.chart, 1)
        self.stats = Gtk.Label(xalign=0, yalign=0, margin=12, selectable=True, wrap=True)
        self.notebook.append_page(self.stats, Gtk.Label(label="Statistics"))
        self.experience = Gtk.Label(xalign=0, yalign=0, margin=12, selectable=True, wrap=True)
        self.notebook.append_page(self.experience, Gtk.Label(label="Experience"))
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
        self.pack_picker = Gtk.ComboBoxText()
        self.pack_picker.connect("changed", self.show_picked_pack)
        self.pack_details = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        scroller = Gtk.ScrolledWindow()
        scroller.add(self.pack_details)
        info.pack_start(self.pack_picker, False, False, 0)
        info.pack_start(scroller, True, True, 0)
        self.notebook.append_page(info, Gtk.Label(label="Battery Info"))
        self.show_picked_pack()
        calibration = Gtk.Label(label=pmi.CALIBRATION_GUIDANCE, xalign=0, yalign=0,
                                margin=12, selectable=True, wrap=True)
        self.notebook.append_page(calibration, Gtk.Label(label="Calibration"))
        self.started = monotonic()
        self.add_settings()
        self.apply_theme()
        self.refresh_timeline()
        seconds = settings.get("interval")
        self.start_timer(int(seconds) if seconds in (2, 5, 10, 30, 60) else 5)

    def show_pack(self, *_args):
        index = self.selected_index("Inventory")
        if index is None:
            self.status.set_text("Select a battery in the inventory.")
            return
        self.pack_picker.set_active(index)
        self.notebook.set_current_page(self.notebook.page_num(self.pack_picker.get_parent()))

    def show_picked_pack(self, *_args):
        index = self.pack_picker.get_active()
        if index < 0 or index >= len(self.packs):
            text = "No installed batteries were reported."
        else:
            pack = self.packs[index]
            text = "\n".join(f"{field} · {value}" for field, value, _source in detail_rows(pack)
                             if field not in {"Battery matching", "Lenovo design reference"})
        self.pack_details.get_buffer().set_text(text)

    def add_settings(self):
        page = Gtk.Grid(row_spacing=12, column_spacing=12, margin=12)
        self.notebook.append_page(page, Gtk.Label(label="Settings"))
        theme = Gtk.ComboBoxText()
        for name in THEMES:
            theme.append(name, name)
        current = self.settings.get("theme", "Dark")
        theme.set_active_id(current if current in THEMES else "System")
        interval = Gtk.ComboBoxText()
        for seconds in (2, 5, 10, 30, 60):
            interval.append(str(seconds), f"{seconds} seconds")
        current = self.settings.get("interval", 5)
        interval.set_active_id(str(int(current)) if current in (2, 5, 10, 30, 60) else "5")
        for row, (label, widget) in enumerate((("GTK appearance", theme), ("Refresh interval", interval))):
            page.attach(Gtk.Label(label=label, xalign=0), 0, row, 1, 1)
            page.attach(widget, 1, row, 1, 1)
        box = Gtk.Box()
        page.attach(box, 0, 2, 2, 1)
        self.button(box, "Save settings", lambda *_: self.save_preferences({
            "theme": theme.get_active_id(), "interval": int(interval.get_active_id()),
        }))

    def apply_theme(self):
        _apply_theme(self.settings.get("theme", "Dark"))

    def save_preferences(self, updates):
        settings = {**self.settings, **updates}
        try:
            pmi.write_json(pmi.SETTINGS, settings)
        except OSError as error:
            self.status.set_text(str(error))
            return False
        self.settings = settings
        if "theme" in updates:
            self.apply_theme()
            self.schedule_timer(settings["interval"])
        self.status.set_text("Settings saved.")
        return True

    def toggle_recording(self, button):
        if not self.save_preferences({"record": button.get_active()}):
            button.handler_block_by_func(self.toggle_recording)
            button.set_active(bool(self.settings.get("record", True)))
            button.handler_unblock_by_func(self.toggle_recording)

    def read_hardware(self):
        return self.provider.read(), self.provider.batteries()

    def update_extra(self, packs):
        if packs != self.packs:
            index = self.selected_index("Inventory")
            device = self.packs[index].device_id if index is not None else None
            picked = self.pack_picker.get_active()
            picked_device = self.packs[picked].device_id if 0 <= picked < len(self.packs) else None
            self.packs = packs
            self.fill(self.inventory, (
                (pack.name, pack.manufacturer, pack.chemistry, pack.charge_percent, pack.status) for pack in packs
            ))
            for index, pack in enumerate(packs):
                if device is not None and pack.device_id == device:
                    self.views["Inventory"].get_selection().select_path(Gtk.TreePath.new_from_indices([index]))
                    break
            self.pack_picker.remove_all()
            chosen = 0
            for index, pack in enumerate(packs):
                self.pack_picker.append_text(pack.name or f"Battery {index + 1}")
                if picked_device is not None and pack.device_id == picked_device:
                    chosen = index
            self.pack_picker.set_active(chosen if packs else -1)
    def update_reading(self, reading):
        self.update_statistics()
        now = monotonic()
        if not self.settings.get("record", True) or (
            self.last_sample is not None and now - self.last_sample < 60
        ):
            return
        row = pmi.linux_power_status(reading)
        row["time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        samples = (self.samples + [row])[-2000:]
        pmi.write_json(pmi.HISTORY, samples)
        self.samples = samples
        self.last_sample = now
        self.refresh_timeline()

    def refresh_timeline(self):
        self.fill(self.timeline, (
            tuple(row.get(field) for field in TIMELINE_COLUMNS[:4]) for row in reversed(self.samples)
        ))
        self.chart.queue_draw()
        self.update_statistics()

    def update_statistics(self):
        values = [row["percent"] for row in self.samples
                  if isinstance(row.get("percent"), (int, float)) and 0 <= row["percent"] <= 100]
        minutes = int((monotonic() - self.started) / 60)
        lines = [f"Recorded samples: {len(self.samples):,}", f"Session duration: {minutes} min"]
        if values:
            lines.extend((f"Lowest charge: {min(values):g}%", f"Highest charge: {max(values):g}%",
                          f"Average charge: {sum(values) / len(values):.1f}%"))
        else:
            lines.append("Charge statistics will appear after a reading is recorded.")
        if self.samples:
            lines.append(f"First retained sample: {self.samples[0]['time']}")
        self.stats.set_text("\n".join(lines))
        current = charging_state(self.reading).value if self.reading else "Unavailable"
        first = self.samples[0]["time"] if self.samples else "No sample saved"
        self.experience.set_text(
            f"Session duration · {minutes // 60}h {minutes % 60}m\n"
            f"First retained sample · {first}\nCurrent state · {current}\n"
            f"Retained observations · {len(self.samples):,}\n\n"
            "The timeline records observations while PSUM-PMI is open."
        )

    def draw_chart(self, area, context):
        width = area.get_allocated_width()
        height = area.get_allocated_height()
        top, bottom, left, right = 12, height - 23, 44, width - 16
        style = area.get_style_context()
        color = style.get_color(style.get_state())
        context.set_font_size(11)
        for level in (100, 50, 0):
            y = bottom - level * (bottom - top) / 100
            context.set_source_rgba(color.red, color.green, color.blue, 0.25)
            context.move_to(left, y)
            context.line_to(right, y)
            context.stroke()
            context.set_source_rgb(color.red, color.green, color.blue)
            context.move_to(6, y + 4)
            context.show_text(f"{level}%")
        rows = self.samples[-100:]
        context.set_source_rgb(color.red, color.green, color.blue)
        context.set_line_width(2)
        previous = None
        for index, row in enumerate(rows):
            value = row.get("percent")
            if not isinstance(value, (int, float)) or not 0 <= value <= 100:
                previous = None
                continue
            x = left + index * (right - left) / max(len(rows) - 1, 1)
            y = bottom - value * (bottom - top) / 100
            if previous is not None:
                context.move_to(*previous)
                context.line_to(x, y)
                context.stroke()
            context.arc(x, y, 2, 0, 6.28319)
            context.fill()
            previous = (x, y)
        context.move_to(left, height - 5)
        context.show_text("Charge · last 100 samples")
        return False

    def export_timeline(self, _button):
        self.export("PSUM-PMI-timeline.csv", TIMELINE_COLUMNS,
                    (tuple(row.get(field) for field in TIMELINE_COLUMNS) for row in self.samples))


def run(*, pmi: bool = False) -> int:
    app = Gtk.Application(application_id="local.psum.PMI" if pmi else "local.psum.CheckInterrogation")
    window_type = PmiWindow if pmi else CheckInWindow

    def activate(application):
        window = application.get_active_window()
        if window is None:
            window = window_type(application)
            window.show_all()
        window.present()

    app.connect("activate", activate)
    return app.run([])
