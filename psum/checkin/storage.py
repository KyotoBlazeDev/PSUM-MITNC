# SPDX-License-Identifier: LicenseRef-MITNC-1.0
from __future__ import annotations

import sqlite3
import json
from contextlib import closing
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from .model import BatteryCheckIn, BatteryLifecycle, StoredBatteryInspection
from psum.battery.lenovo_snapshot import LenovoBatterySnapshot
from .validation import validate_checkin, validate_stored_inspection


class CheckInStorage:
    def __init__(self, database: Path) -> None:
        self.database = database
        database.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with closing(self._connect()) as connection:
            with connection:
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS checkins (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        recorded_at TEXT NOT NULL,
                        battery_id TEXT NOT NULL,
                        charge_percent INTEGER,
                        state TEXT NOT NULL,
                        health_percent REAL,
                        cycle_count INTEGER,
                        note TEXT NOT NULL DEFAULT ''
                    )"""
                )
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS battery_profile_state (
                        profile_id TEXT PRIMARY KEY,
                        lifecycle_state TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )"""
                )
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
                )
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS stored_battery_inspections (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        profile_id TEXT NOT NULL,
                        checked_at TEXT NOT NULL,
                        physically_inspected INTEGER NOT NULL,
                        swelling INTEGER,
                        leakage INTEGER,
                        unusual_odor INTEGER,
                        unexpected_warmth INTEGER,
                        charge_measured INTEGER NOT NULL,
                        voltage_measured INTEGER NOT NULL,
                        charge_percent INTEGER,
                        voltage REAL
                    )"""
                )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_stored_inspection_profile_time "
                    "ON stored_battery_inspections(profile_id, checked_at DESC)"
                )
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS lenovo_battery_snapshots (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        capture_id TEXT NOT NULL,
                        captured_at TEXT NOT NULL,
                        battery_id TEXT,
                        barcode TEXT,
                        data_json TEXT NOT NULL
                    )"""
                )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_lenovo_snapshot_time "
                    "ON lenovo_battery_snapshots(captured_at DESC, id DESC)"
                )
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS lenovo_battery_snapshot_revisions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        original_id INTEGER NOT NULL,
                        capture_id TEXT NOT NULL,
                        captured_at TEXT NOT NULL,
                        battery_id TEXT,
                        barcode TEXT,
                        data_json TEXT NOT NULL,
                        archived_at TEXT NOT NULL
                    )"""
                )
                snapshot_columns = {
                    row["name"] for row in connection.execute(
                        "PRAGMA table_info(lenovo_battery_snapshots)"
                    )
                }
                if "snapshot_day" not in snapshot_columns:
                    connection.execute(
                        "ALTER TABLE lenovo_battery_snapshots ADD COLUMN snapshot_day TEXT"
                    )
                if "identity_key" not in snapshot_columns:
                    connection.execute(
                        "ALTER TABLE lenovo_battery_snapshots ADD COLUMN identity_key TEXT"
                    )
                # Keep the newest same-day reading visible; preserve older captures
                # in the revision table before enforcing one row per battery/day.
                seen: set[tuple[str, str]] = set()
                saved = connection.execute(
                    """SELECT id, capture_id, captured_at, battery_id, barcode, data_json
                       FROM lenovo_battery_snapshots
                       ORDER BY captured_at DESC, id DESC"""
                ).fetchall()
                for row in saved:
                    day = row["captured_at"][:10]
                    identity = _snapshot_identity(
                        row["barcode"], row["battery_id"], f"unknown:{row['id']}"
                    )
                    if (day, identity) in seen:
                        self._archive_lenovo_snapshot(connection, row)
                        connection.execute(
                            "DELETE FROM lenovo_battery_snapshots WHERE id = ?", (row["id"],)
                        )
                    else:
                        seen.add((day, identity))
                        connection.execute(
                            """UPDATE lenovo_battery_snapshots
                               SET snapshot_day = ?, identity_key = ? WHERE id = ?""",
                            (day, identity, row["id"]),
                        )
                connection.execute(
                    """CREATE UNIQUE INDEX IF NOT EXISTS idx_lenovo_snapshot_day_identity
                       ON lenovo_battery_snapshots(snapshot_day, identity_key)"""
                )
                for table in ("checkins", "stored_battery_inspections"):
                    columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
                    if "evidence_id" not in columns:
                        connection.execute(f"ALTER TABLE {table} ADD COLUMN evidence_id TEXT")
                    missing = connection.execute(
                        f"SELECT id FROM {table} WHERE evidence_id IS NULL OR evidence_id = ''"
                    ).fetchall()
                    for row in missing:
                        connection.execute(
                            f"UPDATE {table} SET evidence_id = ? WHERE id = ?",
                            (str(uuid4()), row["id"]),
                        )
                    connection.execute(
                        f"CREATE UNIQUE INDEX IF NOT EXISTS idx_{table}_evidence_id "
                        f"ON {table}(evidence_id)"
                    )

    def get_setting(self, key: str) -> str | None:
        with closing(self._connect()) as connection:
            row = connection.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_setting(self, key: str, value: str) -> None:
        self.set_settings({key: value})

    def set_settings(self, values: dict[str, str]) -> None:
        """Commit a group of preferences together."""
        with closing(self._connect()) as connection:
            with connection:
                connection.executemany(
                    "INSERT INTO app_settings(key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value", values.items()
                )

    def known_profile_ids(self) -> tuple[str, ...]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT profile_id FROM battery_profile_state "
                "UNION SELECT profile_id FROM stored_battery_inspections "
                "ORDER BY profile_id COLLATE NOCASE"
            ).fetchall()
        return tuple(row["profile_id"] for row in rows)

    def add(self, checkin: BatteryCheckIn) -> int:
        errors = validate_checkin(checkin)
        if errors:
            raise ValueError(" ".join(errors))
        with closing(self._connect()) as connection:
            with connection:
                cursor = connection.execute(
                    """INSERT INTO checkins
                       (recorded_at, battery_id, charge_percent, state, health_percent, cycle_count, note, evidence_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (checkin.recorded_at.isoformat(), checkin.battery_id, checkin.charge_percent,
                     checkin.state, checkin.health_percent, checkin.cycle_count, checkin.note.strip(),
                     checkin.evidence_id or str(uuid4())),
                )
                return int(cursor.lastrowid)

    def add_lenovo_snapshot_batch(
        self, rows: list[dict[str, object]], captured_at: datetime
    ) -> int:
        """Keep the latest launch capture for each battery on each local day."""
        if not rows:
            return 0
        capture_id = str(uuid4())
        day = captured_at.date().isoformat()
        with closing(self._connect()) as connection:
            with connection:
                for index, row in enumerate(rows):
                    battery_id = str(row.get("BatteryID") or "")
                    barcode = str(row.get("BarCode") or "")
                    identity = _snapshot_identity(barcode, battery_id, f"unknown:{index}")
                    previous = connection.execute(
                        """SELECT id, capture_id, captured_at, battery_id, barcode, data_json
                           FROM lenovo_battery_snapshots
                           WHERE snapshot_day = ? AND identity_key = ?""",
                        (day, identity),
                    ).fetchone()
                    if previous is not None:
                        self._archive_lenovo_snapshot(connection, previous)
                        connection.execute(
                            """UPDATE lenovo_battery_snapshots
                               SET capture_id = ?, captured_at = ?, battery_id = ?, barcode = ?,
                                   data_json = ? WHERE id = ?""",
                            (capture_id, captured_at.isoformat(), battery_id, barcode,
                             json.dumps(row, ensure_ascii=False), previous["id"]),
                        )
                    else:
                        connection.execute(
                            """INSERT INTO lenovo_battery_snapshots
                               (capture_id, captured_at, battery_id, barcode, data_json,
                                snapshot_day, identity_key)
                               VALUES (?, ?, ?, ?, ?, ?, ?)""",
                            (capture_id, captured_at.isoformat(), battery_id, barcode,
                             json.dumps(row, ensure_ascii=False), day, identity),
                        )
        return len(rows)

    @staticmethod
    def _archive_lenovo_snapshot(connection: sqlite3.Connection, row: sqlite3.Row) -> None:
        connection.execute(
            """INSERT INTO lenovo_battery_snapshot_revisions
               (original_id, capture_id, captured_at, battery_id, barcode, data_json, archived_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (row["id"], row["capture_id"], row["captured_at"], row["battery_id"],
             row["barcode"], row["data_json"], datetime.now().astimezone().isoformat()),
        )

    def recent_lenovo_snapshots(self, limit: int = 100) -> list[LenovoBatterySnapshot]:
        if limit < 1:
            return []
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """SELECT id, capture_id, captured_at, data_json
                   FROM lenovo_battery_snapshots
                   ORDER BY captured_at DESC, id DESC LIMIT ?""", (limit,)
            ).fetchall()
        return [
            LenovoBatterySnapshot(
                id=int(row["id"]), capture_id=row["capture_id"],
                captured_at=datetime.fromisoformat(row["captured_at"]),
                data=json.loads(row["data_json"]),
            )
            for row in rows
        ]

    def recent(self, limit: int = 100) -> list[BatteryCheckIn]:
        if limit < 1:
            return []
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT * FROM checkins ORDER BY recorded_at DESC, id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            BatteryCheckIn(
                id=row["id"],
                recorded_at=datetime.fromisoformat(row["recorded_at"]),
                battery_id=row["battery_id"],
                charge_percent=row["charge_percent"],
                state=row["state"],
                health_percent=row["health_percent"],
                cycle_count=row["cycle_count"],
                note=row["note"],
                evidence_id=row["evidence_id"],
            )
            for row in rows
        ]

    def delete(self, checkin_id: int) -> bool:
        """Remove one check-in by its database ID; report whether it existed."""
        with closing(self._connect()) as connection:
            with connection:
                cursor = connection.execute("DELETE FROM checkins WHERE id = ?", (checkin_id,))
                return cursor.rowcount > 0

    def add_stored_inspection(self, inspection: StoredBatteryInspection) -> int:
        errors = validate_stored_inspection(inspection)
        if errors:
            raise ValueError(" ".join(errors))
        with closing(self._connect()) as connection:
            with connection:
                cursor = connection.execute(
                    """INSERT INTO stored_battery_inspections
                       (profile_id, checked_at, physically_inspected, swelling, leakage,
                        unusual_odor, unexpected_warmth, charge_measured, voltage_measured,
                        charge_percent, voltage, evidence_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (inspection.profile_id, inspection.checked_at.isoformat(),
                     int(inspection.physically_inspected), _db_bool(inspection.swelling),
                     _db_bool(inspection.leakage), _db_bool(inspection.unusual_odor),
                     _db_bool(inspection.unexpected_warmth), int(inspection.charge_measured),
                     int(inspection.voltage_measured), inspection.charge_percent, inspection.voltage,
                     inspection.evidence_id or str(uuid4())),
                )
                if inspection.result == "STOP CHECK":
                    self._set_lifecycle_on_connection(
                        connection, inspection.profile_id,
                        BatteryLifecycle.ATTENTION_REQUIRED, inspection.checked_at,
                    )
                elif inspection.physically_inspected:
                    existing = connection.execute(
                        "SELECT lifecycle_state FROM battery_profile_state WHERE profile_id = ?",
                        (inspection.profile_id,),
                    ).fetchone()
                    if existing is None:
                        self._set_lifecycle_on_connection(
                            connection, inspection.profile_id, BatteryLifecycle.STORED,
                            inspection.checked_at,
                        )
                return int(cursor.lastrowid)

    def stored_inspections(self, profile_id: str, limit: int = 100) -> list[StoredBatteryInspection]:
        if limit < 1:
            return []
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """SELECT * FROM stored_battery_inspections
                   WHERE profile_id = ? ORDER BY checked_at DESC, id DESC LIMIT ?""",
                (profile_id, limit),
            ).fetchall()
        return [_inspection_from_row(row) for row in rows]

    def latest_stored_inspection(self, profile_id: str) -> StoredBatteryInspection | None:
        values = self.stored_inspections(profile_id, 1)
        return values[0] if values else None

    def set_lifecycle(self, profile_id: str, lifecycle: BatteryLifecycle) -> None:
        if not profile_id.strip():
            raise ValueError("Battery profile is required.")
        with closing(self._connect()) as connection:
            with connection:
                self._set_lifecycle_on_connection(
                    connection, profile_id, lifecycle, datetime.now().astimezone()
                )

    def get_lifecycle(
        self, profile_id: str, default: BatteryLifecycle
    ) -> BatteryLifecycle:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT lifecycle_state FROM battery_profile_state WHERE profile_id = ?",
                (profile_id,),
            ).fetchone()
        if row is None:
            return default
        try:
            return BatteryLifecycle(row["lifecycle_state"])
        except ValueError:
            return default

    @staticmethod
    def _set_lifecycle_on_connection(
        connection: sqlite3.Connection,
        profile_id: str,
        lifecycle: BatteryLifecycle,
        updated_at: datetime,
    ) -> None:
        connection.execute(
            """INSERT INTO battery_profile_state(profile_id, lifecycle_state, updated_at)
               VALUES (?, ?, ?)
               ON CONFLICT(profile_id) DO UPDATE SET
                 lifecycle_state = excluded.lifecycle_state,
                 updated_at = excluded.updated_at""",
            (profile_id, lifecycle.value, updated_at.isoformat()),
        )


def _db_bool(value: bool | None) -> int | None:
    return None if value is None else int(value)


def _snapshot_identity(barcode: object, battery_id: object, fallback: str) -> str:
    code = str(barcode or "").strip()
    if code:
        return f"barcode:{code.casefold()}"
    slot = str(battery_id or "").strip()
    return f"battery-id:{slot.casefold()}" if slot else fallback


def _inspection_from_row(row: sqlite3.Row) -> StoredBatteryInspection:
    def optional_bool(name: str) -> bool | None:
        return None if row[name] is None else bool(row[name])

    return StoredBatteryInspection(
        id=row["id"], profile_id=row["profile_id"],
        checked_at=datetime.fromisoformat(row["checked_at"]), evidence_id=row["evidence_id"],
        physically_inspected=bool(row["physically_inspected"]),
        swelling=optional_bool("swelling"), leakage=optional_bool("leakage"),
        unusual_odor=optional_bool("unusual_odor"),
        unexpected_warmth=optional_bool("unexpected_warmth"),
        charge_measured=bool(row["charge_measured"]),
        voltage_measured=bool(row["voltage_measured"]),
        charge_percent=row["charge_percent"], voltage=row["voltage"],
    )
