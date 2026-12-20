# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Consistent SQLite backup and guarded restore."""

from __future__ import annotations

import sqlite3
import os
from contextlib import closing
from datetime import datetime
from pathlib import Path
from urllib.parse import quote


REQUIRED_COLUMNS = {
    "checkins": {"id", "recorded_at", "battery_id", "charge_percent", "state",
                 "health_percent", "cycle_count", "note"},
    "battery_profile_state": {"profile_id", "lifecycle_state", "updated_at"},
    "stored_battery_inspections": {"id", "profile_id", "checked_at", "physically_inspected",
                                   "swelling", "leakage", "unusual_odor", "unexpected_warmth",
                                   "charge_measured", "voltage_measured", "charge_percent", "voltage"},
    "lenovo_battery_snapshots": {"id", "capture_id", "captured_at", "battery_id",
                                  "barcode", "data_json"},
}


def _validate(connection: sqlite3.Connection) -> None:
    if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
        raise ValueError("The SQLite database failed its integrity check.")
    tables = {row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    )}
    if not REQUIRED_COLUMNS.keys() <= tables:
        raise ValueError("This is not a compatible PSUM database backup.")
    for table, required in REQUIRED_COLUMNS.items():
        columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        if not required <= columns:
            raise ValueError(f"The backup has an incompatible {table} table.")


def backup_database(source: Path, destination: Path) -> None:
    if source.resolve() == destination.resolve():
        raise ValueError("Choose a destination different from the active database.")
    if destination.exists():
        raise FileExistsError(destination)
    try:
        with closing(sqlite3.connect(source)) as original:
            _validate(original)
            with closing(sqlite3.connect(destination)) as copy:
                original.backup(copy)
                _validate(copy)
    except Exception:
        destination.unlink(missing_ok=True)
        raise


def restore_database(active: Path, selected: Path) -> Path:
    if active.resolve() == selected.resolve():
        raise ValueError("Select a backup file, not the active database.")
    if not selected.is_file():
        raise FileNotFoundError(selected)
    selected_uri = f"file:{quote(selected.resolve().as_posix(), safe='/:')}?mode=ro"
    with closing(sqlite3.connect(selected_uri, uri=True)) as incoming:
        _validate(incoming)
        safety = active.with_name(
            f"{active.stem}-before-restore-{datetime.now().strftime('%Y%m%d-%H%M%S%f')}.sqlite3"
        )
        backup_database(active, safety)
        staged = active.with_name(f"{safety.stem}-staging.sqlite3")
        try:
            with closing(sqlite3.connect(staged)) as target:
                incoming.backup(target)
                _validate(target)
            os.replace(staged, active)
        finally:
            staged.unlink(missing_ok=True)
    return safety
