# SPDX-License-Identifier: GPL-3.0-only
"""Draggable visual programs for Triton automation rules."""
from i18n import mark, tr
from copy import deepcopy
from dataclasses import dataclass, field, replace
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from triton_automation import ACTIONS, BUTTONS, EVENTS, GRIPS, SOURCES, Action, Rule, battery_title

CONDITIONS = {"grip": mark("Grip contact"), "source": mark("Connection"), "battery": mark("Battery level")}
LABELS = {"with": mark("Combo branch"), "branch": mark("Branch"), **EVENTS, **CONDITIONS, **ACTIONS, "pickup": mark("Lift from Puck"), "dock": mark("Dock with power"),
          "chord": mark("Button combo"), "workspace": mark("Focus workspace"),
          "steam": mark("Steam Big Picture"), "wake": mark("Wake + Big Picture")}
GROUPS = [(mark("Rule triggers"), EVENTS, "left"), (mark("Conditions"), CONDITIONS, "right"),
          (mark("Actions"), ACTIONS, "third")]
WIDTH, HEIGHT = 254, 49
GAP, FORK = 24, 40
CENTER = Qt.AlignmentFlag.AlignCenter
LEFT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft


@dataclass
class Block:
    key: str
    values: dict = field(default_factory=dict)

    @property
    def title(self):
        k, v = self.key, self.values
        if k == "grip":
            return tr(GRIPS[v.get("grip", "either")])
        if k == "source":
            source = v.get("source", "puck")
            return tr(SOURCES[source], slot=source)
        if k == "battery":
            return tr("Battery ≥ {value}%", value=v.get("minimum", 20))
        if k == "puck_unplugged":
            return tr("Puck unplugged · {minutes} min", minutes=v.get("repeat_minutes", Rule.repeat_minutes))
        if k == "low":
            return battery_title(v.get("value", 15), v.get("rising", False))
        if k == "with":
            return tr("+ {button}  ·  {seconds:g} s", button=v["second"], seconds=v["hold_ms"]/1000)
        if k == "chord" and v.get("shared"):
            return tr("Hold {button}", button=v.get("first", "L4"))
        if k == "chord":
            return tr("{first} + {second} held", first=v.get("first", "L4"), second=v.get("second", "R4"))
        if k == "workspace":
            return tr("Focus workspace {workspace}", workspace=v.get("workspace", 1))
        if k == "launch":
            path = Path(v.get("path", ""))
            return tr("Launch {app}", app=path.name) if path.name else tr("Choose app")
        return {"pickup": tr("Lifted from Puck"), "dock": tr("Docked with power"),
                "steam": tr("Open Steam Big Picture")}.get(k, tr(LABELS[k]))


def check_order(blocks):
    if not blocks:
        return False
    last = -1
    seen = set()
    for b in blocks:
        rank = 0 if b.key in EVENTS else 1 if b.key in CONDITIONS else 2
        if rank < last or (rank == 0 and last >= 0) or (rank == 1 and b.key in seen):
            return False
        last = rank
        seen.add(b.key)
    if blocks[0].key == "puck_unplugged":
        return len(blocks) == 1 or (len(blocks) == 2 and blocks[1].key == "notify")
    if seen.intersection(EVENTS):
        if "grip" in seen and blocks[0].key != "pickup":
            return False
        if "battery" in seen and blocks[0].key in ("lost", "low"):
            return False
    return sum(b.key in ACTIONS for b in blocks) <= 8


@dataclass(eq=False)
class Stack:
    pos: QPointF
    blocks: list[Block]
    branches: list["Stack"] = field(default_factory=list)
    name: str = ""

    def summary(self):
        if not self.blocks:
            return self.name or tr("New rule"), tr("Add a trigger")
        head = self.blocks[0]
        name = self.name or head.title
        steps = [b.title for b in self.blocks if b.key in ACTIONS]
        if self.branches:
            steps = [tr("{count} branches", count=len(self.branches))]
        detail = " → ".join(steps) or tr("Add an action")
        if head.key not in EVENTS:
            detail = tr("Needs a trigger")
        elif self.name:
            detail = f"{head.title}  ·  {detail}"
        return name, detail

    def split(self):
        head = self.blocks[0]
        if head.key == "chord":
            head.values["shared"] = True
            marker = Block("with", {"second": head.values.pop("second", "R4"),
                                    "hold_ms": head.values.pop("hold_ms", 600)})
        else:
            marker = Block("branch")
        self.branches = [Stack(QPointF(), [marker, *self.blocks[1:]])]
        del self.blocks[1:]

    def path(self, lane, blocks=None):
        head = deepcopy(self.blocks[0])
        head.values.pop("shared", None)
        parts = lane.blocks if blocks is None else blocks
        if parts[0].key == "with":
            head.values.update(parts[0].values)
        return [head, *parts[1:]]

    def remove_branch(self, lane):
        self.branches.remove(lane)
        if len(self.branches) == 1:
            self.blocks = self.path(self.branches.pop())

    def layout(self):
        width = max(1, len(self.branches)) * (WIDTH + GAP) - GAP
        height = HEIGHT * len(self.blocks)
        left = self.pos.x() - (width - WIDTH) / 2
        if self.branches:
            for i, lane in enumerate(self.branches):
                lane.pos = QPointF(left + i * (WIDTH + GAP), self.pos.y() + height + FORK)
            height += FORK + HEIGHT * max(len(lane.blocks) for lane in self.branches)
        return QRectF(left, self.pos.y(), width, height)

    def compile_path(self, lane, group=0):
        if lane is self:
            return self.compile()
        rule = Stack(self.pos, self.path(lane)).compile()
        return replace(rule, branch_group=group, name=self.name)

    @classmethod
    def from_rule(cls, rule, pos):
        head = dict(enabled=rule.enabled, cooldown_ms=rule.cooldown_ms)
        if rule.event == "pickup":
            head.update(dock_ms=rule.dock_ms, settle_ms=rule.settle_ms, window_ms=rule.window_ms)
        if rule.event == "puck_unplugged":
            head["repeat_minutes"] = rule.repeat_minutes
        if rule.event == "low":
            head.update(value=rule.value, rising=rule.rising)
        if rule.event == "chord":
            head.update(first=rule.first, second=rule.second, hold_ms=rule.hold_ms)
        parts = [Block(rule.event, head)]
        if rule.source != "all":
            parts.append(Block("source", {"source": rule.source}))
        if rule.event == "pickup" and rule.grip != "any":
            parts.append(Block("grip", {"grip": rule.grip}))
        if rule.minimum:
            parts.append(Block("battery", {"minimum": rule.minimum}))
        for a in rule.actions:
            parts.append(Block(a.action, {"path": a.path, "workspace": a.workspace}))
        return cls(pos, parts, name=rule.name)

    def compile(self):
        if self.branches:
            raise ValueError(tr("Select a branch to simulate its actions."))
        if not self.blocks or self.blocks[0].key not in EVENTS:
            raise ValueError(tr("Connect each step to a trigger or remove it."))
        if not check_order(self.blocks):
            raise ValueError(tr("Place conditions after the trigger and before the actions."))
        head = self.blocks[0]
        opts = dict(head.values)
        if head.key == "pickup":
            opts["grip"] = "any"
        steps = []
        for b in self.blocks[1:]:
            if b.key == "grip":
                opts["grip"] = b.values.get("grip", "either")
            elif b.key == "source":
                opts["source"] = b.values.get("source", "puck")
            elif b.key == "battery":
                opts["minimum"] = b.values.get("minimum", 20)
            else:
                steps.append(Action(b.key, **b.values))
        if not steps:
            raise ValueError(tr("Add an action below the trigger."))
        return Rule(head.key, steps[0].action, path=steps[0].path, workspace=steps[0].workspace,
                    then=tuple(steps[1:]), name=self.name, **opts)


def color_for(key, theme):
    if key in ("with", "branch"):
        return theme.right
    return next(getattr(theme, attr) for _, group, attr in GROUPS if key in group)


def font(size, weight=700):
    f = QFont()
    f.setStyleName("")
    f.setItalic(False)
    f.setPixelSize(size)
    f.setWeight(QFont.Weight(weight))
    return f


def glyph(p, key, center, color):
    """Draw the same 20-unit instrument symbols in the library and rule."""
    p.save()
    p.translate(center - QPointF(10, 10))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(color), 1.55, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))

    def line(*points):
        p.drawPolyline([QPointF(x, y) for x, y in points])

    if key in ("pickup", "dock"):
        p.drawRoundedRect(QRectF(2, 14, 16, 4), 2, 2)
        top, bottom = (2, 11) if key == "pickup" else (11, 2)
        line((10, top), (10, bottom))
        line((6, 6.5), (10, top), (14, 6.5))
    elif key == "puck_unplugged":
        p.drawRoundedRect(QRectF(2, 15, 16, 4), 2, 2)
        line((10, 1), (10, 4))
        p.drawRoundedRect(QRectF(6, 4, 8, 5), 1, 1)
        for x in (8, 12):
            line((x, 9), (x, 12))
    elif key in ("low", "battery"):
        p.drawRoundedRect(QRectF(1, 5, 16, 10), 2, 2)
        line((19, 9), (19, 11))
        if key == "low":
            line((10, 7), (7, 10), (11, 10), (8, 13))
        else:
            for x in (4, 7.5, 11):
                line((x, 8), (x, 12))
    elif key in ("lost", "source"):
        for r in (7, 12):
            p.drawArc(QRectF(10-r, 16-r, 2*r, 2*r), 45*16, 90*16)
        p.drawEllipse(QPointF(10, 15), 1.3, 1.3)
        if key == "lost":
            line((2, 2), (18, 18))
    elif key == "branch":
        line((10, 2), (10, 9), (4, 9), (4, 16))
        line((10, 9), (16, 9), (16, 16))
    elif key in ("chord", "with"):
        for x, y in ((5.5, 13), (14.5, 7)):
            p.drawEllipse(QPointF(x, y), 4, 4)
    elif key in ("grip", "steam"):
        line((10, 5), (6, 4), (3, 6), (1, 15), (3, 17), (7, 13),
             (13, 13), (17, 17), (19, 15), (17, 6), (14, 4), (10, 5))
        if key == "grip":
            line((6, 8), (5, 11))
            line((14, 8), (15, 11))
        else:
            line((5, 9), (9, 9))
            line((7, 7), (7, 11))
            line((13, 10), (13, 10.3))
            line((15, 8), (15, 8.3))
    elif key in ("display", "wake"):
        p.drawRoundedRect(QRectF(1, 3, 18, 11), 2, 2)
        line((10, 14), (10, 17))
        line((6, 17), (14, 17))
    elif key == "workspace":
        for x in (2, 11):
            for y in (2, 11):
                p.drawRoundedRect(QRectF(x, y, 7, 7), 1, 1)
    elif key == "notify":
        line((10, 3), (6, 5), (5, 8), (5, 11), (3, 14), (17, 14),
             (15, 11), (15, 8), (14, 5), (10, 3), (10, 2))
        line((9, 17), (11, 17))
    elif key == "show":
        line((2, 4), (4, 10), (10, 13), (16, 10), (18, 4))
        line((10, 2), (10, 18))
    elif key == "launch":
        line((8, 4), (3, 4), (3, 17), (16, 17), (16, 12))
        line((11, 3), (17, 3), (17, 9))
        line((17, 3), (9, 11))
    p.restore()


def paint_step(p, theme, block, index, total, selected, running, unavailable, fork=False, filtered=False):
    key = block.key
    accent = theme.green if running else color_for(key, theme)
    stage = tr("WHEN") if key in EVENTS else tr("IF") if key in CONDITIONS else tr("THEN")
    if key in ("branch", "with"):
        stage = tr("BRANCH") if key == "branch" else tr("WITH")
    if unavailable:
        stage += "   /   " + tr("UNAVAILABLE")
        accent = theme.dim
    if not block.values.get("enabled", True):
        stage += "   /   " + tr("OFF")
    mid = HEIGHT / 2
    if selected or running:
        p.setPen(QPen(QColor(accent), 1))
        p.setBrush(QColor(theme.selected if selected else theme.control))
        p.drawRoundedRect(QRectF(1, 1, WIDTH-2, HEIGHT-2), 7, 7)
    elif index:
        p.setPen(QColor(theme.edge))
        p.drawLine(45, 0, WIDTH-12, 0)
    # Connect the center of each node to the next with a single directional rail.
    rail = QColor(theme.green if running else theme.soft)
    rail.setAlpha(195)
    p.setPen(QPen(rail, 1.6))
    if key in ("branch", "with"):
        p.drawLine(QPointF(21, 0), QPointF(21, mid-5))
    if index:
        p.drawLine(QPointF(21, 0), QPointF(21, mid-5))
        p.drawPolyline([QPointF(17, 4), QPointF(21, 8), QPointF(25, 4)])
    if index+1 < total or fork:
        p.drawLine(QPointF(21, mid+5), QPointF(21, HEIGHT))
    p.setBrush(QColor(accent))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(21, mid), 5, 5)
    if running or selected:
        p.setPen(QPen(QColor(accent), 1.3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(21, mid), 8, 8)
    glyph(p, key, QPointF(WIDTH-22, mid), accent)
    p.setPen(QColor(accent))
    p.setFont(font(10))
    p.drawText(QRectF(40, 6, WIDTH-76, 15), LEFT, stage)
    p.setPen(QColor(theme.dim if unavailable else theme.text))
    p.setFont(font(14))
    title = block.title
    if key == "branch":
        title = tr("Match filters") if filtered else tr("Every match")
        if total == 1:
            title = tr("Drop steps below")
    elide = Qt.TextElideMode.ElideRight
    if key == "puck_unplugged":
        # Keep the interval visible even when a translated trigger name is long.
        elide = Qt.TextElideMode.ElideMiddle
    if key in ("puck_unplugged", "lost") and p.fontMetrics().horizontalAdvance(title) > WIDTH-78:
        p.setFont(font(12))
    p.drawText(QRectF(40, 20, WIDTH-78, 21), LEFT,
               p.fontMetrics().elidedText(title, elide, WIDTH-78))


class Palette(QWidget):
    """The mouse grab stays on the original widget throughout a cross-panel drag."""
    def __init__(self, board):
        super().__init__()
        self.board = board
        self.entries, self.headers = {}, []
        self.pressed = self.hovered = None
        y = 0
        for title, keys, attr in GROUPS:
            self.headers.append((y, title, attr))
            y += 34
            for k in keys:
                if k == "wake":  # Legacy combined action, retained for saved rules.
                    continue
                self.entries[k] = QRectF(8, y, 212, 35)
                y += 36
            y += 8
        self.setFixedSize(222, y)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def key_at(self, pos):
        return next((k for k, rect in self.entries.items() if rect.contains(pos)), None)

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            key = self.key_at(event.pos())
            if key and not self.pressed:
                tip = self.board.unavailable.get(key, tr(LABELS[key]) + "\n" + tr("Drag this step onto the rule canvas."))
                QToolTip.showText(event.globalPos(), tip, self, self.entries[key].toAlignedRect())
                return True
        return super().event(event)

    def paintEvent(self, event):
        t = self.board.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(font(11))
        for y, title, attr in self.headers:
            p.setPen(QColor(getattr(t, attr)))
            heading = p.fontMetrics().elidedText(tr(title).upper(), Qt.TextElideMode.ElideRight, 175)
            p.drawText(QRectF(16, y, 175, 34), LEFT, heading)
            p.setPen(QColor(t.edge))
            p.drawLine(28+p.fontMetrics().horizontalAdvance(heading), y+17, 208, y+17)
        p.setFont(font(13, 400))
        for key, rect in self.entries.items():
            disabled = key in self.board.unavailable
            if disabled:
                p.save()
                p.setPen(QColor(t.dim))
                p.setBrush(Qt.BrushStyle.NoBrush)
                center = QPointF(rect.right()-13, rect.center().y())
                p.drawEllipse(center, 6, 6)
                p.setFont(font(10))
                p.drawText(QRectF(center.x()-6, center.y()-6, 12, 12), CENTER, "i")
                p.restore()
            elif self.hovered == key:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(t.control))
                p.drawRoundedRect(rect, 6, 6)
                p.setBrush(QColor(t.soft))
                for x in (-15, -11):
                    for y in (-4, 0, 4):
                        p.drawEllipse(QPointF(rect.right()+x, rect.center().y()+y), 1, 1)
            glyph(p, key, QPointF(26, rect.center().y()), t.dim if disabled else color_for(key, t))
            p.setPen(QColor(t.dim if disabled else t.text))
            title = tr(LABELS[key])
            width = int(rect.width()-59)
            p.save()
            if key == "lost" and p.fontMetrics().horizontalAdvance(title) > width:
                p.setFont(font(12, 400))
            text = p.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, width)
            p.drawText(rect.adjusted(36, 0, -23, 0), LEFT, text)
            p.restore()
        p.end()

    def leaveEvent(self, event):
        self.hovered = None
        if not self.pressed:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            key = self.key_at(event.position())
            if key in self.board.unavailable:
                self.board.message.emit(self.board.unavailable[key])
            elif key:
                self.pressed = key
                self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        hover = self.key_at(event.position())
        if self.hovered != hover:
            self.hovered = hover
            if not self.pressed:
                self.setCursor(Qt.CursorShape.WhatsThisCursor if hover in self.board.unavailable
                               else Qt.CursorShape.OpenHandCursor)
            self.update()
        if self.pressed:
            point = self.board.mapFromGlobal(event.globalPosition())
            if self.board.dragging or self.board.rect().contains(point.toPoint()):
                self.board.drag_new(self.pressed, point)

    def mouseReleaseEvent(self, event):
        if self.pressed and event.button() == Qt.MouseButton.LeftButton:
            self.pressed = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if self.board.dragging:
                self.board.drop(self.board.mapFromGlobal(event.globalPosition()))



class Board(QWidget):
    selection = Signal()
    changed = Signal()
    message = Signal(str)
    remove_hover = Signal(bool)

    def __init__(self, theme, unavailable):
        super().__init__()
        self.theme = theme
        self.unavailable = unavailable
        self.stacks = []
        self.active = None
        self.remove_target = None
        self.over_remove = False
        self.selected = self.dragging = self.snap = self.press = self.playing = None
        self.scale = 1.
        self.offset = QPointF()
        self.undo_log, self.redo_log = [], []
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.fitted = False
        self.setMinimumSize(320, 210)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMouseTracking(True)

    def snapshot(self):
        return deepcopy((self.stacks, self.active))

    def restore(self, snapshot):
        self.stacks, self.active = snapshot
        self.select((self.active, 0) if self.has_trigger() else None)
        if self.fitted or not self.has_trigger():
            self.fit()

    def has_trigger(self):
        return self.active is not None and bool(self.active.blocks)

    def visible_roots(self):
        return [self.active] if self.has_trigger() and self.active is not self.dragging else []

    def record(self, before=None):
        self.undo_log.append(self.snapshot() if before is None else before)
        self.undo_log = self.undo_log[-50:]
        self.redo_log.clear()

    def undo(self, redo=False):
        src, dst = (self.redo_log, self.undo_log) if redo else (self.undo_log, self.redo_log)
        if src and not self.dragging and not self.press:
            dst.append(self.snapshot())
            self.restore(src.pop())
            self.changed.emit()

    def select(self, item):
        if item:
            self.active = self.root(item[0])
        self.selected = item
        self.selection.emit()
        self.update()

    def load(self, rules, positions=()):
        self.active = None
        self.stacks.clear()
        self.append_rules(rules, positions)
        self.select((self.stacks[0], 0) if self.stacks else None)

    def append_rules(self, rules, positions=()):
        groups = {}
        for i, rule in enumerate(rules):
            point = QPointF(*positions[i]) if i < len(positions) else self.free_pos()
            stack = Stack.from_rule(rule, point)
            if rule.branch_group:
                stack.split()
                root = groups.get(rule.branch_group)
                if root is not None:
                    if root.blocks != stack.blocks or root.name != stack.name:
                        raise ValueError(tr("Branches must share the same trigger settings."))
                    root.branches.extend(stack.branches)
                    root.layout()
                    continue
                groups[rule.branch_group] = stack
            self.stacks.append(stack)
        for root in groups.values():
            if len(root.branches) == 1:
                root.blocks = root.path(root.branches.pop())

    def root(self, stack):
        return next((s for s in self.stacks if stack in s.branches), stack)

    def parts(self, stack):
        stack.layout()
        return [stack, *stack.branches]

    def add_branch(self):
        if not self.selected or self.dragging or self.press:
            return
        root = self.root(self.selected[0])
        if root.blocks[0].key not in EVENTS or root.blocks[0].key == "puck_unplugged":
            return
        head = root.blocks[0]
        if head.key == "chord":
            used = {head.values.get("first", "L4")}
            if not root.branches:
                used.add(head.values.get("second", "R4"))
            used.update(lane.blocks[0].values["second"] for lane in root.branches)
            second = next((key for key in BUTTONS if key not in used), None)
            if second is None:
                self.message.emit(tr("Every second button already has a branch."))
                return
            marker = Block("with", {"second": second, "hold_ms": head.values.get("hold_ms", 600)})
        else:
            marker = Block("branch")
        self.record()
        if not root.branches:
            root.split()
        lane = Stack(QPointF(), [marker])
        root.branches.append(lane)
        self.select((lane, 0))
        self.fit()
        self.changed.emit()
        self.message.emit(tr("Drag an action below the new branch. Every matching branch runs."))

    def focus_rule(self, stack):
        if self.dragging or self.press or (stack is not None and stack not in self.stacks):
            return
        self.active = stack
        self.select((stack, 0) if self.has_trigger() else None)
        self.fit()

    def move_rule(self, old, new):
        if self.dragging or self.press or old == new or not (
                0 <= old < len(self.stacks) and 0 <= new < len(self.stacks)):
            return
        self.record()
        stack = self.stacks.pop(old)
        self.stacks.insert(new, stack)
        self.focus_rule(stack)
        self.changed.emit()
        self.message.emit(tr("Apply to save the new rule order."))

    def delete_rule(self, stack):
        if self.dragging or self.press or stack not in self.stacks:
            return
        self.record()
        row = self.stacks.index(stack)
        self.stacks.pop(row)
        self.focus_rule(self.stacks[min(row, len(self.stacks)-1)] if self.stacks else None)
        self.changed.emit()
        self.message.emit(tr("Removed from the draft. Undo restores the rule and all its branches."))

    @staticmethod
    def free_pos():
        return QPointF(34, 48)

    def reveal(self, stack, idx):
        xy = (stack.pos+QPointF(0, idx*HEIGHT))*self.scale+self.offset
        if xy.x()<0 or xy.y()<0 or xy.x()+WIDTH*self.scale>self.width() or xy.y()+HEIGHT*self.scale>self.height():
            self.offset += QPointF((self.width()-WIDTH*self.scale)/2, self.height()/2)-xy
        self.update()

    def delete(self):
        if not self.selected or self.dragging or self.press:
            return
        stack, i = self.selected
        root = self.root(stack)
        if stack is root and (len(stack.blocks) == 1 or (i == 0 and stack.blocks[0].key in EVENTS)):
            self.delete_rule(root)
            return
        self.record()
        if stack is not root and i == 0:
            root.remove_branch(stack)
            root.layout()
            self.select((root, 0))
        else:
            stack.blocks.pop(i)
            self.select((stack, min(i, len(stack.blocks)-1)))
        self.changed.emit()

    def zoom(self, factor, anchor=None):
        self.fitted = False
        anchor = anchor or QPointF(self.rect().center())
        before = self.world(anchor)
        self.scale = max(.48, min(1.6, self.scale*factor))
        self.offset = anchor-before*self.scale
        self.update()

    def resizeEvent(self, event):
        if self.fitted and not self.dragging and not self.press:
            self.fit()

    def fit(self):
        self.fitted = self.has_trigger()
        self.scale, self.offset = 1., QPointF()
        if self.fitted:
            box = self.active.layout()
            self.scale = min(1.4, (self.width()-48)/box.width(), (self.height()-48)/box.height())
            self.offset = QPointF(self.rect().center()) - box.center()*self.scale
        self.update()

    def world(self, p):
        return (p-self.offset)/self.scale

    def hit(self, pos):
        xy = self.world(pos)
        for s in reversed([part for root in self.visible_roots() for part in self.parts(root)]):
            local = xy-s.pos
            if 0 <= local.x() < WIDTH and 0 <= local.y() < len(s.blocks)*HEIGHT:
                return s, int(local.y()//HEIGHT)

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip and not self.dragging:
            item = self.hit(QPointF(event.pos()))
            if item:
                stack, index = item
                reason = self.unavailable.get(stack.blocks[index].key)
                if reason:
                    top = (stack.pos + QPointF(0, index*HEIGHT)) * self.scale + self.offset
                    rect = QRectF(top.x(), top.y(), WIDTH*self.scale, HEIGHT*self.scale)
                    QToolTip.showText(event.globalPos(), reason, self, rect.toAlignedRect())
                    return True
        return super().event(event)

    def drag_new(self, key, point):
        if not self.dragging:
            self.before = self.snapshot()
            self.dragging = Stack(QPointF(), [Block(key)])
            if key == "puck_unplugged" and not self.has_trigger():
                self.dragging.blocks.append(Block("notify"))
            self.delta = QPointF(45, HEIGHT/2)
        self.move_drag(point)

    def update_remove_hover(self, point=None):
        target = self.remove_target
        hovered = (point is not None and target is not None and target.isVisible()
                   and target.rect().contains(target.mapFromGlobal(self.mapToGlobal(point)).toPoint()))
        if hovered != self.over_remove:
            self.over_remove = hovered
            self.remove_hover.emit(hovered)

    def cancel_drag(self):
        self.update_remove_hover()
        self.press = None
        if self.dragging:
            self.dragging = self.snap = None
            self.restore(self.before)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def move_drag(self, point):
        drag = self.dragging
        drag.pos = self.world(point)-self.delta
        self.snap = None
        self.best = 1e9
        if drag.branches:
            self.update()
            return
        for root in self.visible_roots():
            root.layout()
            for s in root.branches or [root]:
                self.snap_to(root, s, drag)
        self.update()

    def snap_to(self, root, s, drag):
        for i in range(1 if s is not root else 0, len(s.blocks)+1):
            anchor = s.pos+QPointF(0, HEIGHT*(i if i else -len(drag.blocks)))
            d = drag.pos-anchor
            score = abs(d.x())*.2 + abs(d.y())
            if abs(d.x()) < WIDTH*.63 and abs(d.y()) < 35 and score < self.best:
                parts = s.blocks[:i]+drag.blocks+s.blocks[i:]
                if check_order(parts if root is s else root.path(s, parts)):
                    self.snap, self.best = (s, i), score

    def drop(self, point):
        self.move_drag(point)
        drag = self.dragging
        self.dragging = None
        inside = self.rect().contains(point.toPoint())
        trigger = drag.blocks[0].key in EVENTS
        if not inside or (not self.snap and drag is not self.active and (self.has_trigger() or not trigger)):
            self.snap = None
            self.restore(self.before)
            if inside:
                self.message.emit(tr("Choose New rule to add another trigger.") if trigger else
                                  tr("Snap the step to a valid position.") if self.has_trigger() else
                                  tr("Drag a trigger onto the canvas first."))
            return
        self.record(self.before)
        if self.snap:
            s, i = self.snap
            s.blocks[i:i] = drag.blocks
            self.select((s, i))
        else:
            if self.active is None:
                self.stacks.append(drag)
            elif self.active is not drag:
                drag.name = self.active.name
                self.stacks[self.stacks.index(self.active)] = drag
            drag.layout()
            self.select((drag, 0))
        self.snap = None
        if self.fitted and self.active.branches:
            self.fit()
        self.changed.emit()
        self.update()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus()
        pos = event.position()
        item = self.hit(pos)
        self.press = pos, item, QPointF(self.offset)
        self.select(item)
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        pos = event.position()
        if not self.press:
            self.setCursor(Qt.CursorShape.OpenHandCursor if self.hit(pos) else Qt.CursorShape.SizeAllCursor)
            return
        start, item, offset = self.press
        if not item:
            self.fitted = False
            self.offset = offset+pos-start
            self.update()
            return
        if not self.dragging and (start-pos).manhattanLength() < 5:
            return
        self.update_remove_hover(pos)
        if not self.dragging:
            # Preserve the original lane and index even when dragging a whole connected tail.
            self.before, self.drag_source = deepcopy(((self.stacks, self.active), item))
            s, i = item
            root = self.root(s)
            if i == 0:
                self.dragging = root
                self.selected = None
                self.delta = self.world(start)-root.pos
                self.move_drag(pos)
                return
            # Drag a connected tail. Shift isolates an individual non-event block.
            end = i+1 if i and event.modifiers() & Qt.KeyboardModifier.ShiftModifier else len(s.blocks)
            self.dragging = Stack(s.pos+QPointF(0, i*HEIGHT), s.blocks[i:end])
            del s.blocks[i:end]
            self.selected = None
            self.delta = self.world(start)-self.dragging.pos
        self.move_drag(pos)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self.dragging and self.press:
            self.update_remove_hover(event.position())
            if self.over_remove:
                self.update_remove_hover()
                self.dragging = self.snap = self.press = None
                self.stacks, self.active = self.before
                self.selected = self.drag_source
                self.delete()
            else:
                self.drop(event.position())
        self.press = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, event):
        self.zoom(1.12**(event.angleDelta().y()/120), event.position())

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Backspace:
            if not event.isAutoRepeat():
                self.delete()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(self.theme.bg))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.has_trigger() and not self.dragging:
            p.setPen(QColor(self.theme.text))
            p.setFont(font(20))
            p.drawText(self.rect().translated(0, -30), CENTER, tr("Create a rule"))
            p.setPen(QColor(self.theme.soft))
            p.setFont(font(14, 400))
            p.drawText(self.rect().translated(0, 6), CENTER, tr("Drag a trigger here from Step library,"))
            p.drawText(self.rect().translated(0, 28), CENTER, tr("then add the actions to run."))
        p.translate(self.offset)
        p.scale(self.scale, self.scale)
        if self.over_remove:
            # Show which step will be removed, without the dragged tail covering the canvas.
            roots, selection = [self.before[1]], self.drag_source
        else:
            roots = self.visible_roots() + ([self.dragging] if self.dragging else [])
            selection = self.selected
        for root in roots:
            root.layout()
            if not root.branches:
                continue
            p.save()
            p.setPen(QPen(QColor(self.theme.soft), 1.8))
            x, y = root.pos.x()+21, root.pos.y()+HEIGHT
            p.drawLine(QPointF(x, y), QPointF(x, y+FORK/2))
            p.drawLine(QPointF(root.branches[0].pos.x()+21, y+FORK/2),
                       QPointF(root.branches[-1].pos.x()+21, y+FORK/2))
            for lane in root.branches:
                target = lane.pos+QPointF(21, 0)
                p.drawLine(target-QPointF(0, FORK/2), target)
                p.drawPolyline([target-QPointF(4, 10), target-QPointF(0, 6), target-QPointF(-4, 10)])
            p.setBrush(QColor(self.theme.left))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(x, y+FORK/2), 4, 4)
            p.restore()
        for s in [part for root in roots for part in self.parts(root)]:
            p.save()
            p.translate(s.pos)
            if s is self.dragging:
                p.setOpacity(.86)
            p.setPen(QPen(QColor(self.theme.edge), 1))
            p.setBrush(QColor(self.theme.panel))
            p.drawRoundedRect(QRectF(0, 0, WIDTH, HEIGHT*len(s.blocks)), 8, 8)
            if not self.root(s).blocks[0].values.get("enabled", True):
                p.setOpacity(.55)
            for i, block in enumerate(s.blocks):
                paint_step(p, self.theme, block, i, len(s.blocks),
                           selection == (s, i), self.playing == (s, i),
                           block.key in self.unavailable, bool(s.branches),
                           len(s.blocks) > 1 and s.blocks[1].key in CONDITIONS)
                p.translate(0, HEIGHT)
            p.restore()
        if self.snap and not self.over_remove:
            s, i = self.snap
            a = s.pos + QPointF(0, i*HEIGHT)
            p.setPen(QPen(QColor(self.theme.left), 3))
            p.drawLine(a, a+QPointF(WIDTH, 0))
            p.setBrush(QColor(self.theme.left))
            p.drawEllipse(a, 3, 3)
        p.end()
