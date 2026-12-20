# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Load optional GUI dependencies only when selected."""

import sys


def run_gtk(*, pmi: bool = False) -> int:
    if not sys.platform.startswith("linux"):
        print("The GTK frontend requires Linux.", file=sys.stderr)
        return 2
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
    except (ImportError, ValueError) as error:
        print(f"GTK 3 and PyGObject are required for --gtk ({error}).", file=sys.stderr)
        return 2
    if pmi:
        try:
            gi.require_foreign("cairo")
        except ImportError as error:
            print(f"The PSUM-PMI chart requires PyGObject's Cairo bindings ({error}).", file=sys.stderr)
            return 2

    from .gtk_window import run
    return run(pmi=pmi)
