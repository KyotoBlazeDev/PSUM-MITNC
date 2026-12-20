# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""GTK Teletext with a 40-column by 25-row display."""

from textwrap import wrap

from gi.repository import Gdk, GLib, Gtk

from psum.battery.teletext import PAGES, page_lines


class TeletextDialog(Gtk.Dialog):
    def __init__(self, window):
        super().__init__(title="PSUM Teletext", transient_for=window, modal=True)
        self.owner = window
        self.set_default_size(550, 520)
        self.add_button("Close", Gtk.ResponseType.CLOSE)
        body = self.get_content_area()
        toolbar = Gtk.Box(spacing=6, margin=8)
        body.pack_start(toolbar, False, False, 0)
        self.pages = Gtk.ComboBoxText()
        for caption in PAGES:
            self.pages.append_text(caption)
        toolbar.pack_start(self.pages, False, False, 0)
        window.button(toolbar, "Refresh (F5)", window.refresh)
        text = Gtk.TextView(editable=False, cursor_visible=False, monospace=True, left_margin=8, top_margin=8)
        css = Gtk.CssProvider()
        css.load_from_data(b"textview text { color: white; background: black; font-family: Bedstead, Consolas, monospace; }")
        text.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.buffer = text.get_buffer()
        self.buffer.create_tag("header", foreground="#7fffff", background="#000080")
        self.buffer.create_tag("first", foreground="#ffff72")
        colors = ("#ff6868", "#65e584", "#ffd861", "#7aafff")
        for index, color in enumerate(colors):
            self.buffer.create_tag(f"page{index}", foreground=color)
        scroller = Gtk.ScrolledWindow()
        scroller.add(text)
        body.pack_start(scroller, True, True, 0)
        text.connect("button-release-event", self.footer_clicked)
        self.pages.connect("changed", self.render)
        self.pages.set_active(0)
        self.connect("key-press-event", self.on_key)
        self.timer = GLib.timeout_add_seconds(1, self.render)
        self.connect("destroy", lambda *_: GLib.source_remove(self.timer))
        self.show_all()

    def render(self, *_args):
        index = self.pages.get_active()
        page = 100 + index
        lines = [line for message in page_lines(page, self.owner.reading)
                 for line in (wrap(message, 38) or [""])]
        self.buffer.set_text("")
        for line in (f"P{page} PSUM / {self.owner.read_state}",
                     f"ACQUIRED {self.owner.read_time or '--'} / F5 REFRESH"):
            self.buffer.insert_with_tags_by_name(self.buffer.get_end_iter(), line[:40].ljust(40) + "\n", "header")
        self.buffer.insert(self.buffer.get_end_iter(), "\n")
        for row in range(20):
            line = f" {lines[row]}" if row < len(lines) else ""
            if row == 0:
                self.buffer.insert_with_tags_by_name(self.buffer.get_end_iter(), line + "\n", "first")
            else:
                self.buffer.insert(self.buffer.get_end_iter(), line + "\n")
        self.buffer.insert(self.buffer.get_end_iter(), "R/G/Y/B PAGES  ARROWS MOVE  ESC CLOSE\n")
        for number, label in enumerate(("100 STATUS", "101 PACK", "102 HEALTH", "103 MSGS")):
            self.buffer.insert_with_tags_by_name(self.buffer.get_end_iter(), label.ljust(10), f"page{number}")
        return GLib.SOURCE_CONTINUE

    def footer_clicked(self, text, event):
        x, y = text.window_to_buffer_coords(Gtk.TextWindowType.TEXT, int(event.x), int(event.y))
        _, cursor = text.get_iter_at_location(x, y)
        if cursor.get_line() == 24:
            self.pages.set_active(min(3, cursor.get_line_offset() // 10))
            return True
        return False

    def on_key(self, _dialog, event):
        keys = (Gdk.KEY_r, Gdk.KEY_g, Gdk.KEY_y, Gdk.KEY_b)
        if event.keyval in keys:
            self.pages.set_active(keys.index(event.keyval))
        elif event.keyval in (Gdk.KEY_Left, Gdk.KEY_Right):
            step = -1 if event.keyval == Gdk.KEY_Left else 1
            self.pages.set_active((self.pages.get_active() + step) % len(PAGES))
        elif event.keyval == Gdk.KEY_F5:
            self.owner.refresh()
            self.render()
        elif event.keyval == Gdk.KEY_Escape:
            self.response(Gtk.ResponseType.CLOSE)
        else:
            return False
        return True
