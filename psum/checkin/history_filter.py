# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Date filtering shared by saved history views."""

from __future__ import annotations

from datetime import date, datetime


def parse_date_range(start: str, end: str) -> tuple[date | None, date | None]:
    try:
        first = date.fromisoformat(start.strip()) if start.strip() else None
        last = date.fromisoformat(end.strip()) if end.strip() else None
    except ValueError as error:
        raise ValueError("Use YYYY-MM-DD for dates, or leave a date blank.") from error
    if first is not None and last is not None and first > last:
        raise ValueError("From date must be on or before To date.")
    return first, last


def in_date_range(value: datetime, first: date | None, last: date | None) -> bool:
    day = value.astimezone().date()
    return (first is None or day >= first) and (last is None or day <= last)
