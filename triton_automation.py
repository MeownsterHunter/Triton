# SPDX-License-Identifier: GPL-3.0-only
"""Opt-in automation rules. Hardware reports stay in the monitor."""
from i18n import mark, tr
from dataclasses import asdict, dataclass, field
import json
from pathlib import Path

EVENTS = {
    "pickup": mark("Pickup · either grip"),
    "dock": mark("Docked with power"),
    "low": mark("Battery"),
    "lost": mark("Controller Disconnected"),
    "puck_unplugged": mark("Puck unplugged"),
    "chord": mark("Hold two buttons"),
}
ACTIONS = {
    "notify": mark("Notify me"),
    "steam": mark("Open Steam Big Picture"),
    "display": mark("Wake display"),
    "wake": mark("Wake display and open Big Picture"),
    "show": mark("Show Triton"),
    "launch": mark("Launch application"),
    "workspace": mark("Focus Hyprland workspace"),
}
BUTTONS = dict(A=0, B=1, X=2, Y=3, Menu=6, R4=7, R5=8, RB=9, View=14, L4=17, L5=18, LB=19)
LEFT, RIGHT = 1 << 29, 1 << 28
GRIPS = {"either": mark("Either grip"), "both": mark("Both grips"), "left": mark("Left grip"),
         "right": mark("Right grip"), "any": mark("No grip required")}
SOURCES = {"all": mark("Any connection"), "puck": mark("Any Puck slot"), "usb": "USB-C",
           **{str(n): mark("Puck slot {slot}") for n in range(1, 5)}}


@dataclass(frozen=True)
class Action:
    action: str
    path: str = ""
    workspace: int = 1

    def __post_init__(self):
        if self.action not in ACTIONS:
            raise ValueError(tr("Unknown action"))
        if type(self.workspace) is not int or not 1 <= self.workspace <= 99:
            raise ValueError(tr("Invalid workspace"))
        if not isinstance(self.path, str) or "\0" in self.path:
            raise ValueError(tr("Invalid program path"))
        if self.action == "launch" and not Path(self.path).is_absolute():
            raise ValueError(tr("Choose an executable file"))

    @property
    def target(self):
        if self.action == "launch":
            return Path(self.path).name
        if self.action == "workspace":
            return tr("Workspace {workspace}", workspace=self.workspace)
        return tr(ACTIONS[self.action])


@dataclass(frozen=True)
class Rule:
    event: str
    action: str
    value: int = 15
    first: str = "L4"
    second: str = "R4"
    path: str = ""
    workspace: int = 1
    enabled: bool = True
    then: tuple[Action, ...] = ()
    source: str = "all"
    minimum: int = 0
    grip: str = "either"
    dock_ms: int = 1250
    settle_ms: int = 450
    window_ms: int = 5000
    hold_ms: int = 600
    cooldown_ms: int = 2000
    rising: bool = False
    # A shared trigger is a layout choice. Matching and duplicate checks use the actual steps.
    branch_group: int = field(default=0, compare=False)
    name: str = field(default="", compare=False)
    repeat_minutes: int = 10

    def __post_init__(self):
        if (not isinstance(self.name, str) or len(self.name) > 64
                or any(not ch.isprintable() and ch not in "\u200c\u200d" for ch in self.name)):
            raise ValueError(tr("Use a single line of up to 64 characters for the rule name"))
        if type(self.branch_group) is not int or not 0 <= self.branch_group <= 100:
            raise ValueError(tr("Invalid branch group"))
        if self.event not in EVENTS or self.source not in SOURCES or self.grip not in GRIPS:
            raise ValueError(tr("Unknown event, connection or grip"))
        if type(self.rising) is not bool or (self.rising and self.event != "low"):
            raise ValueError(tr("Only a Battery trigger can use a rising threshold"))
        if self.event != "puck_unplugged" and self.repeat_minutes != Rule.repeat_minutes:
            raise ValueError(tr("Invalid rule"))
        if self.event == "puck_unplugged" and (
                self.action != "notify" or self.then or self.source != "all" or self.minimum
                or self.grip != "either" or self.branch_group):
            raise ValueError(tr("Puck unplugged requires Notify me without conditions."))
        if self.minimum and self.event in ("low", "lost"):
            raise ValueError(tr("The minimum battery condition requires pickup, dock or button events"))
        if self.event in ("pickup", "dock") and self.source == "usb":
            raise ValueError(tr("Dock events require a Puck"))
        if type(self.enabled) is not bool:
            raise ValueError(tr("Enabled must be true or false"))
        if self.first not in BUTTONS or self.second not in BUTTONS or self.first == self.second:
            raise ValueError(tr("Choose two different buttons"))
        for field, (lo, hi) in LIMITS.items():
            if field == "value":
                lo, hi = battery_limits(self.rising)
            v = getattr(self, field)
            if type(v) is not int or not lo <= v <= hi:
                raise ValueError(tr("{field} must be an integer from {lo} to {hi}", field=field, lo=lo, hi=hi))
        actions = self.actions
        if len(actions) > 8 or not all(isinstance(a, Action) for a in actions):
            raise ValueError(tr("Use one to eight actions"))
        if len(set(actions)) != len(actions):
            raise ValueError(tr("Remove duplicate actions"))

    @property
    def actions(self):
        return (Action(self.action, self.path, self.workspace), *self.then)

    @property
    def trigger(self):
        if self.event == "chord":
            return tr("Hold {first} + {second} for {seconds:g} s", first=self.first, second=self.second, seconds=self.hold_ms/1000)
        if self.event == "low":
            return battery_title(self.value, self.rising)
        if self.event == "pickup":
            return tr("Pickup · {grip}", grip=tr(GRIPS[self.grip]).lower())
        return tr(EVENTS[self.event])

    @property
    def target(self):
        return " → ".join(a.target for a in self.actions)

    def accepts(self, source):
        return (self.source == "all" or self.source == source
                or (self.source == "puck" and source in ("1", "2", "3", "4")))


LIMITS = {"minimum": (0, 100), "value": (1, 99), "hold_ms": (100, 60000), "dock_ms": (0, 60000),
          "settle_ms": (0, 10000), "window_ms": (250, 60000), "cooldown_ms": (0, 3600000),
          "repeat_minutes": (1, 1440)}


def battery_limits(rising):
    return (1, 100) if rising else LIMITS["value"]


def battery_title(value, rising):
    return (tr("Battery rises to {value}%", value=value) if rising else
            tr("Battery falls to {value}%", value=value))


def encode(mode, rules):
    rows = [asdict(rule) for rule in rules]
    for row in rows:
        if row["event"] != "puck_unplugged":
            del row["repeat_minutes"]
        if not row["name"]:
            del row["name"]
        if not row["branch_group"]:
            del row["branch_group"]
        if not row["rising"]:
            del row["rising"]
    return json.dumps([mode, rows])


def validate_groups(rules):
    groups = {}
    for rule in rules:
        if not rule.branch_group:
            continue
        fields = {"pickup": ("dock_ms", "settle_ms", "window_ms"),
                  "chord": ("first",), "low": ("value", "rising")}.get(rule.event, ())
        signature = (rule.name, rule.event, rule.enabled, rule.cooldown_ms, *(getattr(rule, f) for f in fields))
        if groups.setdefault(rule.branch_group, signature) != signature:
            raise ValueError(tr("Branches must share the same trigger settings."))


def decode(raw):
    """Keep pre-builder, single-action settings readable."""
    try:
        mode, rows = json.loads(raw)
        if mode in ("Off", "Preview", "Live") and isinstance(rows, list):
            rules = []
            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError(tr("Invalid rule"))
                row["then"] = tuple(Action(**a) for a in row.get("then", []))
                rules.append(Rule(**row))
            validate_groups(rules)
            return mode, rules
    except (TypeError, ValueError, RecursionError):
        pass
    return "Off", []


def export_rules(rules):
    """Portable programs omit machine-specific executable paths and the execution mode."""
    records = []
    for rule in rules:
        row = dict(event=rule.event, source=rule.source, enabled=rule.enabled, cooldown_ms=rule.cooldown_ms)
        if rule.name:
            row["name"] = rule.name
        if rule.branch_group:
            row["branch_group"] = rule.branch_group
        if rule.minimum:
            row["minimum"] = rule.minimum
        if rule.event == "pickup":
            row.update(grip=rule.grip, dock_ms=rule.dock_ms, settle_ms=rule.settle_ms, window_ms=rule.window_ms)
        elif rule.event == "puck_unplugged":
            row["repeat_minutes"] = rule.repeat_minutes
        elif rule.event == "low":
            row.update(value=rule.value)
            if rule.rising:
                row["rising"] = True
        elif rule.event == "chord":
            row.update(first=rule.first, second=rule.second, hold_ms=rule.hold_ms)
        row["actions"] = []
        for a in rule.actions:
            step = {"action": a.action}
            if a.action == "workspace":
                step["workspace"] = a.workspace
            row["actions"].append(step)
        records.append(row)
    return json.dumps(dict(version=1, rules=records), indent=2) + "\n"


def import_rules(raw, choose_program=None):
    doc = json.loads(raw)
    if (not isinstance(doc, dict) or set(doc) != {"version", "rules"}
            or type(doc["version"]) is not int or doc["version"] != 1
            or not isinstance(doc["rules"], list) or not 1 <= len(doc["rules"]) <= 100):
        raise ValueError(tr("Expected a version 1 file with 1–100 rules"))
    rules = []
    for row in doc["rules"]:
        if not isinstance(row, dict) or not {"event", "actions"} <= row.keys():
            raise ValueError(tr("Each rule requires an event and actions"))
        steps = row.pop("actions")
        if not isinstance(steps, list) or not 1 <= len(steps) <= 8:
            raise ValueError(tr("Use one to eight actions"))
        if set(row) & {"path", "workspace", "action", "then"}:
            raise ValueError(tr("Place actions in the actions list"))
        actions = []
        for item in steps:
            if not isinstance(item, dict) or not set(item) <= {"action", "workspace"}:
                raise ValueError(tr("Only built-in actions are allowed. Choose local apps on import."))
            if item.get("action") == "launch":
                if not choose_program:
                    raise ValueError(tr("Choose an executable locally"))
                item["path"] = choose_program()
            actions.append(Action(**item))
        rules.append(Rule(**row, **asdict(actions[0]), then=tuple(actions[1:])))
    validate_groups(rules)
    if len(set(rules)) != len(rules):
        raise ValueError(tr("Duplicate rules"))
    return rules


@dataclass(frozen=True)
class Reading:
    keys: int
    sample_time: float
    battery: int | None
    contact: str
    contact_since: float
    powered: bool
    source: str = "1"


def grip_matches(grip, keys):
    mask = {"left": LEFT, "right": RIGHT, "both": LEFT | RIGHT, "any": 0}
    if grip == "either":
        return bool(keys & (LEFT | RIGHT))
    return keys & mask[grip] == mask[grip]


class Session:
    """One continuous connection to a controller on a particular radio slot."""
    def __init__(self):
        self.dock = None
        self.armed_at = self.removed = None
        self.battery_reached = {}
        self.holds = {}
        self.previous = None

    def sample(self, now, r, rules):
        self.source = r.source
        docked = False
        if r.contact == "Docked":
            self.removed = None
            if r.powered:
                docked = self.dock is False
                if self.armed_at is None:
                    self.armed_at = now
                self.dock = True
            else:
                self.armed_at = None
        elif r.contact == "Undocked":
            if self.dock and self.armed_at is not None:
                duration = r.contact_since - self.armed_at
                self.removed = r.contact_since
                self.pending = [rule for rule in rules if rule.event == "pickup"
                                and rule.accepts(r.source) and duration >= rule.dock_ms / 1000]
            self.dock = False
            self.armed_at = None
            if self.removed is not None:
                for rule in tuple(self.pending):
                    age = r.sample_time - self.removed
                    if now - self.removed > (rule.settle_ms + rule.window_ms) / 1000:
                        self.pending.remove(rule)
                    elif age >= rule.settle_ms / 1000 and grip_matches(rule.grip, r.keys):
                        self.pending.remove(rule)
                        yield rule
                if not self.pending:
                    self.removed = None
        else:
            self.dock = self.armed_at = self.removed = None

        for rule in rules:
            if not rule.accepts(r.source):
                continue
            if rule.event == "low" and r.battery is not None:
                if rule.rising:
                    reached = r.battery >= rule.value
                    reset = r.battery <= max(0, rule.value - 3)
                else:
                    reached = r.battery <= rule.value
                    reset = r.battery >= min(100, rule.value + 3)
                previous = self.battery_reached.get(rule)
                if reached:
                    self.battery_reached[rule] = True
                    if previous is False:
                        yield rule
                elif reset or previous is None:
                    self.battery_reached[rule] = False
            elif rule.event == "chord":
                mask = (1 << BUTTONS[rule.first]) | (1 << BUTTONS[rule.second])
                if r.keys & mask != mask:
                    self.holds.pop(rule, None)
                elif self.previous is None:
                    self.holds[rule] = None
                else:
                    start = self.holds.setdefault(rule, r.sample_time)
                    if start is not None and r.sample_time - start >= rule.hold_ms / 1000:
                        self.holds[rule] = None
                        yield rule
            elif rule.event == "dock" and docked:
                yield rule
        self.previous = r.sample_time


class Engine:
    def __init__(self, rules):
        self.rules = [r for r in rules if r.enabled]
        self.puck_rules = [r for r in self.rules if r.event == "puck_unplugged"]
        self.puck_seen = False
        self.sessions = {}
        self.cooldown = {}
        self.matched = {}

    def step(self, now, readings, *, puck_present=None):
        fired = []
        self.matched.clear()
        # Only USB discovery can arm a reminder. Controller reports may stop while the controller sleeps.
        if puck_present is True:
            self.puck_seen = True
            for rule in self.puck_rules:
                self.cooldown.pop(rule, None)
        elif puck_present is False and self.puck_seen:
            fired.extend(r for r in self.puck_rules if now >= self.cooldown.get(r, 0))
        for source in self.sessions.keys() - readings.keys():
            session = self.sessions.pop(source)
            fired.extend(r for r in self.rules if r.event == "lost" and r.accepts(session.source))
        for source, reading in readings.items():
            if source not in self.sessions:
                self.sessions[source] = Session()
            for rule in self.sessions[source].sample(now, reading, self.rules):
                if not rule.minimum or (reading.battery is not None and reading.battery >= rule.minimum):
                    fired.append(rule)
                    self.matched.setdefault(rule, source)
        if not fired:
            return []
        # Dispatch simultaneous matches once each, in the order shown in the editor.
        result = []
        matches = set(fired)
        for rule in self.rules:
            if rule not in matches:
                continue
            matches.remove(rule)
            if now >= self.cooldown.get(rule, 0):
                delay = rule.repeat_minutes * 60 if rule.event == "puck_unplugged" else rule.cooldown_ms / 1000
                self.cooldown[rule] = now + delay
                result.append(rule)
        return result
