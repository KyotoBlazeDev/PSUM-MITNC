# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""GTK line charts for saved battery measurements."""

from math import isfinite

from gi.repository import Gtk


class SeriesChart(Gtk.DrawingArea):
    def __init__(self, title, series, maximum):
        super().__init__()
        self.title = title
        self.series = series
        self.maximum = maximum
        self.set_size_request(-1, 135)
        self.get_accessible().set_name(title)
        self.connect("draw", self.draw_series)

    def draw_series(self, widget, context):
        width, height = widget.get_allocated_width(), widget.get_allocated_height()
        left, right, top, bottom = 55, width - 16, 24, height - 22
        style = widget.get_style_context()
        color = style.get_color(style.get_state())
        ink = (color.red, color.green, color.blue)
        context.set_font_size(11)
        context.set_source_rgb(*ink)
        context.move_to(left, 14)
        context.show_text(self.title)
        for fraction in (0, 0.5, 1):
            y = bottom - fraction * (bottom - top)
            context.set_source_rgba(*ink, 0.25)
            context.move_to(left, y)
            context.line_to(right, y)
            context.stroke()
            context.set_source_rgb(*ink)
            context.move_to(4, y + 4)
            context.show_text(f"{self.maximum * fraction:.6g}")
        context.set_line_width(2)
        previous = None
        for index, (day, value) in enumerate(self.series):
            x = left + index * (right - left) / max(len(self.series) - 1, 1)
            if index in (0, len(self.series) - 1):
                label_x = x - 62 if index > 0 else x
                context.move_to(label_x, height - 5)
                context.show_text(day)
            if value is None or not isfinite(value) or value < 0:
                previous = None
                continue
            y = bottom - value * (bottom - top) / self.maximum
            if previous is not None:
                context.move_to(*previous)
                context.line_to(x, y)
                context.stroke()
            context.arc(x, y, 2, 0, 6.28319)
            context.fill()
            previous = (x, y)
        return False
