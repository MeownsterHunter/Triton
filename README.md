# Triton

Triton shows live input, battery status and wireless signal strength for the 2026 Steam Controller. It works over USB-C or through the Puck. Direct Bluetooth and the original Steam Controller aren't supported.

[Download for Arch Linux or Windows](https://github.com/MeownsterHunter/Triton/releases/latest) · [Report a bug](https://github.com/MeownsterHunter/Triton/issues)

![Triton showing both grips in contact and a minute of Puck signal history](docs/triton.png)

*The screenshot uses simulated input.*

## Install

Download your package and `SHA256SUMS` from the [same release](https://github.com/MeownsterHunter/Triton/releases/latest). Builds are unsigned. Run the commands below in your download folder.

### Arch Linux

```sh
sha256sum --check --ignore-missing SHA256SUMS &&
  sudo pacman -U ./triton-monitor-0.1.4-1-any.pkg.tar.zst
```

Reconnect the Puck or USB-C cable so the new udev rules take effect. Open Triton from the app menu or run `triton-monitor` as your regular user.

### Windows x64

Windows support is experimental. Only the Arch build has been tested with a physical controller.

Choose the setup wizard or the portable ZIP. In PowerShell, run the command for your download and compare the result with its entry in `SHA256SUMS`. Windows may warn about an unknown publisher.

```powershell
# Setup wizard
Get-FileHash .\Triton-0.1.4-windows-x86_64-setup.exe -Algorithm SHA256
# Portable ZIP
Get-FileHash .\Triton-0.1.4-windows-x86_64.zip -Algorithm SHA256
```

If the hash matches, run the installer or extract the ZIP.

The setup wizard installs Triton for your Windows account and adds a Start menu entry. **Start at sign-in** is optional. Choose which actions live controller rules can perform. New installations start with all four permissions off. You can allow display wake, Steam Big Picture, launching selected applications, and notifications or bringing Triton forward independently. Triton can switch numbered workspaces on Hyprland. It does not yet switch Windows virtual desktops, so **Focus workspace** appears grayed out on Windows.

Right-click the tray icon and choose **Automation permissions** to review your choices. The same controls are in **Automation → File**. A denied permission blocks the entire rule from going live. Changing permissions while Live switches the engine to Preview. Review the rules before applying Live again. Imports cannot grant permissions. Quit Triton before updating or uninstalling. Uninstall removes startup and action permissions and keeps your saved rules.

For the portable ZIP, choose **Extract All** and run `Triton\Triton.exe`. Keep the `_internal` folder beside the executable. Choose a permanent folder before enabling startup. If you move it, turn startup off and back on from the new location.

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

## Language

Choose **Language** from the dashboard or press `L`. The app switches immediately and keeps your draft rules. The four playful modes keep the Language button in English so you can switch back. To override your saved choice for one launch on Linux, run `TRITON_LANGUAGE=en triton-monitor`.

English (Jamaica, UK and Australia) uses regional spelling. The first translations cover Spanish, Italian, Japanese, Simplified Chinese, Korean, French, Tamil, Hindi, Farsi and Latin. Missing translations fall back to English. Run `python tools/extract_i18n.py` to list the current messages. Keep the names and formatting of fields such as `{value}` unchanged when editing the JSON files in `i18n/`.

Egyptian hieroglyphs spell English sounds with signs. Wingdings maps letters to Unicode symbols. Al Bhed uses its letter substitution, and Minionese uses an original playful vocabulary. Rule names, file paths and input values stay as you entered them.

## 3D view and tray

Click **3D view** or press `V` to switch between the input map and an articulated controller. The model starts level, with the buttons facing up. Leave the window visible to watch it move while you play. Switching back to Triton sets your current hold as neutral and keeps your zoom. Drag to rotate the camera and scroll to zoom. Double-click or press `C` to reset both the camera and zoom.

The gyroscope tracks turns and the accelerometer helps correct tilt. Heading can still drift. Buttons, sticks, pad touch positions and grip indicators work without motion. If OpenGL 3.3 or the optional model is unavailable, use the 2D map.

Triton opens the monitor on every launch, including sign-in. Launching it again brings back the running window. Right-click the tray icon for **Open Triton**, **Automation**, **Start at sign-in** and **Quit Triton**. The menu also shows battery, dock, signal and automation status.

Choose **Pop out 3D controller** in the tray for a separate, resizable controller window. Press `Esc` in that window to close it. Both views share one sensor stream.

Closing the dashboard or pressing `Ctrl+M` hides it in the tray. Hiding stops chart capture. Triton releases its motion stream once the last view using it is hidden or closed. Monitoring and rules continue. **Quit** on the dashboard, **Quit Triton** in the tray, or `Ctrl+Q` stops monitoring, cancels pending actions and exits the app. Programs already opened by a rule stay open. On desktops without a tray, closing the window exits.

**Start at sign-in** shows the saved On or Off setting. Changing it affects your next sign-in and leaves this session running. Windows uses the current user's Run entry. Linux uses desktop autostart or a user unit on Hyprland sessions with the Hyprland session target. Quit stays in effect until you open Triton again or sign in with startup enabled.

## Automation

Press `A` in Triton or launch with `--automation`. New profiles start **Off**. Choose **Try an example** to edit a pickup rule.

The mode applies to all enabled rules. Open **Mode** to see what each option does. If you choose a different mode, the current one stays active until you click **Apply**.

| Mode | What happens | When to use it |
| --- | --- | --- |
| Off | Rules stay saved. Controller events are ignored. | Edit rules or stop automation. |
| Preview | Real controller matches appear in **Activity**. No actions run. | Check that picking up the controller triggers your rule. |
| Live | Matches run the configured actions, even while Triton is in the tray. | Wake the display or open Steam on pickup. |

1. Click **+ New rule**, enter a name and drag a trigger from **Step library** onto the blank canvas. If you skip the name, the list shows the trigger instead.
2. Drag any conditions below the trigger. **Grip contact** checks which hand touches the controller after pickup. **Connection** filters by USB-C, Puck or slot. **Battery level** requires a fresh reading at or above your chosen percentage.
3. Drag up to eight actions into the rule in the order you want them to run. Click a step on the **Rule canvas** to edit it. A line shows where a dragged step will land.
4. **Simulate rule** simulates a match and highlights each step. It sends no commands. Existing Live rules continue to run.
5. Choose **Preview** and click **Apply** to save your rules and watch real controller events in **Activity**. Select **Live** and **Apply** when you want the actions to run. **Stop now** immediately switches saved rules off, even with an unfinished draft.

Select a rule under **Rules** to edit it. The canvas shows just that rule and its branches. Switching rules keeps your draft edits. Use **↑** and **↓** to reorder the list. When several rules match at once, Triton starts them in list order. Select a rule and click **Delete rule** to remove it and its branches.

Drag a step to move it and everything below it. Shift-drag moves just one condition or action. Drag empty space to pan, scroll to zoom, or click **Fit** to see the whole rule. Delete removes the selected step or the entire rule if you select its trigger. Use `Ctrl+Z` to undo and `Ctrl+Shift+Z` to redo.

**Apply** (`Ctrl+S`) saves complete rules and their positions in your local profile. Closing the editor keeps unfinished edits until Triton quits. **File → Revert to saved rules** restores the last applied version. Rules work in the tray.

### Branches

Select a trigger and click **Add branch**. The existing steps move to the first path. Drag conditions and actions below the new path. The dots and arrows show the order of steps. Every matching path runs, so two branches can fire together.

For example, start with **Button combo** and set the buttons to `L4` and `A`. Add **Steam Big Picture**, then click **Add branch**. Select `B` as the second button on the new path and drag **Show Triton** below it. Now `L4 + A` opens Big Picture and `L4 + B` brings up Triton. Change `L4` once at the top to update both combos.

All branches share the trigger’s enabled setting and cooldown duration. Each path tracks its own cooldown. Each combo can have a different hold time. Select a path and click **Simulate branch** to follow it without sending commands. **Delete branch** removes that path. Deleting the trigger removes all its branches.

### Triggers

- **Lift from Puck** requires powered dock contact. Set the minimum dock time, the delay after removal and how long to wait for fresh grip data. Choose either grip, both, the left, the right or no grip requirement. Left and right also accept both hands. Redocking cancels a pending pickup.
- **Dock with power** requires Puck contact and at least 4 V from the controller. It works with a full battery.
- **Battery** runs an action when charge **Falls to** a percentage (1–99%) or **Rises to** one (1–100%). For example, notify at 20% on discharge or 100% on charge. The rule waits for charge to move back three percentage points or reach the opposite limit before it can fire again.
- **Disconnect** includes sleep and loss of input reports.
- **Button combo** uses a configurable hold time on one controller. Steam still receives both buttons.

### Actions

Triton can show a notification, open Steam Big Picture, bring Triton forward or launch an executable chosen on this computer. Hyprland adds numbered workspaces. Display wake is available on Windows and Hyprland while the PC is running. The combined wake and Big Picture action remains available for older rules. No action unlocks the desktop or changes audio devices.

Steps issue requests in order and stop on failure. On Hyprland, put **Wake display → Focus workspace → Steam Big Picture** under a pickup event with **Grip contact** set to either grip. Triton checks display state, waits for a normal unlock and verifies Big Picture focus on the selected workspace. Redocking cancels the pending pickup. Disable any older independent pickup script before enabling the equivalent rule. A rule’s cooldown applies across its selected controllers. Hover over a grayed-out action to see which desktop it requires. If an imported rule contains an unavailable action, remove that step or disable the rule before switching to Live.

### Sharing rules

**File → Export JSON** writes the list of staged rules. **File → Import JSON** merges a file into the draft and selects Preview. Existing active settings remain in effect until you click **Apply**. Files cannot choose Live mode or supply executable paths. A launch action asks the recipient to choose an application locally. Review every rule before switching to Live.

For example, this rule watches the second Puck slot and brings up Triton when the left grip is touched after pickup.

```json
{
  "version": 1,
  "rules": [
    {
      "event": "pickup",
      "source": "2",
      "grip": "left",
      "dock_ms": 1500,
      "settle_ms": 300,
      "window_ms": 4000,
      "cooldown_ms": 5000,
      "actions": [{"action": "show"}]
    }
  ]
}
```

Each rule requires an `event` and an `actions` array. Rules with the same nonzero `branch_group` (1–100) share a trigger in the editor. Each path includes its full trigger settings and actions. Optional fields include `enabled`, `source` (`all`, `usb`, `puck`, or `1` through `4` as strings) and `cooldown_ms`. Event IDs are `pickup`, `dock`, `low`, `lost` and `chord`. Pickup grip choices are `left`, `right`, `either`, `both` and `any` (no grip required). For pickup, dock or button events, set `minimum` to require a battery percentage from 1 to 100. For **Battery** (event ID `low`), set `value` to the percentage. Add `"rising": true` to trigger on increasing charge. Existing rules trigger on falling charge. For a chord, set `first`, `second` and `hold_ms`. The action IDs are `notify`, `display`, `steam`, `wake` (combined), `show`, `launch` and `workspace`. For a workspace action include an integer `workspace` from 1 to 99.

## Reading the dashboard

The Puck selector shows wireless signal strength in dBm. The input rate beside it counts controller reports per second. Each break in the report sequence counts as one gap, even when several reports are missing. **Waiting for input** means the controller has stopped sending fresh reports.

The battery icon shows the controller’s charge. **Dock input** shows the voltage and estimated current at the charging contacts. A wired controller shows **USB input** instead.

## Dock status

The input map and 3D views show a braided cable and green dot while the USB Puck is connected. The braid follows your theme. Unplugging the Puck hides the cable and shows a red crossed circle. A bright green **Undocked** badge means Triton sees no powered dock contact. **Dock unknown** appears while waiting for controller input. A darker **Docked** badge with a checkmark confirms powered contact.

Triton shows **Docked** once the Puck reports contact and the controller reports at least 4.0 V of input voltage. Allow a few seconds for the first reading. It expires after eight seconds.

A full controller can draw 0 mA and still show **Docked**. Triton can't measure contact resistance.

## Known issue

### The PC wakes but the controller stays disconnected

**Status — Can't fix in Triton.** On a Lenovo ThinkStation P520 running Arch Linux, the first Steam button press woke the PC from deep sleep (S3). The controller stayed disconnected.

Press **Steam** once to wake the PC. Wait for it to resume. If the controller is still disconnected, press **Steam** again to reconnect it.

The Puck also lost its wireless connection when we suspended just the Puck over USB with Triton closed. Triton can't run rules while the PC sleeps or detect a grip until the controller reconnects. The cause of the second press is still unclear. With only the display in standby, a pickup rule worked on the same PC.

## Troubleshooting

- If input stops, wake the controller and check the source menu. On Windows, close other apps using the controller.
- If the signal chart is empty, select a Puck slot. Signal strength is only available over wireless.
- If a grip stays lit, press `G` and compare the readings on and off the Puck. Let go of the controller each time.
- Triton automatically retries a stalled motion stream. It uses an existing motion stream or requests one while Gyro or the 3D view is visible. It releases its own stream when neither view needs it, or when you hide, minimize or quit.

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

Use PowerShell with 64-bit Python 3.12 and NSIS 3. The build produces a portable ZIP and a per-user setup wizard. Pass `--portable-only` to skip NSIS.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r packaging/windows/requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe packaging/windows/build.py
```

</details>

To skip packaging, install the dependencies and run `python Triton.py`. Keep `controller_view.py`, `model/`, `themes/`, `i18n.py`, `i18n/`, `language_styles.py`, `automation_ui.py`, `blocks.py`, `desktop_runtime.py`, `hypr_actions.py`, `triton_automation.py` and `winhid.py` beside the script. Add `--smoke-test` to render one frame and exit.

## License and notices

[GPL-3.0-only](LICENSE) · [Third-party notices](THIRD_PARTY.md)

<details>
<summary>Trademarks, affiliation and hardware disclaimer</summary>

Triton is an independent, open-source project. Valve Corporation does not sponsor, endorse, or support Triton and is not affiliated with the project.

Valve, Steam, and the Steam logo are trademarks or registered trademarks of Valve Corporation. Triton refers to the Steam Controller and Steam Controller Puck to identify compatible hardware. All other trademarks belong to their respective owners.

Triton is an unofficial hardware monitoring utility. Sensor readings and diagnostic information are provided for informational purposes only. Use Triton at your own risk.

</details>


## Optional controller model

The [3D artwork](model/README.md) adapts Valve Corporation's 2026 controller CAD. It is separately licensed under [CC BY-NC-SA 4.0](model/LICENSE.txt) for noncommercial use. Keep its credits and license with the model. Triton's code remains GPL-3.0-only and runs in 2D without the artwork.
