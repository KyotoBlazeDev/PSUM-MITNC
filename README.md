<!-- SPDX-License-Identifier: LicenseRef-MITNC-1.0 -->

# PSUM-MITNC

[![License: MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-red.svg)](LICENSE)

> [!WARNING]
> PSUM-MITNC is an experimental member of the PSUM series. The project will receive no further development.

PSUM-MITNC includes the Python core and desktop interfaces from PSUMCI Linux for battery telemetry and diagnostics, SQLite check-in storage, and record exports.

## Run the desktop app

Use Python 3.11 or newer in a graphical Linux session. From the project root, run `python3 main.py` for the Tk interface or `python3 main.py --gtk` for GTK 3.

On Debian or Ubuntu, Tk is available in `python3-tk`. For GTK, install `python3-gi` and `gir1.2-gtk-3.0`. Install `python3-gi-cairo` for GTK charts and use the system Python if your virtual environment cannot import `gi`.

Run `python3 pmi-theme-update/main.py` for the PSUM-PMI companion, with `--gtk` for its GTK interface. Run `python3 battery_meter.py` for the standalone Tk battery meter.

The desktop app retains the PSUMCI Linux data paths. On Linux, check-ins and preferences are stored in `$XDG_DATA_HOME/PSUM/psum.sqlite3`, with `~/.local/share` as the default data directory. PSUM-PMI stores its settings and timeline under `PSUM-PMI` in the same data directory.

## Run a telemetry read

The core uses the Python standard library. From the project root, run this in Python.

```python
from psum.battery.linux import LinuxBatteryProvider

reading = LinuxBatteryProvider().read()
print(reading)
```

The Linux provider reads the kernel power supply interface at `/sys/class/power_supply`. Available fields depend on the hardware and kernel driver.

## License

This project uses [MITNC-1.0](LICENSE). Its SPDX identifier is `LicenseRef-MITNC-1.0`.

### License Notes

MITNC-1.0 is a source-available license without Open Source Initiative (OSI) approval. Section 2 excludes Anthropic, PBC and the other parties defined in that section from the license grant. It also expressly reserves text and data mining rights against those parties. See the [project LICENSE](LICENSE) and [The Shop’s original MITNC-1.0 license](https://github.com/the-shop/mitnc/blob/main/LICENSE).
