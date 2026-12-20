# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Shared power monitoring and persistence for the PSUM-PMI frontends."""

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys

from psum.battery.charging_state import charging_state
from psum.battery.linux import LinuxBatteryProvider
from psum.utils.paths import app_data_dir

LINUX = sys.platform.startswith("linux")
POWER_SOURCE = "Linux power_supply" if LINUX else "Windows system power"
LEGACY_ROOT = Path(__file__).resolve().parents[1] / "pmi-theme-update" / "PSUM-PMI"
ROOT = app_data_dir("PSUM-PMI") if LINUX else LEGACY_ROOT
SETTINGS = ROOT / "Settings" / "settings.json"
HISTORY = ROOT / "data" / "timeline.json"


def load_local_data(path, default):
    if LINUX and not path.exists():
        return read_json(LEGACY_ROOT / path.relative_to(ROOT), default)
    return read_json(path, default)
CALIBRATION_GUIDANCE = (
    "Follow the battery calibration instructions for your exact laptop or battery model. "
    "If the manufacturer supplies a gauge reset utility, follow its instructions. "
    "Keep PSUM-PMI open to observe charge and power state and review the Timeline afterward.\n\n"
    "Calibration adjusts the charge estimate. PSUM-PMI observes readings and leaves charging controls to the device."
)
CHEMISTRY = {1: "Other", 2: "Unknown", 3: "Lead acid", 4: "Nickel cadmium",
             5: "Nickel metal hydride", 6: "Lithium ion", 7: "Zinc air", 8: "Lithium polymer"}


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
    temporary.replace(path)


def decode_status(ac, flags, percent, seconds, saver=0):
    present = None if flags == 255 else not bool(flags & 128)
    level = percent if 0 <= percent <= 100 and present is not False else None
    source = {0: "DC · Battery", 1: "AC · Plugged in"}.get(ac, "Unknown")
    if present is False:
        state = "No battery"
    elif flags == 255:
        state = "Unknown"
    elif flags & 8:
        state = "Charging"
    elif flags & 4:
        state = "Critical"
    elif flags & 2:
        state = "Low"
    elif ac == 1:
        state = "AC power"
    elif ac == 0:
        state = "Discharging"
    else:
        state = "Unknown"
    return dict(source=source, state=state, percent=level,
                seconds=None if seconds == 0xFFFFFFFF or present is False else seconds,
                saver=bool(saver), present=present)


def linux_power_status(reading):
    return {
        "source": {True: "AC · Plugged in", False: "DC · Battery"}.get(reading.ac_connected, "Unknown"),
        "state": charging_state(reading).value,
        "percent": reading.charge_percent,
        "seconds": reading.estimated_runtime_min * 60 if reading.estimated_runtime_min is not None else None,
        "saver": reading.battery_saver,
        "present": reading.battery_present,
    }


def power_status():
    if LINUX:
        return linux_power_status(LinuxBatteryProvider().read())
    if os.name != "nt":
        raise OSError("Live monitoring requires Windows.")
    class Status(ctypes.Structure):
        _fields_ = [("ac", wintypes.BYTE), ("flags", wintypes.BYTE),
                    ("percent", wintypes.BYTE), ("saver", wintypes.BYTE),
                    ("seconds", wintypes.DWORD), ("full", wintypes.DWORD)]
    status = Status()
    api = ctypes.WinDLL("kernel32", use_last_error=True).GetSystemPowerStatus
    api.argtypes = [ctypes.POINTER(Status)]
    api.restype = wintypes.BOOL
    if not api(ctypes.byref(status)):
        raise ctypes.WinError(ctypes.get_last_error())
    return decode_status(status.ac, status.flags, status.percent, status.seconds, status.saver)


def battery_list():
    if LINUX:
        return [
            {
                "Name": pack.name,
                "DeviceID": pack.device_id,
                "Chemistry": pack.chemistry,
                "EstimatedChargeRemaining": pack.charge_percent,
                "DesignCapacity": pack.design_capacity_mwh,
                "FullChargeCapacity": pack.full_charge_capacity_mwh,
                "DesignVoltage": pack.design_voltage_mv,
                "Status": pack.status,
            }
            for pack in LinuxBatteryProvider().batteries()
        ]
    if os.name != "nt":
        raise OSError("Battery inventory requires Windows.")
    command = ("$ErrorActionPreference='Stop'; [Console]::OutputEncoding = "
               "[System.Text.Encoding]::UTF8; @(Get-CimInstance Win32_Battery | "
               "Select-Object Name,DeviceID,Chemistry,EstimatedChargeRemaining,"
               "DesignCapacity,FullChargeCapacity,DesignVoltage,Status) | ConvertTo-Json -Compress")
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                            capture_output=True, encoding="utf-8-sig", errors="replace", timeout=20,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise OSError(result.stderr.strip() or "Windows battery inventory is unavailable.")
    data = json.loads(result.stdout.strip() or "[]")
    return data if isinstance(data, list) else [data]


def chemistry_label(value):
    if isinstance(value, str) and value:
        return value
    return CHEMISTRY.get(value, "Other / unreported")


def capacity(value, unit="mWh"):
    return f"{value:,} {unit}" if isinstance(value, (float, int)) and value > 0 else "Not reported"
