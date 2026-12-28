# Triton

Triton shows live input, battery status and wireless signal strength for the 2026 Steam Controller. It works over USB-C or through the Puck. Direct Bluetooth and the original Steam Controller aren't supported.

[Download for Arch Linux or Windows](https://github.com/MeownsterHunter/Triton/releases/latest) · [Report a bug](https://github.com/MeownsterHunter/Triton/issues)

![Triton showing both grips in contact and a minute of Puck signal history](docs/triton.png)

*The screenshot uses simulated input.*

## Install

Download your package and `SHA256SUMS` from the [same release](https://github.com/MeownsterHunter/Triton/releases/latest). Both packages are unsigned. Run the commands below in your download folder.

### Arch Linux

```sh
sha256sum --check --ignore-missing SHA256SUMS &&
  sudo pacman -U ./triton-monitor-0.1.3-1-any.pkg.tar.zst
```

Reconnect the Puck or USB-C cable so the new udev rules take effect. Open Triton from the app menu or run `triton-monitor` as your regular user.

### Windows x64

Windows support is experimental. Automated tests cover input reports and startup. So far, only the Arch build has been tested with a physical controller.

Run this in PowerShell and compare the hash with the ZIP entry in `SHA256SUMS`.

```powershell
Get-FileHash .\Triton-0.1.3-windows-x86_64.zip -Algorithm SHA256
```

If the hashes match, choose **Extract All** and run `Triton\Triton.exe`. Keep the `_internal` folder beside the executable. Windows may warn about an unknown publisher.

## Controls and charts

Press the Steam button to wake a paired controller. Leave the source on **Auto select** or pick a Puck slot.

Triton records only the selected chart. You get one minute of signal history or eight seconds of input history. Switching charts clears the previous trace.

| Key | Chart | What to look for |
| --- | --- | --- |
| `R` or `5` | Signal strength | Hover over a point for the reading. −40 dBm is stronger than −70 dBm. |
| `1` | Sticks | Release both sticks to see whether they return to center. |
| `2` | Triggers | Travel as a percentage of a full pull. |
| `3` | Trackpad pressure | Raw pressure on each pad. |
| `G` or `6` | Grip contact | Touch only. 0 = neither, 1 = left, 2 = right, 3 = both. |
| `4` | Gyro | Rotation in degrees per second. The Sensors panel also shows acceleration. |

Press `Space` to pause or resume. Press `T` to preview the 11 themes, then click one to save it or press `Esc` to cancel. `F1` opens About.

Hover over **Controller FW** or **Puck FW** for the firmware build date in UTC. A dash means the build ID is unavailable.

## Dock status

Triton shows **Docked** once the Puck reports contact and the controller reports at least 4.0 V of input voltage. Allow a few seconds for the first reading. It expires after eight seconds.

A full controller can draw 0 mA and still show **Docked**. Triton can't measure contact resistance.

## Troubleshooting

- If input stops, wake the controller and check the source menu. On Windows, close other apps using the controller.
- If the signal chart is empty, select a Puck slot. Signal strength is only available over wireless.
- If a grip stays lit, set the controller on a dry surface away from the Puck and cables. Compare the readings with your hands off.
- If motion stops, reopen Gyro. Triton uses an existing motion stream or requests one while the chart is visible. It releases its own stream when you switch charts, pause, minimize or quit.

When [reporting a bug](https://github.com/MeownsterHunter/Triton/issues), include your OS, Triton version, connection type and steps to reproduce it. Omit serial numbers and device paths.

## Build from source

Run these commands from the repository root. Packages go in `dist/`.

<details>
<summary>Arch Linux</summary>

Install `base-devel`, `python`, `pyside6` and `systemd`. The build checks the local files against the hashes in [PKGBUILD](packaging/arch/PKGBUILD).

```sh
python -m unittest discover -s tests -v
bash packaging/arch/build.sh
```

</details>

<details>
<summary>Windows x64</summary>

Use PowerShell with 64-bit Python 3.12.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r packaging/windows/requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe packaging/windows/build.py
```

</details>

To skip packaging, install the dependencies and run `python Triton.py`. Keep `themes/` beside the script. Add `--smoke-test` to render one frame and exit.

## License and notices

[GPL-3.0-only](LICENSE) · [Third-party notices](THIRD_PARTY.md)

<details>
<summary>Trademarks, affiliation and hardware disclaimer</summary>

Triton is an independent, open-source project. Valve Corporation does not sponsor, endorse, or support Triton and is not affiliated with the project.

Valve, Steam, and the Steam logo are trademarks or registered trademarks of Valve Corporation. Triton refers to the Steam Controller and Steam Controller Puck to identify compatible hardware. All other trademarks belong to their respective owners.

Triton is an unofficial hardware monitoring utility. Sensor readings and diagnostic information are provided for informational purposes only. Use Triton at your own risk.

</details>
