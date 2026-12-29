# Triton

Tilt your **2026 Steam Controller** and the 3D model tilts with you. Pull a trigger and watch it move as Triton shows how far you've pressed it, from 0% to 100%.

Check for stick drift or a weak Puck signal. Set Triton to alert you at **20% battery** or open **Steam Big Picture** when you pick up the controller.

## Download and install

| Download v0.1.4 | How to install |
| --- | --- |
| **[Windows installer (.exe)][setup]** | Run the installer, then open **Triton** from the Start menu. |
| [Windows portable (.zip)][portable] | Right-click the ZIP and choose **Extract All**. Open the **Triton** folder and run `Triton.exe`. |
| [Arch Linux package][arch] | In your download folder, run `sudo pacman -U ./triton-monitor-0.1.4-1-any.pkg.tar.zst`. Reconnect the Puck or cable, then open **Triton** from the app menu. |

[Release notes][release] · [All releases][releases] · [Checksums][checksums] · [Verify a download](docs/guide.md#verify-a-download)

- **Windows x64** support is experimental. Windows may warn about an unknown publisher because the builds are unsigned.
- We tested Triton on **Arch Linux** with [Hyprland](https://hypr.land/), a tiling Wayland compositor. We haven't tested it with non-tiling window managers or compositors. On Linux, **Wake display** and **Focus workspace** require Hyprland.

## Connect your controller

Plug in your paired Puck or connect the controller with a USB-C data cable. Press the **Steam** button, then move a stick to see it respond in Triton. The original Steam Controller and direct Bluetooth connections aren't supported.

![Triton showing a docked controller in 3D, a full battery and the Puck's wireless signal history](docs/triton.png)

## What to try first

- Select **3D view** or press **V**. Tilt the controller or pull a trigger. Press **C** to recenter.
- Choose **Sticks** to check for drift, or **Grip contact** to see which hand the controller detects.
- Open **Automation** to set a battery alert or launch Big Picture on pickup. Test your rule in **Preview**, then choose **Live** and click **Apply** to run it on the next match.

Triton can wake the display on Windows and Hyprland while the PC is running. If the PC is asleep, [try the Steam button](docs/guide.md#the-pc-wakes-but-the-controller-stays-disconnected).

[User guide](docs/guide.md) · [Automation](docs/automation.md) · [Troubleshooting](docs/guide.md#troubleshooting) · [Report a bug](https://github.com/MeownsterHunter/Triton/issues)

---

[Build from source](docs/build.md) · [GPL-3.0-only](LICENSE) · [3D model license and credits](model/README.md) · [Licenses and notices](THIRD_PARTY.md)

<details>
<summary>Trademarks, affiliation and hardware disclaimer</summary>

Triton is an independent, open-source project. Valve Corporation does not sponsor, endorse, or support Triton and is not affiliated with the project.

Valve, Steam, and the Steam logo are trademarks or registered trademarks of Valve Corporation. Triton refers to the Steam Controller and Steam Controller Puck to identify compatible hardware. All other trademarks belong to their respective owners.

Triton is an unofficial hardware monitoring utility. Sensor readings and diagnostic information are provided for informational purposes only. Use Triton at your own risk.

</details>

[setup]: https://github.com/MeownsterHunter/Triton/releases/download/v0.1.4/Triton-0.1.4-windows-x86_64-setup.exe
[portable]: https://github.com/MeownsterHunter/Triton/releases/download/v0.1.4/Triton-0.1.4-windows-x86_64.zip
[arch]: https://github.com/MeownsterHunter/Triton/releases/download/v0.1.4/triton-monitor-0.1.4-1-any.pkg.tar.zst
[release]: https://github.com/MeownsterHunter/Triton/releases/tag/v0.1.4
[releases]: https://github.com/MeownsterHunter/Triton/releases
[checksums]: https://github.com/MeownsterHunter/Triton/releases/download/v0.1.4/SHA256SUMS
