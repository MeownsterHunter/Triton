# Automation rule files

[Import or export rules](automation.md#share-rules)

This rule watches the second Puck slot and brings up Triton when the left grip is touched after pickup.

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

Each rule requires an `event` and an `actions` array. Rules with the same nonzero `branch_group` (1–100) share a trigger in the editor. Each path includes its full trigger settings and actions. Optional fields include `enabled`, `source` (`all`, `usb`, `puck`, or `1` through `4` as strings) and `cooldown_ms`. Event IDs are `pickup`, `dock`, `low`, `lost`, `puck_unplugged` and `chord`. Pickup grip choices are `left`, `right`, `either`, `both` and `any` (no grip required). For pickup, dock or button events, set `minimum` to require a battery percentage from 1 to 100. For **Battery** (event ID `low`), set `value` to the percentage. Add `"rising": true` to trigger on increasing charge. Existing rules trigger on falling charge. For a chord, set `first`, `second` and `hold_ms`. The action IDs are `notify`, `display`, `steam`, `wake` (combined), `show`, `launch` and `workspace`. For a workspace action include an integer `workspace` from 1 to 99.

## Puck reminders

Use `puck_unplugged` with a single `notify` action and no conditions. Set `repeat_minutes` to a whole number from 1 to 1440. If omitted, it defaults to 10.

```json
{
  "version": 1,
  "rules": [
    {
      "event": "puck_unplugged",
      "repeat_minutes": 10,
      "actions": [{"action": "notify"}]
    }
  ]
}
```
