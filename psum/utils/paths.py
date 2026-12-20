# SPDX-License-Identifier: LicenseRef-MITNC-1.0
from __future__ import annotations

import os
from pathlib import Path


def app_data_dir(application: str = "PSUM") -> Path:
    variable = "LOCALAPPDATA" if os.name == "nt" else "XDG_DATA_HOME"
    base = Path(os.environ.get(variable) or Path.home() / ".local" / "share")
    if not base.is_absolute():
        base = Path.home() / ".local" / "share"
    return base / application


def database_path() -> Path:
    return app_data_dir() / "psum.sqlite3"
