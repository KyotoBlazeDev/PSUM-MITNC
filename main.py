# SPDX-License-Identifier: LicenseRef-MITNC-1.0
import sys


if __name__ == "__main__":
    if "--gtk" in sys.argv[1:]:
        from psum.gui.launch import run_gtk
        raise SystemExit(run_gtk())

    from psum.gui.main_window import run
    run()
