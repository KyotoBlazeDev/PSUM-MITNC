# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""CSV records for saved PSUM history."""

from __future__ import annotations

import csv
import io
import json
from typing import Iterable

from psum.battery.lenovo_snapshot import FIELDS, LenovoBatterySnapshot
from .model import BatteryCheckIn, StoredBatteryInspection


CHECKIN_COLUMNS = (
    "evidence_id", "recorded_at", "battery_id", "charge_percent", "state",
    "health_percent", "cycle_count", "note",
)
INSPECTION_COLUMNS = (
    "evidence_id", "checked_at", "profile_id", "result", "physically_inspected",
    "swelling", "leakage", "unusual_odor", "unexpected_warmth",
    "charge_measured", "charge_percent", "voltage_measured", "voltage",
)
SNAPSHOT_COLUMNS = ("capture_id", "psum_queried_at", *FIELDS)


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    result = str(value)
    # Prevent spreadsheet applications from evaluating notes or vendor strings as formulas.
    if result.lstrip().startswith(("=", "+", "-", "@")) and not isinstance(value, (int, float)):
        return "'" + result
    return result


def render_csv(columns: tuple[str, ...], rows: Iterable[tuple[object, ...]]) -> str:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(columns)
    for row in rows:
        writer.writerow(_text(value) for value in row)
    return output.getvalue()


def checkin_rows(records: Iterable[BatteryCheckIn]) -> list[tuple[object, ...]]:
    return [(
        item.evidence_id, item.recorded_at.isoformat(), item.battery_id,
        item.charge_percent, item.state, item.health_percent, item.cycle_count, item.note,
    ) for item in records]


def inspection_rows(records: Iterable[StoredBatteryInspection]) -> list[tuple[object, ...]]:
    return [(
        item.evidence_id, item.checked_at.isoformat(), item.profile_id, item.result,
        item.physically_inspected, item.swelling, item.leakage, item.unusual_odor,
        item.unexpected_warmth, item.charge_measured, item.charge_percent,
        item.voltage_measured, item.voltage,
    ) for item in records]


def snapshot_rows(records: Iterable[LenovoBatterySnapshot]) -> list[tuple[object, ...]]:
    return [(
        item.capture_id, item.captured_at.isoformat(),
        *(item.data.get(field) for field in FIELDS),
    ) for item in records]
