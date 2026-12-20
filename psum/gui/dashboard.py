# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""A battery display modeled on the Vector W8's amber instrument screen."""

from __future__ import annotations

from datetime import datetime
from math import ceil
import tkinter as tk

from psum.battery.charging_state import charging_state
from psum.battery.health import calculate_health
from psum.battery.telemetry import BatteryTelemetry
from psum.battery.cell_voltage import estimate_cell_group_voltage

BACKGROUND = "#0b0e10"
PANEL = "#171d20"
ORANGE = "#ffac36"
CREAM = "#ffe0a0"
MUTED = "#bd8642"
DEEP = "#0d1214"
DIM = "#443724"
ALERT = "#ff655a"
CRITICAL_CHARGE_PERCENT = 5


def display_scale(master: tk.Misc) -> float:
    """Scale custom pixel geometry relative to Tk's 96-DPI baseline."""
    return float(master.tk.call("tk", "scaling")) / (96 / 72)


def _label(master: tk.Misc, text: str, size: int = 10, color: str = MUTED,
           background: str = DEEP) -> tk.Label:
    return tk.Label(master, text=text, bg=background, fg=color,
                    font=("Consolas", size, "bold"), anchor="w", justify="left")


class VerticalGauge(tk.Canvas):
    """A marked instrument scale; an unavailable reading has no pointer."""

    def __init__(self, master: tk.Misc, title: str, minimum: float,
                 maximum: float, unit: str) -> None:
        scale = display_scale(master)
        pixel = lambda value: round(value * scale)
        super().__init__(master, width=pixel(104), height=pixel(230), bg=DEEP,
                         highlightthickness=0, borderwidth=0)
        self._scale = scale
        self.minimum = minimum
        self.maximum = maximum
        self.selection_border = self.create_rectangle(
            pixel(2), pixel(2), pixel(102), pixel(228), outline="", width=pixel(2))
        self.create_text(pixel(56), pixel(16), text=title, fill=ORANGE,
                         font=("Consolas", 9, "bold"))
        self.create_line(pixel(57), pixel(38), pixel(57), pixel(166),
                         fill=CREAM, width=pixel(2))
        self._tick_labels = []
        for step in range(5):
            y = pixel(38 + step * 32)
            number = maximum - step * (maximum - minimum) / 4
            self.create_line(pixel(57), y, pixel(45), y, fill=CREAM, width=pixel(2))
            tick = self.create_text(pixel(41), y, text=f"{number:g}", anchor="e", fill=MUTED,
                                    font=("Consolas", 9, "bold"))
            self._tick_labels.append(tick)
        self.pointer = self.create_polygon(
            *self._pointer_points(38), fill=ORANGE, outline="", state="hidden")
        self.value_text = self.create_text(
            pixel(56), pixel(193), text=f"-- {unit}", fill=CREAM,
            font=("Consolas", 11, "bold")
        )
        self.source_text = self.create_text(
            pixel(56), pixel(214), text="", fill=MUTED, font=("Consolas", 8)
        )

    def _pointer_points(self, y: float) -> list[int]:
        # The chevron tip meets the rail opposite the tick marks.
        return [round(coord * self._scale)
                for x, dy in ((57, 0), (64, -7), (70, -7), (64, 0), (70, 7), (64, 7))
                for coord in (x, y + dy)]

    def set_maximum(self, maximum: float) -> None:
        self.maximum = maximum
        for step, tick in enumerate(self._tick_labels):
            number = maximum - step * (maximum - self.minimum) / 4
            self.itemconfigure(tick, text=f"{number:g}")

    def show(self, value: float | None, display: str) -> None:
        self.itemconfigure(self.value_text, text=display)
        if value is None:
            self.itemconfigure(self.pointer, state="hidden")
            return
        fraction = max(0.0, min(1.0, (value - self.minimum) / (self.maximum - self.minimum)))
        self.coords(self.pointer, *self._pointer_points(166 - fraction * 128))
        self.itemconfigure(self.pointer, state="normal")

    def show_source(self, source: str) -> None:
        self.itemconfigure(self.source_text, text=source)


class Dashboard(tk.Frame):
    """Live battery instruments, mode keys, and diagnostic threshold control."""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master, bg=BACKGROUND, padx=10, pady=8)
        self._stop_threshold: tk.IntVar | None = None
        self._start_threshold: tk.IntVar | None = None
        self._service_profiles: tuple[str, ...] = ()
        self._current_health_alert: str | None = None
        self._current_charge_alert: str | None = None
        self._last_known_health: tuple[float, str] | None = None
        self._compact = False
        self._selected_instrument = 0
        self._instrument_telemetry = None

        screen = tk.Frame(self, bg=DEEP, highlightbackground=ORANGE,
                          highlightcolor=ORANGE, highlightthickness=2)
        screen.pack(fill="x")
        top = tk.Frame(screen, bg=DEEP, padx=13, pady=6)
        top.pack(fill="x")
        _label(top, "PSUM / BATTERY TELEMETRY", 13, CREAM).pack(side="left")
        self.clock = _label(top, "--:--", 12, CREAM)
        self.clock.pack(side="right")
        self.state = _label(top, "READING...", 11, ORANGE)
        self.state.pack(side="right", padx=(0, 24))
        tk.Frame(screen, bg=ORANGE, height=2).pack(fill="x")
        self.freshness = _label(screen, "AWAITING FIRST READING", 9, MUTED)
        self.freshness.pack(fill="x", padx=13, pady=(3, 1))

        instruments = tk.Frame(screen, bg=DEEP, padx=10, pady=5)
        instruments.pack(fill="x")
        instruments.columnconfigure(2, weight=1)
        states = tk.Frame(instruments, bg=DEEP, width=round(125 * display_scale(self)))
        states.grid(row=0, column=0, sticky="ns")
        states.pack_propagate(False)
        _label(states, "POWER STATE", 9, ORANGE).pack(anchor="w", pady=(0, 5))
        self.state_lamps: dict[str, tk.Label] = {}
        for name in ("CHARGING", "FULL", "IDLE", "DISCHARGING", "PAUSED", "NO BATTERY", "UNKNOWN"):
            lamp = _label(states, name, 9, MUTED)
            lamp.pack(fill="x", pady=3)
            self.state_lamps[name] = lamp

        tk.Frame(instruments, bg=MUTED, width=1).grid(row=0, column=1, sticky="ns", padx=(0, 6))
        gauges = tk.Frame(instruments, bg=DEEP)
        gauges.grid(row=0, column=2, sticky="nsew")
        self.charge_gauge = VerticalGauge(gauges, "CHARGE %", 0, 100, "%")
        self.health_gauge = VerticalGauge(gauges, "HEALTH %", 0, 100, "%")
        self.voltage_gauge = VerticalGauge(gauges, "PACK V", 0, 20, "V")
        self.group_voltage_gauge = VerticalGauge(gauges, "GROUP V EST", 0, 5, "V")
        self.temperature_gauge = VerticalGauge(gauges, "TEMP C", 0, 60, "C")
        gauge_list = (self.charge_gauge, self.health_gauge, self.voltage_gauge,
                      self.group_voltage_gauge, self.temperature_gauge)
        self.instrument_gauges = gauge_list
        self.instrument_names = ("CHARGE", "CAPACITY HEALTH", "PACK VOLTAGE", "GROUP VOLTAGE ESTIMATE", "TEMPERATURE")
        for index, gauge in enumerate(gauge_list):
            gauge.configure(takefocus=True, cursor="hand2")
            gauge.bind("<Button-1>", lambda _event, n=index: self.select_instrument(n, True))
            gauge.bind("<Return>", lambda _event, n=index: self.select_instrument(n))
            gauge.bind("<space>", lambda _event, n=index: self.select_instrument(n))
            gauge.bind("<FocusIn>", lambda _event, n=index: self.select_instrument(n))
            gauge.bind("<Left>", lambda _event, n=index: self.select_instrument((n - 1) % 5, True))
            gauge.bind("<Right>", lambda _event, n=index: self.select_instrument((n + 1) % 5, True))
            gauge.bind("<Enter>", lambda _event, n=index: self._highlight_instrument(n, True))
            gauge.bind("<Leave>", lambda _event, n=index: self._highlight_instrument(n, False))
        def layout_gauges(event):
            columns = min(5, max(1, event.width // self.charge_gauge.winfo_reqwidth()))
            for col in range(5):
                gauges.columnconfigure(col, weight=1 if col < columns else 0)
            for index, gauge in enumerate(gauge_list):
                gauge.grid(row=index // columns, column=index % columns)
        for index, gauge in enumerate(gauge_list):
            gauge.grid(row=0, column=index)
        gauges.bind("<Configure>", layout_gauges)

        tk.Frame(instruments, bg=MUTED, width=1).grid(row=0, column=3, sticky="ns", padx=6)
        readouts = tk.Frame(instruments, bg=DEEP, width=round(154 * display_scale(self)))
        readouts.grid(row=0, column=4, sticky="ns")
        readouts.pack_propagate(False)
        _label(readouts, "RUNTIME", 9, ORANGE).pack(anchor="w")
        self.runtime = _label(readouts, "UNKNOWN", 15, CREAM)
        self.runtime.pack(anchor="w", pady=(3, 0))
        _label(readouts, "POWER SUPPLY", 8, MUTED).pack(anchor="w", pady=(0, 8))
        _label(readouts, "POWER FLOW", 9, ORANGE).pack(anchor="w")
        self.power = _label(readouts, "UNKNOWN", 15, CREAM)
        self.power.pack(anchor="w", pady=(3, 0))
        _label(readouts, "POWER SUPPLY", 8, MUTED).pack(anchor="w", pady=(0, 8))
        _label(readouts, "AC LINE", 9, ORANGE).pack(anchor="w")
        self.ac_line = _label(readouts, "UNKNOWN", 12, CREAM)
        self.ac_line.pack(anchor="w", pady=(3, 0))
        _label(readouts, "POWER SUPPLY", 8, MUTED).pack(anchor="w")

        self.group_voltage_note = _label(screen, "GROUP VOLTAGE ESTIMATE · AWAITING READING", 8, MUTED)
        self.group_voltage_note.pack(fill="x", padx=13, pady=(0, 5))
        self.group_voltage_note.bind("<Configure>", lambda event:
                                     self.group_voltage_note.configure(wraplength=max(100, event.width)))

        inspector = tk.Frame(screen, bg=PANEL, padx=12, pady=6)
        inspector.pack(fill="x", padx=8, pady=(0, 6))
        controls = tk.Frame(inspector, bg=PANEL)
        controls.pack(fill="x")
        self.instrument_heading = _label(controls, "01 / CHARGE", 10, ORANGE, PANEL)
        self.instrument_heading.pack(side="left")
        actions = tk.Frame(controls, bg=PANEL)
        actions.pack(side="right")
        for caption, action in (("◀", lambda: self.select_instrument((self._selected_instrument - 1) % 5)),
                                ("▶", lambda: self.select_instrument((self._selected_instrument + 1) % 5)),
                                ("COPY", self.copy_instrument),
                                ("DETAILS", lambda: self.event_generate("<<BatteryInfoRequested>>", when="tail"))):
            button = tk.Button(actions, text=caption, command=action, bg=DEEP, fg=CREAM,
                               activebackground=ORANGE, activeforeground=DEEP,
                               relief="flat", bd=0, padx=8, font=("Consolas", 9, "bold"), cursor="hand2")
            button.pack(side="left", padx=3)
        self.instrument_description = _label(inspector, "Select an instrument · Tab / arrows / Enter", 9, CREAM, PANEL)
        self.instrument_description.pack(fill="x", pady=(4, 0))
        self.instrument_description.bind("<Configure>", lambda event:
                                         self.instrument_description.configure(wraplength=max(100, event.width)))
        self.select_instrument(0)

        tk.Frame(screen, bg=ORANGE, height=2).pack(fill="x")

        details = tk.Frame(self, bg=PANEL, highlightbackground=MUTED,
                           highlightcolor=MUTED, highlightthickness=1, padx=10, pady=5)
        details.pack(fill="x", pady=(6, 0))
        self.details = details
        for col in range(4):
            details.columnconfigure(col, weight=1, uniform="detail")
        self._values: dict[str, tk.Label] = {}
        self._value_sources: dict[str, tk.Label] = {}
        for col, (key, title) in enumerate((
            ("health", "HEALTH STATUS"), ("cycles", "CYCLE COUNT"),
            ("battery", "BATTERY"), ("profile", "CACHED SLOT ID"),
        )):
            cell = tk.Frame(details, bg=PANEL, padx=5)
            cell.grid(row=0, column=col, sticky="nsew")
            _label(cell, title, 9, ORANGE, PANEL).pack(anchor="w")
            value = _label(cell, "UNKNOWN", 10, CREAM, PANEL)
            value.configure(wraplength=200)
            value.pack(anchor="w", pady=(2, 0))
            self._values[key] = value
            source = _label(cell, "UNAVAILABLE", 8, MUTED, PANEL)
            source.pack(anchor="w", pady=(1, 0))
            self._value_sources[key] = source

        threshold = tk.Frame(self, bg=DEEP, padx=12, pady=5)
        threshold.pack(fill="x", pady=(4, 0))
        self.threshold_panel = threshold
        self._track_scale = display_scale(self)
        track_pixel = lambda value: round(value * self._track_scale)
        self.threshold_caption = _label(
            threshold, "DIAGNOSTIC STOP 80% / COMPARE ONLY", 10, ORANGE
        )
        self.threshold_caption.pack(side="left", padx=(0, 20))
        self.charge_track = tk.Canvas(threshold, width=track_pixel(262),
                                      height=track_pixel(30), bg=DEEP,
                                      highlightthickness=0, borderwidth=0,
                                      cursor="hand2", takefocus=True)
        self.charge_track.pack(side="left")
        self.charge_track.create_line(
            track_pixel(10), track_pixel(15), track_pixel(250), track_pixel(15),
            fill=MUTED, width=track_pixel(3)
        )
        self._stop_handle = self.charge_track.create_rectangle(
            *(track_pixel(value) for value in (196, 7, 208, 23)),
            fill=ORANGE, outline=CREAM
        )
        self.charge_track.bind("<Button-1>", self._set_stop_from_pointer)
        self.charge_track.bind("<B1-Motion>", self._set_stop_from_pointer)
        self.charge_track.bind("<Left>", lambda _event: self._step_stop(-1))
        self.charge_track.bind("<Right>", lambda _event: self._step_stop(1))

        self.service_banner = tk.Frame(
            self, bg=DEEP, highlightbackground=ORANGE, highlightcolor=ORANGE,
            highlightthickness=1, padx=12, pady=8
        )
        self.service_text = _label(self.service_banner, "", 10, CREAM)
        self.service_text.configure(wraplength=820)
        self.service_text.pack(anchor="w")

    def _highlight_instrument(self, index: int, hovering: bool) -> None:
        gauge = self.instrument_gauges[index]
        gauge.configure(bg=PANEL if hovering or index == self._selected_instrument else DEEP)
        gauge.itemconfigure(gauge.selection_border,
                            outline=ORANGE if index == self._selected_instrument else DIM if hovering else "")

    def select_instrument(self, index: int, focus: bool = False) -> str:
        self._selected_instrument = index
        for n in range(5):
            self._highlight_instrument(n, False)
        if focus:
            self.instrument_gauges[index].focus_set()
        if hasattr(self, "instrument_heading"):
            self.instrument_heading.configure(text=f"{index + 1:02d} / {self.instrument_names[index]}")
            self.instrument_description.configure(text=self._instrument_text())
        return "break"

    def _instrument_text(self) -> str:
        gauge = self.instrument_gauges[self._selected_instrument]
        value = gauge.itemcget(gauge.value_text, "text")
        source = gauge.itemcget(gauge.source_text, "text") or "UNAVAILABLE"
        notes = (
            "Reported system charge from the system; aggregate across installed packs.",
            "Derived full/design capacity ratio; a PSUM classification, not a hardware diagnosis.",
            "Validated live pack voltage from the battery driver; the scale is a visual reference.",
            "Estimated pack voltage / inferred series count; individual voltages and imbalance unknown.",
            "Reported battery temperature; unavailable when the provider omits it.",
        )
        explanation = notes[self._selected_instrument]
        t = self._instrument_telemetry
        if t is not None:
            if self._selected_instrument == 1:
                explanation = calculate_health(t).uncertainty_reason or explanation
            elif self._selected_instrument == 2:
                explanation = t.voltage_warning or explanation
            elif self._selected_instrument == 3:
                result = estimate_cell_group_voltage(t)
                explanation = ((result.reference_source + "; " + explanation)
                               if result.average_voltage_v is not None and result.reference_source else result.reason)
        return f"{value} · {source}\n{explanation}"

    def copy_instrument(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(f"{self.instrument_names[self._selected_instrument]}\n{self._instrument_text()}")

    def bind_thresholds(self, start: tk.IntVar, stop: tk.IntVar) -> None:
        self._start_threshold = start
        self._stop_threshold = stop
        stop.trace_add("write", lambda *_: self._render_stop_threshold())
        self._render_stop_threshold()

    def _render_stop_threshold(self) -> None:
        if self._stop_threshold is None:
            return
        try:
            value = self._stop_threshold.get()
        except tk.TclError:
            return
        self.threshold_caption.configure(text=f"DIAGNOSTIC STOP {value}% / COMPARE ONLY")
        x = (10 + max(0, min(100, value)) * 2.4) * self._track_scale
        self.charge_track.coords(self._stop_handle, x - 6 * self._track_scale,
                                7 * self._track_scale, x + 6 * self._track_scale,
                                23 * self._track_scale)

    def _set_stop_from_pointer(self, event: tk.Event) -> None:
        if self._stop_threshold is None or self._start_threshold is None:
            return
        try:
            minimum = max(1, self._start_threshold.get() + 1)
        except tk.TclError:
            return
        self.charge_track.focus_set()
        self._stop_threshold.set(max(
            minimum, min(100, round((event.x / self._track_scale - 10) / 2.4))
        ))

    def _step_stop(self, change: int) -> None:
        if self._stop_threshold is None or self._start_threshold is None:
            return
        try:
            value = self._stop_threshold.get()
            minimum = max(1, self._start_threshold.get() + 1)
        except tk.TclError:
            return
        self._stop_threshold.set(max(minimum, min(100, value + change)))

    def update_service_alert(self, profile_ids: tuple[str, ...]) -> None:
        self._service_profiles = profile_ids
        self._render_service_alert()

    def _render_service_alert(self) -> None:
        messages = []
        critical = self._current_charge_alert is not None or (
            self._current_health_alert is not None and "CRITICAL" in self._current_health_alert
        )
        border = ALERT if critical else ORANGE
        self.service_banner.configure(highlightbackground=border, highlightcolor=border)
        self.service_text.configure(fg="#ffe7e4" if critical else CREAM)
        if self._current_charge_alert:
            messages.append(self._current_charge_alert)
        if self._current_health_alert:
            messages.append(self._current_health_alert)
        if self._service_profiles:
            messages.append(
                "PREVIOUS BATTERY NEEDS ATTENTION / " + ", ".join(self._service_profiles)
                + " / See Battery storage for the inspection result."
            )
        if messages and not self._compact:
            self.service_text.configure(text="\n".join(messages))
            self.service_banner.pack(fill="x", pady=(8, 0))
        else:
            self.service_banner.pack_forget()

    def set_compact(self, compact: bool) -> None:
        self._compact = compact
        if compact:
            self.details.pack_forget()
            self.threshold_panel.pack_forget()
            self.service_banner.pack_forget()
        else:
            self.details.pack(fill="x", pady=(6, 0))
            self.threshold_panel.pack(fill="x", pady=(4, 0))
            self._render_service_alert()

    def alert_messages(self) -> tuple[str, ...]:
        messages = [message for message in (
            self._current_charge_alert, self._current_health_alert
        ) if message]
        if self._service_profiles:
            messages.append("PREVIOUS BATTERY NEEDS ATTENTION / " + ", ".join(self._service_profiles))
        return tuple(messages)

    def update_telemetry(self, telemetry: BatteryTelemetry) -> None:
        self._instrument_telemetry = telemetry
        health = calculate_health(telemetry)
        state = charging_state(telemetry).value.upper()
        self.clock.configure(text=datetime.now().strftime("%H:%M"))
        self.state.configure(text=state)
        active = "PAUSED" if state == "CHARGING PAUSED" else state
        if active not in self.state_lamps:
            active = "UNKNOWN"
        for name, lamp in self.state_lamps.items():
            selected = name == active
            lamp.configure(bg=ORANGE if selected else DEEP,
                           fg=DEEP if selected else MUTED)

        charge = telemetry.charge_percent
        self.charge_gauge.show(charge, _format(charge, "%"))
        self.charge_gauge.show_source(telemetry.source.upper() if charge is not None else "UNAVAILABLE")
        critical_charge = charge is not None and charge <= CRITICAL_CHARGE_PERCENT
        self.charge_gauge.itemconfigure(
            self.charge_gauge.pointer, fill=ALERT if critical_charge else ORANGE
        )
        self.charge_gauge.itemconfigure(
            self.charge_gauge.value_text, fill=ALERT if critical_charge else CREAM
        )
        self._current_charge_alert = (
            f"CRITICAL CHARGE {charge}% / "
            + ("Keep the charger connected." if telemetry.ac_connected is True
               else "Connect the charger and save your work.")
            if critical_charge else None
        )
        self.health_gauge.show(health.percent,
                               health.label.upper() if health.percent is None else f"{health.percent:.1f}%")
        self.health_gauge.show_source(telemetry.source.upper() if health.percent is not None else "UNAVAILABLE")
        voltages = [value / 1000 for value in (telemetry.voltage_mv, telemetry.design_voltage_mv)
                    if value is not None]
        self.voltage_gauge.set_maximum(max(20, ceil(max(voltages) / 5) * 5) if voltages else 20)
        self.voltage_gauge.show(
            telemetry.voltage_mv / 1000 if telemetry.voltage_mv is not None else None,
            "UNKNOWN" if telemetry.voltage_mv is None else f"{telemetry.voltage_mv / 1000:.1f} V",
        )
        self.voltage_gauge.show_source(telemetry.source.upper() if telemetry.voltage_mv is not None else "UNAVAILABLE")
        estimate = estimate_cell_group_voltage(telemetry)
        average = estimate.average_voltage_v
        self.group_voltage_gauge.show(average, "UNKNOWN" if average is None else f"{average:.3f} V")
        cached = bool(estimate.reference_source and estimate.reference_source.startswith("Cached Lenovo"))
        self.group_voltage_gauge.show_source(
            "UNAVAILABLE" if average is None else f"EST · {'CACHE' if cached else 'LIVE'}")
        self.group_voltage_note.configure(text=(
            f"GROUP VOLTAGE ESTIMATE · {estimate.reason}" if average is None else
            "ESTIMATED AVERAGE · "
            + ("Lenovo cache; freshness unknown · " if cached else "Live design reference · ")
            + "Select GROUP V EST for details."))
        self.temperature_gauge.show(
            telemetry.temperature_c,
            "UNKNOWN" if telemetry.temperature_c is None else f"{telemetry.temperature_c:.1f} C",
        )
        self.temperature_gauge.show_source(telemetry.source.upper() if telemetry.temperature_c is not None else "UNAVAILABLE")
        self.runtime.configure(text=_format(telemetry.estimated_runtime_min, " min"))
        rate = telemetry.rate_mw
        self.power.configure(text="UNKNOWN" if rate is None else f"{rate / 1000:+.1f} W")
        ac = ("CONNECTED" if telemetry.ac_connected is True else
              "OFFLINE" if telemetry.ac_connected is False else "UNKNOWN")
        self.ac_line.configure(text=ac)

        if health.percent is not None:
            self._last_known_health = (health.percent, health.label)
            health_text = f"{health.percent:.1f}% / {health.label}"
        elif health.uncertainty_reason:
            health_text = f"Uncertain / {health.uncertainty_reason}"
        elif self._last_known_health is not None:
            last_percent, last_label = self._last_known_health
            health_text = f"Unknown now / last known {last_percent:.1f}% ({last_label})"
        else:
            health_text = "Unknown"
        self._values["health"].configure(text=health_text)
        self._values["cycles"].configure(text=_format(telemetry.cycle_count))
        self._values["battery"].configure(
            text="Multiple or mismatched batteries" if telemetry.per_battery_issue
            else telemetry.name or "Unknown"
        )
        self._values["profile"].configure(text=telemetry.registry_profile_id or "Not found")
        self._value_sources["health"].configure(
            text=telemetry.source.upper() if health.percent is not None else
                 "READINGS DISAGREE" if health.uncertainty_reason else
                 "PREVIOUS READING" if self._last_known_health is not None else "UNAVAILABLE"
        )
        self._value_sources["cycles"].configure(
            text=telemetry.source.upper() if telemetry.cycle_count is not None else "UNAVAILABLE"
        )
        self._value_sources["battery"].configure(
            text=telemetry.source.upper() if telemetry.name and not telemetry.per_battery_issue else "UNAVAILABLE"
        )
        self._value_sources["profile"].configure(
            text="LENOVO CACHE · AGE UNKNOWN" if telemetry.registry_profile_id else "UNAVAILABLE"
        )

        if health.uncertainty_reason:
            self._current_health_alert = f"HEALTH UNCERTAIN / {health.uncertainty_reason}."
        elif health.label == "Critical":
            self._current_health_alert = (
                f"CRITICAL BATTERY HEALTH {health.percent:.1f}% / Arrange battery replacement."
            )
        elif health.percent is not None and health.label != "Good":
            self._current_health_alert = f"CURRENT BATTERY HEALTH {health.percent:.1f}% / {health.label}."
        elif health.percent is None and self._last_known_health is not None:
            last_percent, last_label = self._last_known_health
            self._current_health_alert = (
                f"LAST KNOWN {'CRITICAL' if last_label == 'Critical' else 'BATTERY'} HEALTH "
                f"{last_percent:.1f}% / Current health reading unavailable."
                if last_label != "Good" else None
            )
        else:
            self._current_health_alert = None
        self._render_service_alert()
        self.select_instrument(self._selected_instrument)


def _format(value: object, suffix: str = "") -> str:
    return "Unknown" if value is None else f"{value}{suffix}"
