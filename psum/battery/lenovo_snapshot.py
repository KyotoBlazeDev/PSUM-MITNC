# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Read Lenovo's optional battery WMI class as a timestamped snapshot source."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from datetime import datetime
from typing import Callable


FIELDS = (
    "Adapter", "BarCode", "BatteryHealth", "BatteryID", "ChargeCompletionTime",
    "Condition", "CycleCount", "DesignCapacity", "DesignVoltage",
    "DeviceChemistry", "FirmwareVersion", "FirstUseDate", "FRUPartNumber",
    "FullChargeCapacity", "ManufactureDate", "Manufacturer", "RemainingCapacity",
    "RemainingPercentage", "RemainingTime", "Status", "Temperature", "Voltage",
    "Wattage",
)
QUERY = (
    "$ErrorActionPreference = 'Stop'; "
    "Get-CimInstance -Namespace 'root/Lenovo' -ClassName 'Lenovo_Battery' "
    "-ErrorAction Stop | Select-Object -Property " + ",".join(FIELDS)
    + " | ConvertTo-Json -Compress -Depth 4"
)


@dataclass(frozen=True, slots=True)
class LenovoBatterySnapshot:
    id: int
    capture_id: str
    captured_at: datetime
    data: dict[str, object]


def _run_query(script: str) -> str:
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=15, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Lenovo_Battery query timed out") from error
    except OSError as error:
        raise RuntimeError(f"Unable to start PowerShell: {error}") from error
    if result.returncode:
        detail = result.stderr.strip()
        if "0x80041003" in detail or "Access denied" in detail:
            raise RuntimeError("Access denied to root/Lenovo Lenovo_Battery")
        raise RuntimeError(detail.splitlines()[0] if detail else "Lenovo_Battery query failed")
    return result.stdout.strip()


class LenovoBatteryProvider:
    def __init__(self, command_runner: Callable[[str], str] = _run_query) -> None:
        self._command_runner = command_runner

    def read(self) -> list[dict[str, object]]:
        raw = self._command_runner(QUERY)
        if not raw:
            return []
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError as error:
            raise RuntimeError("Lenovo_Battery returned invalid JSON") from error
        rows = decoded if isinstance(decoded, list) else [decoded]
        if not all(isinstance(row, dict) for row in rows):
            raise RuntimeError("Lenovo_Battery returned an unexpected response")
        return [{field: row.get(field) for field in FIELDS} for row in rows]
