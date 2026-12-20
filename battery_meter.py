# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Drawable Lenovo Vantage-style battery meter. Python 3, standard library only.
Run: python battery_meter.py
Export: python battery_meter.py --svg battery_meter.svg
Raw telemetry: python battery_meter.py --unit mWh --current 30080 --full 39960 --design 39960
"""
import argparse
import html
import math
from pathlib import Path

CURRENT_COLOR = '#059669'
FULL_COLOR = '#34D399'
DESIGN_COLOR = '#CBD5E1'
BACKGROUND = '#242424'
TEXT = '#D4D4D8'

# Recovered Vantage src/utils/batteryCapacity.ts and progress-bar color maps.
STATUS_COLORS = {
    'Good': (CURRENT_COLOR, FULL_COLOR),
    'Fair': ('#EA580C', '#FB923C'),
    'Poor': ('#DC2626', '#F87171'),
    'Critical': ('#DC2626', '#F87171'),
}


def capacity_status(full, design):
    """Capacity-based status only; hardware faults require separate telemetry."""
    proportions(0, full, design)
    health = full / design * 100
    return ('Good' if health >= 80 else 'Fair' if health >= 40
            else 'Poor' if health >= 20 else 'Critical')


def palette(full, design):
    return STATUS_COLORS[capacity_status(full, design)]


def proportions(current, full, design):
    if not all(math.isfinite(v) for v in (current, full, design)):
        raise ValueError('Capacities must be finite numbers.')
    if design <= 0 or full <= 0 or current < 0:
        raise ValueError('Design and full capacity must be positive; current charge cannot be negative.')
    if current > full:
        raise ValueError('Current charge cannot exceed full capacity.')
    # Include over-design full capacity without hiding its excess.
    scale = max(design, full)
    return current / scale, full / scale, design / scale


def svg(current=30.08, full=39.96, design=39.96):
    current_ratio, full_ratio, design_ratio = proportions(current, full, design)
    current_color, full_color = palette(full, design)
    width = 530
    labels = [('Current charge', current, current_color),
              ('Full charge capacity', full, full_color),
              ('Original design capacity', design, DESIGN_COLOR)]
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="610" height="300" viewBox="0 0 610 300">',
             f'<rect x="10" y="8" width="590" height="284" rx="8" fill="{BACKGROUND}"/>',
             f'<text x="40" y="60" fill="{TEXT}" font-family="Segoe UI, sans-serif" font-size="20" font-weight="bold">Battery health</text>',
             '<defs><clipPath id="meter"><rect x="40" y="102" width="530" height="12" rx="6"/></clipPath></defs>',
             '<g clip-path="url(#meter)">',
             '<rect x="40" y="102" width="530" height="12" fill="#404040"/>']
    for ratio, color in [(design_ratio, DESIGN_COLOR), (full_ratio, full_color), (current_ratio, current_color)]:
        parts.append(f'<rect x="40" y="102" width="{width * ratio:.3f}" height="12" fill="{color}"/>')
    parts.append('</g>')
    parts.append(f'<text x="570" y="60" text-anchor="end" fill="{full_color}" font-family="Segoe UI, sans-serif" font-size="14">Capacity: {capacity_status(full, design)}</text>')
    for i, (label, value, color) in enumerate(labels):
        y = 158 + i * 35
        parts.extend([f'<circle cx="104" cy="{y-5}" r="7" fill="{color}"/>',
                      f'<text x="122" y="{y}" fill="{TEXT}" font-family="Segoe UI, sans-serif" font-size="14">{html.escape(label)}: {value:.2f} Wh</text>'])
    parts.append(f'<text x="40" y="275" fill="{TEXT}" font-family="Segoe UI, sans-serif" font-size="13">Charge: {current/full*100:.1f}% · Health: {full/design*100:.1f}%</text></svg>')
    return '\n'.join(parts)


def launch(current, full, design):
    import tkinter as tk
    from tkinter import filedialog, messagebox
    root = tk.Tk()
    root.title('Battery meter — Vantage style')
    root.configure(bg='#121212')
    root.minsize(700, 415)
    canvas = tk.Canvas(root, bg='#121212', height=300, highlightthickness=0)
    canvas.pack(fill='both', expand=True)
    controls = tk.Frame(root, bg='#121212')
    controls.pack(fill='x', padx=20, pady=(4, 15))
    values = [tk.StringVar(value=f'{v:.2f}') for v in (current, full, design)]
    for col, (label, value) in enumerate(zip(('Current Wh', 'Full Wh', 'Design Wh'), values)):
        tk.Label(controls, text=label, bg='#121212', fg=TEXT).grid(row=0, column=col, padx=5)
        tk.Entry(controls, textvariable=value, width=14).grid(row=1, column=col, padx=5, pady=6)

    def read():
        numbers = tuple(float(v.get()) for v in values)
        proportions(*numbers)
        return numbers

    def draw(event=None):
        try:
            now, capacity, original = read()
        except ValueError as error:
            if event is None:
                messagebox.showerror('Invalid capacity', str(error))
            return
        canvas.delete('all')
        w = max(canvas.winfo_width(), 610)
        h = max(canvas.winfo_height(), 300)
        canvas.create_rectangle(10, 8, w-10, h-8, fill=BACKGROUND, outline=BACKGROUND)
        canvas.create_text(40, 52, text='Battery health', fill=TEXT, font=('Segoe UI', 16, 'bold'), anchor='w')
        current_color, full_color = palette(capacity, original)
        canvas.create_text(w-40, 52, text=f'Capacity: {capacity_status(capacity, original)}', fill=full_color, font=('Segoe UI', 11), anchor='e')
        left, right, y, bar_h = 40, w-40, 110, 12
        bar_w = right-left
        # Draw a clipped capsule for each layer, including very small charges.
        # Sampling the circular ends preserves a common left edge and exact widths.
        def segment(length, color):
            if length <= 0:
                return
            radius = bar_h / 2
            points = []
            for step in range(65):
                x = length * step / 64
                if x < radius:
                    half = math.sqrt(max(0, radius**2 - (x-radius)**2))
                elif x > bar_w-radius:
                    half = math.sqrt(max(0, radius**2 - (x-(bar_w-radius))**2))
                else:
                    half = radius
                points.append((left+x, y-half, y+half))
            coords = [v for x, top, bottom in points for v in (x, top)]
            coords += [v for x, top, bottom in reversed(points) for v in (x, bottom)]
            canvas.create_polygon(*coords, fill=color, outline='')

        segment(bar_w, '#404040')
        ratios = proportions(now, capacity, original)
        for ratio, color in [(ratios[2], DESIGN_COLOR), (ratios[1], full_color), (ratios[0], current_color)]:
            segment(bar_w * ratio, color)
        for i, (label, val, color) in enumerate([('Current charge', now, current_color), ('Full charge capacity', capacity, full_color), ('Original design capacity', original, DESIGN_COLOR)]):
            cy = 157+i*35
            canvas.create_oval(98, cy-7, 112, cy+7, fill=color, outline=color)
            canvas.create_text(126, cy, text=f'{label}:  {val:.2f} Wh', fill=TEXT, font=('Segoe UI', 11), anchor='w')
        canvas.create_text(40, h-28, text=f'Charge: {now/capacity*100:.1f}%   •   Health: {capacity/original*100:.1f}%', fill=TEXT, font=('Segoe UI', 10), anchor='w')

    def export():
        try:
            numbers = read()
        except ValueError as error:
            messagebox.showerror('Invalid capacity', str(error))
            return
        filename = filedialog.asksaveasfilename(defaultextension='.svg', filetypes=[('SVG image', '*.svg')])
        if filename:
            Path(filename).write_text(svg(*numbers), encoding='utf-8')

    tk.Button(controls, text='Draw meter', command=draw).grid(row=1, column=3, padx=10)
    tk.Button(controls, text='Export SVG', command=export).grid(row=1, column=4, padx=5)
    root.bind('<Return>', lambda event: draw())
    canvas.bind('<Configure>', draw)
    root.mainloop()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Draw a Vantage-style battery meter with separate charge and capacity layers.')
    parser.add_argument('--current', type=float, default=30.08)
    parser.add_argument('--full', type=float, default=39.96)
    parser.add_argument('--design', type=float, default=39.96)
    parser.add_argument('--unit', choices=('Wh', 'mWh'), default='Wh',
                        help='Unit of input capacities; display and export always use Wh.')
    parser.add_argument('--svg', type=Path, help='Export an SVG without opening a window.')
    args = parser.parse_args()
    if args.unit == 'mWh':
        args.current /= 1000
        args.full /= 1000
        args.design /= 1000
    try:
        proportions(args.current, args.full, args.design)
    except ValueError as error:
        parser.error(str(error))
    if args.svg:
        args.svg.write_text(svg(args.current, args.full, args.design), encoding='utf-8')
    else:
        launch(args.current, args.full, args.design)

