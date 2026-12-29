# Automation

[Back to Triton](../README.md) · [Windows permissions](#windows-permissions) · [Share rules](#share-rules)

Select **Automation** or press `A`. New profiles start **Off**. Choose **Try an example** to edit a pickup rule.

## Get a low battery alert

1. Click **+ New rule** and name it "Low battery".
2. Drag **Battery** from the step library onto the canvas. Select **Falls to** and set it to **20%**.
3. Drag **Notify me** below **Battery**.
4. On Windows, allow notifications in [Automation permissions](#windows-permissions).
5. Select **Live** and click **Apply**. This activates all enabled rules.

## Get a reminder if you unplug the Puck

1. Create a rule and drag **Puck unplugged** onto the canvas. Triton adds **Notify me** for you.
2. Select the trigger and set **Repeat every (minutes)**. The default is 10 minutes.
3. On Windows, allow notifications in [Automation permissions](#windows-permissions).
4. Select **Live** and click **Apply**.

When you unplug the last USB Puck, Triton alerts you immediately. Reminders stop as soon as you reconnect a Puck. The controller can be asleep.

Lifting the controller off the Puck leaves the USB connection intact, so it won't start reminders. If you start Triton without a Puck, it waits for you to connect one before it watches for removal.

## Choose a mode

Activity shows events in the order they happen, with the latest entry at the bottom.

The mode applies to all enabled rules. Open **Mode** to see what each option does. If you choose a different mode, the current one stays active until you click **Apply**.

| Mode | What happens | When to use it |
| --- | --- | --- |
| Off | Rules stay saved. Controller events are ignored. | Edit rules or stop automation. |
| Preview | Real controller matches appear in **Activity**. No actions run. | Check that picking up the controller triggers your rule. |
| Live | Matches run the configured actions, even while Triton is in the tray. | Wake the display or open Steam on pickup. |

## Create a rule

1. Click **+ New rule**, enter a name and drag a trigger from **Step library** onto the blank canvas. If you skip the name, the list shows the trigger instead.
2. Drag any conditions below the trigger. **Grip contact** checks which hand touches the controller after pickup. **Connection** filters by USB-C, Puck or slot. **Battery level** requires a fresh reading at or above your chosen percentage.
3. Drag up to eight actions into the rule in the order you want them to run. Click a step on the **Rule canvas** to edit it. A line shows where a dragged step will land.
4. **Simulate rule** simulates a match and highlights each step. It sends no commands. Existing Live rules continue to run.
5. Choose **Preview** and click **Apply** to save your rules and watch real controller events in **Activity**. Select **Live** and **Apply** when you want the actions to run. **Stop now** immediately switches saved rules off, even with an unfinished draft.

Open the **Rules** dropdown and select a rule to edit it. The second line shows its actions or branch count. The canvas shows just that rule and its branches. Switching rules keeps your draft edits. Use **↑** and **↓** to reorder the list. When several rules match at once, Triton starts them in list order. Select a rule and click **Delete rule** to remove it and its branches.

Drag the top edge of **Activity** to change its height or the left edge of the step settings to change their width. Triton remembers both sizes.

Drag a step to move it and everything below it. Shift-drag moves just one condition or action. Drag empty space to pan, scroll to zoom, or click **Fit** to see the whole rule.

To remove one step, select it and press **Delete** or drag it back onto **Step library**. The steps below it stay in the rule. Removing a branch header deletes that branch. Removing the trigger deletes the whole rule. Use `Ctrl+Z` to undo and `Ctrl+Shift+Z` to redo.

**Apply** or `Ctrl+S` saves complete rules and their positions in your local profile. Closing the editor keeps unfinished edits until Triton quits. **File → Revert to saved rules** restores the last applied version. Rules work in the tray.

## Branches

Select a trigger and click **Add branch**. The existing steps move to the first path. Drag conditions and actions below the new path. The dots and arrows show the order of steps. Every matching path runs, so two branches can fire together.

For example, start with **Button combo** and set the buttons to `L4` and `A`. Add **Steam Big Picture**, then click **Add branch**. Select `B` as the second button on the new path and drag **Show Triton** below it. Now `L4 + A` opens Big Picture and `L4 + B` brings up Triton. Change `L4` once at the top to update both combos.

All branches share the trigger’s enabled setting and cooldown duration. Each path tracks its own cooldown. Each combo can have a different hold time. Select a path and click **Simulate branch** to follow it without sending commands. **Delete branch** removes that path. Deleting the trigger removes all its branches.

## Triggers

- **Lift from Puck** requires powered dock contact. Set the minimum dock time, the delay after removal and how long to wait for fresh grip data. Choose either grip, both, the left, the right or no grip requirement. Left and right also accept both hands. Redocking cancels a pending pickup.
- **Dock with power** requires Puck contact and at least 4 V from the controller. It works with a full battery.
- **Battery** runs an action when charge **Falls to** a percentage (1–99%) or **Rises to** one (1–100%). For example, notify at 20% on discharge or 100% on charge. The rule waits for charge to move back three percentage points or reach the opposite limit before it can fire again.
- **Controller Disconnected** fires when a connected controller goes to sleep or stops sending input reports for about a second. Use **Puck unplugged** to detect removal of the USB receiver.
- **Puck unplugged** detects removal of the last USB Puck. Use [a repeating notification](#get-a-reminder-if-you-unplug-the-puck) without conditions.
- **Button combo** uses a configurable hold time on one controller. Steam still receives both buttons.

## Actions

Triton can show a notification, open Steam Big Picture, bring Triton forward or launch an executable chosen on this computer. Hyprland adds numbered workspaces. Display wake is available on Windows and Hyprland while the PC is running. The combined wake and Big Picture action remains available for older rules. No action unlocks the desktop or changes audio devices.

Steps issue requests in order and stop on failure. On Hyprland, put **Wake display → Focus workspace → Steam Big Picture** under a pickup event with **Grip contact** set to either grip. Triton checks display state, waits for a normal unlock and verifies Big Picture focus on the selected workspace. Redocking cancels the pending pickup. Disable any older independent pickup script before enabling the equivalent rule. A rule’s cooldown applies across its selected controllers. Hover over a grayed-out action to see which desktop it requires. If an imported rule contains an unavailable action, remove that step or disable the rule before switching to Live.

## Windows permissions

On a fresh install, all four permissions are off. Right-click the tray icon and choose **Automation permissions** or open **File → Automation permissions** in the editor. Allow only the actions you want to use.

If an action lacks permission, its rule cannot run in Live mode. Changing permissions switches Live to Preview. Review the rules, choose **Live** and click **Apply** to resume.

Windows virtual desktop switching is unavailable. **Focus workspace** requires Hyprland.

## Share rules

**File → Export JSON** writes the list of staged rules. **File → Import JSON** merges a file into the draft and selects Preview. Existing active settings remain in effect until you click **Apply**. Files cannot choose Live mode or supply executable paths. A launch action asks the recipient to choose an application locally. Review every rule before switching to Live.

See the [rule file format](rules.md) for an example and a list of fields.
