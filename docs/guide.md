# Using Triton

[Download and install](../README.md#download-and-install) · [Automation](automation.md) · [Troubleshooting](#troubleshooting)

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

Press `T` to preview the 11 themes, then click one to save it or press `Esc` to cancel. `F1` opens About.

Hover over **Controller FW** or **Puck FW** for the firmware build date in UTC. A dash means the build ID is unavailable.

## Read the dashboard

The Puck selector shows wireless signal strength in dBm. The input rate beside it counts controller reports per second. Each break in the report sequence counts as one gap, even when several reports are missing. **Waiting for input** means the controller has stopped sending fresh reports.

The battery icon shows the controller’s charge. **Dock input** shows the voltage and estimated current at the charging contacts. A wired controller shows **USB input** instead.

## Dock status

The input map and 3D views show a braided cable and green dot while the USB Puck is connected. The braid follows your theme. Unplugging the Puck hides the cable and shows a red crossed circle. A bright green **Undocked** badge means Triton sees no powered dock contact. **Dock unknown** appears while waiting for controller input. A darker **Docked** badge with a checkmark confirms powered contact.

Triton shows **Docked** once the Puck reports contact and the controller reports at least 4.0 V of input voltage. Allow a few seconds for the first reading. Triton discards readings older than eight seconds.

A full controller can draw 0 mA and still show **Docked**. Triton can't measure contact resistance.

## 3D view

Click **3D view** or press `V` to switch between the input map and an articulated controller. The model starts level, with the buttons facing up. Leave the window visible to watch it move while you play. Switching back to Triton sets your current hold as neutral and keeps your zoom. Drag to rotate the camera and scroll to zoom. Double-click or press `C` to reset both the camera and zoom.

The gyroscope tracks turns and the accelerometer helps correct tilt. Heading can still drift. Buttons, sticks, pad touch positions and grip indicators work without motion. If OpenGL 3.3 or the optional model is unavailable, use the 2D map.

## Use the tray

Triton opens the dashboard on every launch, including sign-in. Launching it again brings back the running window. Right-click the tray icon for **Open Triton**, **Automation**, **Start at sign-in** and **Quit Triton**. The menu also shows battery, dock, signal and automation status.

Choose **Pop out 3D controller** in the tray for a separate, resizable controller window. Press `Esc` in that window to close it. Both views share one sensor stream.

Closing the dashboard or pressing `Ctrl+M` hides it in the tray. Hiding stops chart capture. Triton releases its motion stream once the last view using it is hidden or closed. Monitoring and rules continue. **Quit** on the dashboard, **Quit Triton** in the tray, or `Ctrl+Q` stops monitoring, cancels pending actions and exits the app. Programs already opened by a rule stay open. On desktops without a tray, closing the window exits.

**Start at sign-in** shows the saved On or Off setting. Changing it affects your next sign-in and leaves this session running. Windows uses the current user's Run entry. Linux uses desktop autostart or a user unit on Hyprland sessions with the Hyprland session target. Quit stays in effect until you open Triton again or sign in with startup enabled.

## Change the language

Select **Language** or press `L`. The change takes effect immediately and keeps your draft rules. Missing translations appear in English. On Linux, run `TRITON_LANGUAGE=en triton-monitor` to use English for one session.

Triton includes regional English for Jamaica, the UK and Australia, plus Spanish, Italian, Japanese, Simplified Chinese, Korean, French, Tamil, Hindi, Farsi and Latin.

Egyptian hieroglyphs spell English sounds with signs. Wingdings uses Unicode symbols. Al Bhed substitutes letters and Minionese uses a playful vocabulary. These four options keep the **Language** button in English. Rule names, paths and input values stay as you entered them.

## Windows setup

The installer adds a Start menu shortcut for your account. You can choose whether Triton starts at sign-in. You can also [allow specific automation actions](automation.md#windows-permissions).

For the portable version, keep the extracted folder together. If you move it, turn **Start at sign-in** off and back on from the new location.

Quit Triton before updating or uninstalling. The uninstaller removes the startup entry and automation permissions. It keeps your saved rules.

## Troubleshooting

- If input stops, wake the controller and check the source menu. On Windows, close other apps using the controller.
- If the signal chart is empty, select a Puck slot. Signal strength is only available over wireless.
- If a grip stays lit, press `G` and compare the readings on and off the Puck. Let go of the controller each time.
- Triton automatically retries a stalled motion stream. It uses an existing motion stream or requests one while Gyro or the 3D view is visible. It releases its own stream when neither view needs it, or when you hide, minimize or quit.

### The PC wakes but the controller stays disconnected

After the PC resumes, press **Steam** again if the controller is still disconnected. Lifting a sleeping controller off the Puck may leave it asleep.

**Known issue outside Triton's control.** On a Lenovo ThinkStation P520 running Arch Linux, one Steam press woke the PC from deep sleep. The controller needed a second press to reconnect. The connection also dropped when we suspended only the Puck with Triton closed. [A SteamOS user reported the same symptom](https://github.com/ValveSoftware/SteamOS/issues/2906). The cause on the ThinkStation remains unclear.

Triton can wake a standby display while the PC is running. Rules can't run during system sleep. Grip detection needs fresh input from the controller.

### Report a problem

[Report a bug](https://github.com/MeownsterHunter/Triton/issues) with your operating system, Triton version, connection type and steps to reproduce it. Omit serial numbers and device paths.

## Verify a download

Download `SHA256SUMS` from the [same release](https://github.com/MeownsterHunter/Triton/releases) as your package. Open a terminal in your download folder.

On Arch Linux, run `sha256sum --check --ignore-missing SHA256SUMS`. Check that the package you downloaded appears with `OK`.

On Windows, run the PowerShell command for your download. Compare the result with the matching line in `SHA256SUMS`.

```powershell
# Setup wizard
Get-FileHash .\Triton-0.1.5-windows-x86_64-setup.exe -Algorithm SHA256
# Portable ZIP
Get-FileHash .\Triton-0.1.5-windows-x86_64.zip -Algorithm SHA256
```

If the values differ, discard the download.
