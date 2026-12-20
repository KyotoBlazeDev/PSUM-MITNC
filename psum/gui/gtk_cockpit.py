# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Live GTK instruments and the original Serviam tip deck."""

from dataclasses import dataclass

from gi.repository import Gdk, GdkPixbuf, Gtk

from psum.battery.cell_voltage import estimate_cell_group_voltage
from psum.battery.health import calculate_health
from psum.battery.linux import ACPI_DESIGN_VOLTAGE_SOURCE
from psum.gui.assets import MASCOT
from psum.gui.tips import TIPS


@dataclass(frozen=True)
class Instrument:
    label: str
    value: float | None
    explanation: str
    bounds: tuple[float, float] | None = None
    unit: str = ""
    reference: str = "Scale unavailable"

    @property
    def scale(self):
        if self.value is None:
            return ""
        if self.bounds is None:
            return self.reference
        low, high = self.bounds
        limits = f"{low:g}–{high:g}{self.unit}"
        return limits if low <= self.value <= high else f"Outside {limits}"

    @property
    def fraction(self):
        if self.value is None or self.bounds is None:
            return None
        low, high = self.bounds
        return min(1, max(0, (self.value - low) / (high - low)))


class TipCards(Gtk.Box):
    def __init__(self):
        super().__init__(spacing=12)
        self.index = 0
        mascot = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(MASCOT), 85, 105, True)
        image = Gtk.Image.new_from_pixbuf(mascot)
        image.get_accessible().set_name("Serviam robot mascot")
        self.pack_start(image, False, False, 0)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        self.pack_start(content, True, True, 0)
        self.title = Gtk.Label(xalign=0)
        self.body = Gtk.Label(xalign=0, wrap=True, max_width_chars=65)
        content.pack_start(self.title, False, False, 0)
        content.pack_start(self.body, False, False, 0)
        navigation = Gtk.Box(spacing=6)
        content.pack_start(navigation, False, False, 0)
        for label, step in (("Previous tip", -1), ("Next tip", 1)):
            button = Gtk.Button(label=label)
            button.connect("clicked", self.advance, step)
            navigation.pack_start(button, False, False, 0)
        self.counter = Gtk.Label()
        navigation.pack_start(self.counter, False, False, 0)
        self.advance(None, 0)

    def advance(self, _button, step):
        self.index = (self.index + step) % len(TIPS)
        title, body = TIPS[self.index]
        self.title.set_text(title)
        self.body.set_text(body)
        self.counter.set_text(f"{self.index + 1} / {len(TIPS)}")


class Cockpit(Gtk.Box):
    LABELS = ("Charge", "Capacity health", "Pack voltage", "Group voltage estimate", "Temperature")

    def __init__(self, details):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.index = 0
        self.buttons = []
        self.selection_handlers = []
        self.levels = []
        self.values = [Instrument("Unavailable", None, "Awaiting a battery reading.")] * len(self.LABELS)
        self.source = None
        self.panel = Gtk.FlowBox(column_spacing=8, row_spacing=6, homogeneous=True,
                                min_children_per_line=1, max_children_per_line=5,
                                selection_mode=Gtk.SelectionMode.NONE)
        self.pack_start(self.panel, False, False, 0)
        for index, title in enumerate(self.LABELS):
            card = Gtk.ToggleButton()
            card.set_size_request(130, -1)
            contents = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=6)
            contents.pack_start(Gtk.Label(label=title, wrap=True, justify=Gtk.Justification.CENTER),
                                False, False, 0)
            value = Gtk.Label(label="Unavailable")
            contents.pack_start(value, False, False, 0)
            meter = Gtk.LevelBar(no_show_all=True)
            if index != 0:
                for offset in ("low", "high", "full"):
                    meter.remove_offset_value(offset)
            contents.pack_start(meter, False, False, 0)
            scale = Gtk.Label(no_show_all=True, wrap=True, justify=Gtk.Justification.CENTER)
            contents.pack_start(scale, False, False, 0)
            card.add(contents)
            card.get_accessible().set_name(title)
            handler = card.connect("clicked", lambda _card, selected=index: self.select(selected))
            card.connect("key-press-event", self.key_pressed)
            self.panel.add(card)
            self.buttons.append(card)
            self.selection_handlers.append(handler)
            self.levels.append((value, meter, scale))
        self.display = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        self.pack_start(self.display, False, False, 0)
        self.description = Gtk.Label(xalign=0, wrap=True, selectable=True, max_width_chars=75)
        self.display.pack_start(self.description, False, False, 0)
        actions = Gtk.Box(spacing=6)
        self.display.pack_start(actions, False, False, 0)
        for label, callback in (
            ("Previous instrument", lambda *_: self.select(self.index - 1, focus=True)),
            ("Next instrument", lambda *_: self.select(self.index + 1, focus=True)),
            ("Copy", self.copy),
            ("Details…", details),
        ):
            button = Gtk.Button(label=label)
            button.connect("clicked", callback)
            actions.pack_start(button, False, False, 0)
        dimmers = Gtk.Box(spacing=6)
        self.pack_start(dimmers, False, False, 0)
        for label, target in (("Panel", self.panel), ("Display", self.display)):
            scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 35, 100, 5)
            scale.set_value(100)
            scale.set_draw_value(False)
            scale.get_accessible().set_name(f"{label} brightness")
            scale.connect("value-changed", lambda widget, view=target: view.set_opacity(widget.get_value() / 100))
            dimmers.pack_start(Gtk.Label(label=label), False, False, 0)
            dimmers.pack_start(scale, True, True, 0)
        self.select(0)

    def key_pressed(self, _button, event):
        if event.keyval in (Gdk.KEY_Left, Gdk.KEY_Right):
            self.select(self.index + (-1 if event.keyval == Gdk.KEY_Left else 1), focus=True)
            return True
        return False

    def select(self, index, *, focus=False):
        self.index = index % len(self.LABELS)
        for number, (button, handler) in enumerate(zip(self.buttons, self.selection_handlers)):
            button.handler_block(handler)
            button.set_active(number == self.index)
            button.handler_unblock(handler)
        instrument = self.values[self.index]
        fields = [self.LABELS[self.index], instrument.label]
        if instrument.value is not None:
            fields.extend((self.source, instrument.scale))
        self.description.set_text(" · ".join(fields) + "\n" + instrument.explanation)
        if focus:
            self.buttons[self.index].grab_focus()

    def copy(self, _button):
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(self.description.get_text(), -1)

    def update(self, reading):
        health = calculate_health(reading)
        group = estimate_cell_group_voltage(reading)
        volts = reading.voltage_mv / 1000 if reading.voltage_mv is not None else None
        temp = reading.temperature_c
        charge = reading.charge_percent
        estimate = group.average_voltage_v
        pack_range = reading.pack_voltage_range_mv
        pack_bounds = None
        pack_reference = "Scale unavailable"
        pack_note = reading.voltage_warning or reading.per_battery_issue or "Pack voltage unavailable."
        if volts is not None:
            if pack_range is None:
                pack_note = "The driver did not provide a usable pair of pack design voltage limits."
                if (reading.design_voltage_source == ACPI_DESIGN_VOLTAGE_SOURCE
                        and reading.design_voltage_mv is not None):
                    pack_reference = f"{reading.design_voltage_mv / 1000:g} V nominal"
            else:
                low_mv, high_mv = pack_range
                pack_bounds = (low_mv / 1000, high_mv / 1000)
                pack_note = "Scale based on the driver's pack design voltage limits."
        self.source = reading.source
        self.values = [
            Instrument(f"{charge}%" if charge is not None else "Unavailable", charge,
                       "Reported system charge across installed packs.", (0, 100), "%"),
            Instrument(f"{health.percent:.1f}%" if health.percent is not None else health.label, health.percent,
                       health.uncertainty_reason or "Full-charge capacity divided by design capacity.",
                       (0, 100), "%"),
            Instrument(f"{volts:.2f} V" if volts is not None else "Unavailable", volts,
                       pack_note, pack_bounds, " V", pack_reference),
            Instrument(f"{estimate:.3f} V est." if estimate is not None else "Unavailable", estimate,
                       f"{group.reference_source}. Series count inferred. Individual voltages and imbalance are unknown."
                       if estimate is not None else group.reason, (0, 5), " V"),
            Instrument(f"{temp:.1f} °C" if temp is not None else "Unavailable", temp,
                       "Reported battery temperature on a visual reference scale.", (-50, 150), " °C"),
        ]
        for (label, meter, scale), instrument in zip(self.levels, self.values):
            label.set_text(instrument.label)
            fraction = instrument.fraction
            meter.set_visible(fraction is not None)
            if fraction is not None:
                meter.set_value(fraction)
            scale.set_text(instrument.scale)
            scale.set_visible(bool(instrument.scale))
        self.select(self.index)
