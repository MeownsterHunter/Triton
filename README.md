# Triton

A live input and signal monitor for the 2026 Valve Steam Controller and its USB Puck. Check a stick for drift, see which grip senses your hand, or watch the wireless signal as you move away from the receiver.

[Download the latest release](https://github.com/MeownsterHunter/Triton/releases/latest) · [Report a problem](https://github.com/MeownsterHunter/Triton/issues)

![Triton showing both grips active and a minute of simulated Puck signal history](docs/triton.png)

*The screenshot uses simulated input. No controller is needed to launch the app.*

## Install

Download the file for your platform and `SHA256SUMS` from the same release. Both packages are unsigned.

### Arch Linux

Run these commands in the download directory for v0.1.2.

```sh
sha256sum --check --ignore-missing SHA256SUMS
sudo pacman -U ./triton-monitor-0.1.2-1-any.pkg.tar.zst
```

Open **Triton** from your application menu or run `triton-monitor`. The package installs udev rules for the controller and Puck. Reconnect the Puck after installation. Run Triton as your regular desktop user.

### Windows x64

Download `Triton-0.1.2-windows-x86_64.zip`. In PowerShell, compare the following hash with the ZIP entry in `SHA256SUMS`.

```powershell
Get-FileHash .\Triton-0.1.2-windows-x86_64.zip -Algorithm SHA256
```

Choose **Extract All**, open the **Triton** folder and run **Triton.exe**. Keep the `_internal` directory beside the executable. The ZIP includes Python and Qt. Windows may warn about an unknown publisher.

The Puck has been tested with physical hardware on Arch Linux. Windows device support is experimental. Automated Windows tests cover report handling and the packaged app's startup. A physical Windows controller test is still needed.

## Connect and explore

Plug in the Puck and wake a paired controller with the Steam button. The source menu lets you follow the active controller or select a slot. Triton also recognizes the wired USB-C interface. Direct Bluetooth and the original Steam Controller are outside the scope of this release.

Only the selected chart builds a history. Switching charts starts a new trace.

| Key | View | What to look for |
| --- | --- | --- |
| R or 5 | Signal strength | The last minute of Puck readings in dBm. Values closer to zero are stronger. Hover to inspect a sample. |
| 1 | Sticks | Movement and return to center |
| 2 | Triggers | Left and right travel |
| 3 | Trackpad pressure | Raw pressure on each touchpad |
| G or 6 | Grip contact | 0 for neither hand, 1 for left, 2 for right and 3 for both |
| 4 | Gyro | Three axes of rotation, with acceleration in the sensor panel |
| T | Themes | Preview 11 palettes with matching trident artwork in the header and window icon. Select one to save it or press Esc to cancel. |
| F1 | About Triton | View the version, license and notices. You can also click the Triton name in the header. |
| Space | Pause or resume | Freeze or resume the display |

**Docked** requires both a Puck dock signal and at least 4.0 V of input power reported by the selected controller after docking. Allow a few seconds for the next power report. Readings expire after eight seconds. At 100% charge, the test controller reported **Full** with 4.92–4.98 V at the input and stayed **Docked**. Charging current is not required. This indicator cannot measure contact resistance.

**Firmware** shows the build IDs reported by the controller and Puck. Hover over an ID for its UTC build date. A dash means no verified ID is available.

**Motion** can already be streaming for a game or Steam. When needed, Triton requests a temporary stream for the Gyro chart. It releases a stream it started when you switch charts, pause, minimize or exit.

## Troubleshooting

- **No input** — Wake the controller and check the source menu. On Arch, reconnect the USB device after installing the package. On Windows, close other applications that may be using the device and try again.
- **No signal trace** — Wireless signal strength requires the Puck. Check that you selected a wireless slot.
- **Grip stays lit** — Set the controller on a dry surface away from the Puck and cables, then compare the grip readings. Grip contact is a touch state. Use Trackpad pressure to measure pad presses.
- **Gyro stays idle** — Select Gyro with the controller awake. If another program changes motion settings, try leaving and reopening the chart.

For an issue report, include the OS, Triton version, connection type and steps to reproduce. Omit serial numbers and personal device paths.

## Build from source

Run commands from the repository root. On Arch, install `base-devel`, `python`, `pyside6` and `systemd`. The build uses the checked-out files and validates them against the hashes in [PKGBUILD](packaging/arch/PKGBUILD).

```sh
python -m unittest discover -s tests -v
bash packaging/arch/build.sh
```

On Windows with 64-bit Python 3.12, use PowerShell.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r packaging/windows/requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe packaging/windows/build.py
```

Keep the `themes/` folder beside `Triton.py` when running from source. Both builds write to `dist/`. Run `python Triton.py` with the dependencies installed to try the app from source. Add `--smoke-test` to render a frame and exit automatically.

## License

Triton is distributed under [GPL-3.0-only](LICENSE). See [third-party notices](THIRD_PARTY.md) for bundled libraries.

## Trademarks and affiliation

Triton is an independent, open-source project. Valve Corporation does not sponsor, endorse, or support Triton and is not affiliated with the project.

Valve, Steam, and the Steam logo are trademarks or registered trademarks of Valve Corporation. Triton refers to the Steam Controller and Steam Controller Puck to identify compatible hardware. All other trademarks belong to their respective owners.

## Hardware disclaimer

Triton is an unofficial hardware monitoring utility. Sensor readings and diagnostic information are provided for informational purposes only. Use Triton at your own risk.
