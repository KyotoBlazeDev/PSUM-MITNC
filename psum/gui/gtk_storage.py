# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Stored-battery profiles and inspections in the GTK frontend."""

from math import isfinite
import sqlite3

from gi.repository import Gtk

from psum.checkin.csv_export import INSPECTION_COLUMNS, inspection_rows
from psum.checkin.history_filter import in_date_range, parse_date_range
from psum.checkin.model import BatteryLifecycle, StoredBatteryInspection
from psum.checkin.reminders import stored_reminders
from psum.checkin.schedule import next_stored_battery_check
from psum.checkin.text_export import render_inspection_text
from psum.utils.datetime_utils import local_now

CONDITIONS = (
    ("swelling", "Swelling or deformation"),
    ("leakage", "Leakage"),
    ("unusual_odor", "Unusual odor"),
    ("unexpected_warmth", "Unexpected warmth"),
)
RESULTS = ("CHECK COMPLETE", "CHECK INCOMPLETE", "STOP CHECK")


class StoragePage(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=8)
        self.window = window
        self.storage = window.storage
        self.profiles = Gtk.ComboBoxText()
        self.lifecycle = Gtk.ComboBoxText()
        for state in BatteryLifecycle:
            self.lifecycle.append(state.value, state.value)
        self.new_id = Gtk.Entry(placeholder_text="Battery profile ID", activates_default=False)
        self.reminders = Gtk.Label(xalign=0, wrap=True, selectable=True)
        self.profile_details = Gtk.Label(xalign=0, wrap=True, selectable=True)
        self.actions = []
        for label, widget, button, handler in (
            ("Saved profile", self.profiles, "Record inspection…", self.inspect),
            ("Lifecycle", self.lifecycle, "Save lifecycle", self.save_lifecycle),
            ("Add profile", self.new_id, "Add as stored", self.add_profile),
        ):
            row = Gtk.Box(spacing=8)
            row.pack_start(Gtk.Label(label=label, xalign=0, width_chars=14), False, False, 0)
            row.pack_start(widget, True, True, 0)
            self.actions.append(window.button(row, button, handler))
            self.pack_start(row, False, False, 0)
        row = Gtk.Box(spacing=8)
        self.actions.append(window.button(row, "Inspection history…", self.history))
        self.actions.append(window.button(row, "Export inspections…", self.export))
        self.pack_start(row, False, False, 0)
        self.pack_start(self.profile_details, False, False, 0)
        self.pack_start(self.reminders, False, False, 0)
        self.profiles.connect("changed", self.profile_changed)
        self.reload()

    def reminder_lines(self):
        batteries = [
            (profile, self.storage.get_lifecycle(profile, BatteryLifecycle.UNKNOWN_HISTORICAL),
             self.storage.latest_stored_inspection(profile))
            for profile in self.storage.known_profile_ids()
        ]
        return [
            f"{reminder.profile_id} · {reminder.status}"
            + (f" · {reminder.due.astimezone().date()}" if reminder.due else "")
            for reminder in stored_reminders(batteries, local_now())
        ]

    def reload(self, profile=None):
        current = profile or self.profiles.get_active_id()
        self.profiles.remove_all()
        for profile_id in self.storage.known_profile_ids():
            self.profiles.append(profile_id, profile_id)
        if not current or not self.profiles.set_active_id(current):
            self.profiles.set_active(0)
        self.profile_changed()
        self.reminders.set_text("\n".join(self.reminder_lines()) or "No storage reminders due soon.")

    def profile_changed(self, *_args):
        profile = self.profiles.get_active_id()
        self.lifecycle.set_sensitive(bool(profile))
        for index in (0, 1, 3, 4):
            self.actions[index].set_sensitive(bool(profile))
        if profile:
            state = self.storage.get_lifecycle(profile, BatteryLifecycle.UNKNOWN_HISTORICAL)
            self.lifecycle.set_active_id(state.value)
            self.actions[0].set_sensitive(state not in {BatteryLifecycle.RETIRED, BatteryLifecycle.RECYCLED})
            latest = self.storage.latest_stored_inspection(profile)
            due = next_stored_battery_check(latest, state)
            summary = f"{latest.checked_at.astimezone().date()} · {latest.result}" if latest else "No inspection recorded"
            due_text = ("Due now" if latest is None else due.astimezone().date().isoformat()) if due else "Unscheduled"
            self.profile_details.set_text(f"Last inspection · {summary}\nNext inspection · {due_text}")
        else:
            self.profile_details.set_text("No saved profiles.")

    def add_profile(self, _button):
        profile = self.new_id.get_text().strip()
        if profile in self.storage.known_profile_ids():
            self.reload(profile)
            self.window.status.set_text("That battery profile already exists.")
        elif self.write_lifecycle(profile, BatteryLifecycle.STORED):
            self.new_id.set_text("")

    def save_lifecycle(self, _button):
        self.write_lifecycle(self.profiles.get_active_id(), BatteryLifecycle(self.lifecycle.get_active_id()))

    def write_lifecycle(self, profile, state):
        try:
            inspection = self.storage.latest_stored_inspection(profile)
            if inspection is not None and inspection.result == "STOP CHECK" and state not in {
                BatteryLifecycle.ATTENTION_REQUIRED, BatteryLifecycle.RETIRED, BatteryLifecycle.RECYCLED,
            }:
                self.profile_changed()
                raise ValueError("Record a new safe inspection before setting an active lifecycle.")
            self.storage.set_lifecycle(profile, state)
            self.reload(profile)
            self.window.status.set_text("Battery lifecycle saved.")
            return True
        except (ValueError, sqlite3.Error) as error:
            self.window.status.set_text(str(error))
            return False

    def history(self, _button):
        profile = self.profiles.get_active_id()
        records = self.storage.stored_inspections(profile, 1_000_000)
        shown = []
        dialog = Gtk.Dialog(title=f"Inspection history · {profile}", transient_for=self.window, modal=True)
        dialog.set_default_size(740, 480)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        body = dialog.get_content_area()
        filters = Gtk.Box(spacing=6, margin=8)
        body.pack_start(filters, False, False, 0)
        outcome = Gtk.ComboBoxText()
        for label in ("All results", *RESULTS):
            outcome.append_text(label)
        outcome.set_active(0)
        start = Gtk.Entry(placeholder_text="From YYYY-MM-DD")
        end = Gtk.Entry(placeholder_text="To YYYY-MM-DD")
        for widget in (outcome, start, end):
            filters.pack_start(widget, True, True, 0)
        columns = ("Saved at", "Result", "Charge (%)", "Voltage (V)", "Evidence ID")
        model = Gtk.ListStore(str, str, str, str, str)
        view = Gtk.TreeView(model=model)
        selection = view.get_selection()
        selection.set_mode(Gtk.SelectionMode.MULTIPLE)
        for index, label in enumerate(columns):
            view.append_column(Gtk.TreeViewColumn(label, Gtk.CellRendererText(), text=index))
        scroll = Gtk.ScrolledWindow()
        scroll.add(view)
        body.pack_start(scroll, True, True, 0)
        feedback = Gtk.Label(xalign=0, margin=8)
        body.pack_start(feedback, False, False, 0)

        def show_filtered(*_args):
            try:
                first, last = parse_date_range(start.get_text(), end.get_text())
            except ValueError as error:
                feedback.set_text(str(error))
                return
            wanted = outcome.get_active_text() if outcome.get_active() > 0 else None
            shown[:] = [record for record in records if (wanted is None or record.result == wanted)
                        and in_date_range(record.checked_at, first, last)]
            self.window.fill(model, ((record.checked_at.isoformat(sep=" ", timespec="seconds"),
                                      record.result, record.charge_percent, record.voltage, record.evidence_id)
                                     for record in shown))
            feedback.set_text(f"{len(shown)} inspections")

        def selected():
            _, paths = selection.get_selected_rows()
            return [shown[path.get_indices()[0]] for path in paths]

        def export_text(_button):
            chosen = selected()
            if len(chosen) != 1:
                feedback.set_text("Select one inspection to export.")
                return
            record = chosen[0]
            self.window.save_file(f"PSUM-inspection-{record.evidence_id or record.id}.txt",
                                  render_inspection_text(record).encode("utf-8"))

        def compare(_button):
            chosen = selected()
            if len(chosen) != 2:
                feedback.set_text("Select two inspections to compare.")
                return
            older, newer = sorted(chosen, key=lambda record: record.checked_at)
            self.window.show_rows("Compare inspections", [
                ("Result", older.result, newer.result),
                *((label, getattr(older, field), getattr(newer, field)) for field, label in (
                    ("physically_inspected", "Physically inspected"), *CONDITIONS,
                    ("charge_percent", "Measured charge (%)"), ("voltage", "Measured voltage (V)"),
                )),
            ], columns=("Field", older.checked_at.isoformat(), newer.checked_at.isoformat()))

        self.window.button(filters, "Apply filters", show_filtered)
        actions = Gtk.Box(spacing=6, margin=8)
        body.pack_start(actions, False, False, 0)
        self.window.button(actions, "Export shown CSV…", lambda *_: self.window.export(
            "PSUM-stored-inspections.csv", INSPECTION_COLUMNS, inspection_rows(shown)))
        self.window.button(actions, "Export selected text…", export_text)
        self.window.button(actions, "Compare two…", compare)
        show_filtered()
        dialog.show_all()
        try:
            dialog.run()
        finally:
            dialog.destroy()

    def export(self, _button):
        records = self.storage.stored_inspections(self.profiles.get_active_id(), 1_000_000)
        self.window.export("PSUM-stored-inspections.csv", INSPECTION_COLUMNS, inspection_rows(records))

    def inspect_selected(self):
        if self.actions[0].get_sensitive():
            self.inspect(None)

    def inspect(self, _button):
        profile = self.profiles.get_active_id()
        dialog = Gtk.Dialog(title=f"Inspect stored battery {profile}", transient_for=self.window, modal=True)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Save inspection", Gtk.ResponseType.ACCEPT)
        grid = Gtk.Grid(row_spacing=8, column_spacing=12, margin=12)
        dialog.get_content_area().add(grid)
        fields = {}
        questions = (("inspected", "Physically inspected"), *CONDITIONS)
        for index, (field, label) in enumerate(questions):
            combo = Gtk.ComboBoxText()
            combo.append("yes", "Yes")
            combo.append("no", "No")
            fields[field] = combo
            grid.attach(Gtk.Label(label=label, xalign=0), 0, index, 1, 1)
            grid.attach(combo, 1, index, 1, 1)
        charge = Gtk.Entry(placeholder_text="Optional")
        voltage = Gtk.Entry(placeholder_text="Optional")
        for index, (label, entry) in enumerate((("Measured charge (%)", charge), ("Measured voltage (V)", voltage)), 5):
            grid.attach(Gtk.Label(label=label, xalign=0), 0, index, 1, 1)
            grid.attach(entry, 1, index, 1, 1)
        feedback = Gtk.Label(xalign=0, wrap=True, max_width_chars=46)
        grid.attach(feedback, 0, 7, 2, 1)

        def update_fields(*_args):
            inspected = fields["inspected"].get_active_id() == "yes"
            for field, _label in CONDITIONS:
                fields[field].set_sensitive(inspected)
            hazard = inspected and any(fields[field].get_active_id() == "yes" for field, _label in CONDITIONS)
            if hazard:
                charge.set_text("")
                voltage.set_text("")
            charge.set_sensitive(not hazard)
            voltage.set_sensitive(not hazard)
            feedback.set_text("Stop the inspection. Skip measurements." if hazard else "")
            return hazard

        for combo in fields.values():
            combo.connect("changed", update_fields)
        update_fields()
        dialog.show_all()
        try:
            while dialog.run() == Gtk.ResponseType.ACCEPT:
                hazard = update_fields()
                inspected = fields["inspected"].get_active_id()
                answers = {field: fields[field].get_active_id() for field, _label in CONDITIONS}
                if not inspected or inspected == "yes" and not all(answers.values()):
                    feedback.set_text("Answer each enabled inspection question.")
                    continue
                try:
                    charge_text = charge.get_text().strip() if not hazard else ""
                    voltage_text = voltage.get_text().strip() if not hazard else ""
                    measured_voltage = float(voltage_text.replace(",", ".")) if voltage_text else None
                    if measured_voltage is not None and not isfinite(measured_voltage):
                        raise ValueError("Enter a finite voltage.")
                    self.storage.add_stored_inspection(StoredBatteryInspection(
                        profile_id=profile, checked_at=local_now(), physically_inspected=inspected == "yes",
                        **{field: value == "yes" if inspected == "yes" else None for field, value in answers.items()},
                        charge_measured=bool(charge_text), voltage_measured=bool(voltage_text),
                        charge_percent=int(charge_text) if charge_text else None,
                        voltage=measured_voltage,
                    ))
                except (ValueError, sqlite3.Error) as error:
                    feedback.set_text(str(error))
                    continue
                self.reload(profile)
                self.window.status.set_text("Inspection saved.")
                break
        finally:
            dialog.destroy()
