# SPDX-License-Identifier: LicenseRef-MITNC-1.0
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from psum.battery.registry_profiles import RegistryBatteryProfile
from psum.gui.dashboard import CREAM, DEEP, ORANGE
from psum.checkin.model import BatteryLifecycle, StoredBatteryInspection
from psum.checkin.schedule import next_stored_battery_check
from psum.checkin.reminders import Reminder, stored_reminders
from psum.checkin.inspection_status import inspection_action
from psum.checkin.storage import CheckInStorage
from psum.gui.stored_battery_dialog import StoredBatteryCheckDialog
from psum.gui.stored_battery_history import StoredBatteryHistoryDialog
from psum.gui.data_sources import _threshold
from psum.utils.datetime_utils import display_datetime, local_now


class BatteryStorageView(ttk.Frame):
    """Display Lenovo cache profiles and battery records retained in PSUM."""

    def __init__(self, master: tk.Misc, storage: CheckInStorage) -> None:
        super().__init__(master, padding=12)
        self.storage = storage
        self.profiles: dict[str, RegistryBatteryProfile] = {}
        self._source_profiles: tuple[RegistryBatteryProfile, ...] = ()
        notice = (
            "Read-only Lenovo cache; freshness unknown. Slot associations may be stale "
            "and do not confirm the installed battery. Capacity is from before a gauge "
            "reset, not a current measurement. Saved historical IDs may have no cache "
            "values. Refresh only rereads the cache."
        )
        ttk.Label(self, text=notice, wraplength=680).grid(row=0, column=0, sticky="w", pady=(0, 10))
        columns = ("role", "profile", "action", "design", "full", "health", "thresholds")
        # Keep a compact, fixed profile list. Letting this row absorb vertical
        # resizing can collapse its data rows behind the header when the detail
        # panel has a large requested height (especially with Windows DPI scaling).
        self.tree = ttk.Treeview(self, columns=columns, show="headings", height=4)
        headings = (
            ("role", "Cached slot", 130), ("profile", "Battery ID", 150),
            ("action", "Inspection action", 230),
            ("design", "Cached design mWh", 175), ("full", "Pre-reset full mWh", 175),
            ("health", "Pre-reset ratio", 145), ("thresholds", "Cached thresholds", 390),
        )
        for column, title, width in headings:
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, anchor="w", stretch=False)
        self.tree.grid(row=1, column=0, sticky="nsew")
        table_scroll = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        table_scroll.grid(row=2, column=0, sticky="ew")
        self.tree.configure(xscrollcommand=table_scroll.set)
        self.tree.tag_configure("current", background="#28302a", foreground=CREAM)
        self.tree.bind("<<TreeviewSelect>>", self._selection_changed)

        actions = ttk.Frame(self)
        actions.grid(row=3, column=0, sticky="ew", pady=(10, 4))
        self.check_button = ttk.Button(actions, text="Mark Checked…", command=self._mark_checked, state="disabled")
        self.check_button.pack(side="left")
        self.history_button = ttk.Button(actions, text="View History…", command=self._view_history, state="disabled")
        self.history_button.pack(side="left", padx=(8, 0))
        ttk.Label(actions, text="Lifecycle:").pack(side="left", padx=(18, 4))
        self.lifecycle_value = tk.StringVar()
        self.lifecycle_combo = ttk.Combobox(
            actions, textvariable=self.lifecycle_value, state="readonly", width=24,
            values=tuple(state.value for state in BatteryLifecycle),
        )
        self.lifecycle_combo.pack(side="left")
        self.lifecycle_button = ttk.Button(
            actions, text="Apply", command=self._apply_lifecycle, state="disabled"
        )
        self.lifecycle_button.pack(side="left", padx=(6, 0))
        self.detail = ttk.LabelFrame(self, text="Stored battery check", padding=12)
        self.detail.grid(row=4, column=0, sticky="nsew", pady=(4, 0))
        self.detail_text = tk.Text(
            self.detail, wrap="word", height=12, borderwidth=0,
            background=DEEP, foreground=CREAM, insertbackground=ORANGE,
            selectbackground=ORANGE, selectforeground=DEEP,
            font=("Consolas", 10), padx=4, pady=4,
        )
        detail_scroll = ttk.Scrollbar(self.detail, orient="vertical", command=self.detail_text.yview)
        self.detail_text.configure(yscrollcommand=detail_scroll.set)
        self.detail_text.grid(row=0, column=0, sticky="nsew")
        detail_scroll.grid(row=0, column=1, sticky="ns")
        self.detail.rowconfigure(0, weight=1)
        self.detail.columnconfigure(0, weight=1)
        self._set_detail("Select a stored battery record.")
        self.rowconfigure(1, weight=0, minsize=105)
        self.rowconfigure(4, weight=1)
        self.columnconfigure(0, weight=1)

    def update_profiles(self, profiles: tuple[RegistryBatteryProfile, ...]) -> None:
        selected_id = self.tree.selection()[0] if self.tree.selection() else None
        self._source_profiles = profiles
        known = {profile.profile_id.casefold() for profile in profiles}
        historical = tuple(
            RegistryBatteryProfile(profile_id, False, None, None, None, None, None, None, None, None)
            for profile_id in self.storage.known_profile_ids()
            if profile_id.casefold() not in known
        )
        profiles = profiles + historical
        self.profiles = {profile.profile_id: profile for profile in profiles}
        self.tree.delete(*self.tree.get_children())
        for profile in profiles:
            role = profile.slot or ("Saved history" if profile in historical else "Unmapped")
            health = profile.stored_health_percent
            threshold = _threshold_text(profile)
            inspection = self.storage.latest_stored_inspection(profile.profile_id)
            lifecycle = self.storage.get_lifecycle(
                profile.profile_id, _default_lifecycle(profile, inspection)
            )
            self.tree.insert(
                "", "end", iid=profile.profile_id,
                values=(role, profile.profile_id,
                        inspection_action(lifecycle, inspection, local_now()),
                        _value(profile.design_capacity_mwh),
                        _value(profile.full_charge_before_reset_mwh),
                        "—" if health is None else f"{health:.1f}%", threshold),
                tags=("current",) if profile.is_current else (),
            )
        previous = next((profile for profile in profiles if not profile.is_current), None)
        selected_id = selected_id if selected_id in self.profiles else (
            previous.profile_id if previous else profiles[0].profile_id if profiles else None
        )
        if selected_id is not None:
            self.tree.selection_set(selected_id)
            self.tree.focus(selected_id)
            self._selection_changed()
        else:
            self._selection_changed()

    def refresh_inspection(self, *_: object) -> None:
        self.update_profiles(self._source_profiles)

    def _selected_profile(self) -> RegistryBatteryProfile | None:
        selection = self.tree.selection()
        return self.profiles.get(selection[0]) if selection else None

    def _selection_changed(self, *_: object) -> None:
        profile = self._selected_profile()
        if profile is None:
            self.check_button.configure(state="disabled")
            self.history_button.configure(state="disabled")
            self.lifecycle_button.configure(state="disabled")
            self.lifecycle_combo.configure(state="disabled")
            self._set_detail("Select a battery record.")
            return
        inspection = self.storage.latest_stored_inspection(profile.profile_id)
        lifecycle = self.storage.get_lifecycle(
            profile.profile_id, _default_lifecycle(profile, inspection)
        )
        check_state = "disabled" if lifecycle in {
            BatteryLifecycle.RETIRED, BatteryLifecycle.RECYCLED
        } else "normal"
        self.check_button.configure(state=check_state)
        self.history_button.configure(state="normal")
        self.lifecycle_combo.configure(state="readonly")
        self.lifecycle_button.configure(state="normal")
        self.lifecycle_value.set(lifecycle.value)
        self._set_detail(_inspection_text(profile, inspection, lifecycle))
        self.event_generate("<<BatteryProfileSelected>>")

    @property
    def selected_profile(self) -> RegistryBatteryProfile | None:
        return self._selected_profile()

    def service_attention_profiles(self) -> tuple[str, ...]:
        """Previous profiles with an explicit inspection or lifecycle alert."""
        alerts: list[str] = []
        for profile in self.profiles.values():
            if profile.is_current:
                continue
            inspection = self.storage.latest_stored_inspection(profile.profile_id)
            lifecycle = self.storage.get_lifecycle(
                profile.profile_id, _default_lifecycle(profile, inspection)
            )
            if _needs_service_attention(lifecycle, inspection):
                alerts.append(profile.profile_id)
        return tuple(alerts)

    def reminders(self) -> list[Reminder]:
        batteries = []
        for profile in self.profiles.values():
            inspection = self.storage.latest_stored_inspection(profile.profile_id)
            lifecycle = self.storage.get_lifecycle(
                profile.profile_id, _default_lifecycle(profile, inspection)
            )
            batteries.append((profile.profile_id, lifecycle, inspection))
        return stored_reminders(batteries, local_now())

    def _set_detail(self, text: str) -> None:
        self.detail_text.configure(state="normal")
        self.detail_text.delete("1.0", "end")
        self.detail_text.insert("1.0", text)
        self.detail_text.configure(state="disabled")
        self.detail_text.yview_moveto(0.0)

    def _mark_checked(self) -> None:
        profile = self._selected_profile()
        if profile:
            StoredBatteryCheckDialog(self, profile.profile_id, self.storage)

    def _view_history(self) -> None:
        profile = self._selected_profile()
        if profile:
            StoredBatteryHistoryDialog(self, profile.profile_id, self.storage)

    def _apply_lifecycle(self) -> None:
        profile = self._selected_profile()
        if profile is None:
            return
        try:
            lifecycle = BatteryLifecycle(self.lifecycle_value.get())
        except ValueError:
            return
        inspection = self.storage.latest_stored_inspection(profile.profile_id)
        if (
            inspection is not None
            and inspection.result == "STOP CHECK"
            and lifecycle not in {
                BatteryLifecycle.ATTENTION_REQUIRED,
                BatteryLifecycle.RETIRED,
                BatteryLifecycle.RECYCLED,
            }
        ):
            messagebox.showerror(
                "Hazard status remains active",
                "The latest inspection reported a physical hazard. Record a new safe "
                "inspection before returning this battery to an active lifecycle state.",
                parent=self,
            )
            self.lifecycle_value.set(BatteryLifecycle.ATTENTION_REQUIRED.value)
            return
        self.storage.set_lifecycle(profile.profile_id, lifecycle)
        self.refresh_inspection()


def _value(value: int | None) -> str:
    return "—" if value is None else f"{value:,}"


def _needs_service_attention(
    lifecycle: BatteryLifecycle, inspection: StoredBatteryInspection | None
) -> bool:
    if lifecycle is BatteryLifecycle.RECYCLED:
        return False
    return lifecycle is BatteryLifecycle.ATTENTION_REQUIRED or (
        inspection is not None and inspection.result == "STOP CHECK"
    )


def _threshold_text(profile: RegistryBatteryProfile) -> str:
    return _threshold(profile)


def _inspection_text(
    profile: RegistryBatteryProfile,
    inspection: StoredBatteryInspection | None,
    lifecycle: BatteryLifecycle | None = None,
) -> str:
    lifecycle = lifecycle or _default_lifecycle(profile, inspection)
    role = lifecycle.value
    if inspection is None:
        if lifecycle is BatteryLifecycle.STORED:
            action = "Next check       : Due now"
            result = "CHECK DUE"
        elif lifecycle is BatteryLifecycle.ATTENTION_REQUIRED:
            action = "Next action      : Inspect safely or arrange recycling"
            result = "ATTENTION REQUIRED"
        else:
            action = "Next check       : Not scheduled"
            result = "NO INSPECTION"
        return (
            f"Battery          : {profile.profile_id}\n"
            f"Condition        : {role}\n"
            f"Cached pre-reset ratio: {_health(profile)} (freshness unknown)\n"
            "Last checked     : Never\n"
            f"{action}\n"
            f"Result           : {result}"
        )
    next_check = next_stored_battery_check(inspection, lifecycle)
    days = max(0, (local_now().date() - inspection.checked_at.date()).days)
    hazard = any(
        value is True
        for value in (inspection.swelling, inspection.leakage,
                      inspection.unusual_odor, inspection.unexpected_warmth)
    )
    checks = (
        _check_line("Physically inspected", inspection.physically_inspected, inverse=False),
        _condition_line("swelling or deformation", inspection.swelling),
        _condition_line("leakage", inspection.leakage),
        _condition_line("unusual odor", inspection.unusual_odor),
        _condition_line("unexpected warmth", inspection.unexpected_warmth),
        _measurement_line("Charge", inspection.charge_measured,
                          None if inspection.charge_percent is None else f"{inspection.charge_percent}%", hazard),
        _measurement_line("Voltage", inspection.voltage_measured,
                          None if inspection.voltage is None else f"{inspection.voltage:g} V", hazard),
    )
    if lifecycle is BatteryLifecycle.RECYCLED:
        schedule_line = "Next check       : Not scheduled"
    elif hazard or lifecycle is BatteryLifecycle.ATTENTION_REQUIRED:
        schedule_line = "Next action      : Remove from storage and arrange safe recycling"
    elif next_check is not None:
        schedule_line = f"Next check       : {next_check.astimezone().strftime('%Y-%m-%d')}"
    elif lifecycle is BatteryLifecycle.RETIRED:
        schedule_line = "Next check       : Not scheduled"
    elif lifecycle is BatteryLifecycle.INSTALLED:
        schedule_line = "Next check       : Managed as installed battery"
    else:
        schedule_line = "Next check       : Set lifecycle to Stored to schedule"
    return (
        f"Battery          : {profile.profile_id}\n"
        f"Condition        : {role}\n"
        f"Cached pre-reset ratio: {_health(profile)} (freshness unknown)\n"
        f"Last checked     : {display_datetime(inspection.checked_at)}\n"
        f"{schedule_line}\n"
        f"Days since check : {days}\n\n"
        "Last inspection:\n  " + "\n  ".join(checks) + "\n\n"
        f"Result           : {inspection.result}"
    )


def _health(profile: RegistryBatteryProfile) -> str:
    value = profile.stored_health_percent
    return "Unknown" if value is None else f"{value:.1f}%"


def _default_lifecycle(
    profile: RegistryBatteryProfile,
    inspection: StoredBatteryInspection | None,
) -> BatteryLifecycle:
    if inspection is not None and inspection.result == "STOP CHECK":
        return BatteryLifecycle.ATTENTION_REQUIRED
    if inspection is not None and inspection.physically_inspected:
        return BatteryLifecycle.STORED
    return BatteryLifecycle.UNKNOWN_HISTORICAL


def _check_line(label: str, value: bool | None, inverse: bool = True) -> str:
    if value is None:
        return f"[—] {label}: not checked"
    ok = not value if inverse else value
    return f"[{'OK' if ok else '!!'}] {label}"


def _condition_line(condition: str, observed: bool | None) -> str:
    if observed is None:
        return f"[-] {condition.capitalize()}: not checked"
    if observed:
        return f"[!!] {condition.capitalize()} observed"
    return f"[OK] No {condition}"


def _measurement_line(label: str, measured: bool, value: str | None, hazard: bool = False) -> str:
    if hazard:
        return f"[-] {label}: SKIPPED, safety concern"
    return f"[OK] {label}: {value}" if measured and value else f"[-] {label}: not checked"
