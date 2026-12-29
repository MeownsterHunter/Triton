# SPDX-License-Identifier: GPL-3.0-only
"""Triton automation editor and desktop actions."""
from collections import deque
from datetime import datetime
import json
import os
import ctypes
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, Qt, QUrl, QTimer, Signal
from PySide6.QtGui import QActionGroup, QDesktopServices, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QListWidget,
    QPushButton, QSpinBox, QSystemTrayIcon, QVBoxLayout, QWidget, QScrollArea, QMenu, QFrame, QSizePolicy,
)

from blocks import Board, Palette, Stack, LABELS, CONDITIONS, color_for
from triton_automation import (
    ACTIONS, BUTTONS, EVENTS, GRIPS, LIMITS, SOURCES, Action, Engine, Rule,
    battery_limits, decode, encode, export_rules, import_rules,
)

CONFIG = "automation/v1"
WINDOWS = sys.platform == "win32"
PERMISSIONS = {
    "Display": ("Wake the display while the computer is running", {"display", "wake"}),
    "Steam": ("Open Steam Big Picture", {"steam", "wake"}),
    "Apps": ("Launch applications you select", {"launch"}),
    "Triton": ("Show notifications and bring Triton forward", {"show", "notify"}),
}


def executable(path):
    return (Path(path).is_absolute() and Path(path).is_file() and os.access(path, os.X_OK)
            and (sys.platform != "win32" or path.lower().endswith(".exe")))


def hyprland():
    return sys.platform == "linux" and bool(os.getenv("HYPRLAND_INSTANCE_SIGNATURE"))


class Automations:
    def __init__(self, window, *, smoke_test=False):
        self.window = window
        self.tray = self.editor = self.engine = self.draft = None
        self.history = deque(maxlen=12)
        self.pending = {}
        self.allowed = set()
        if WINDOWS:
            for key in PERMISSIONS:
                flag = window.settings.value("permissions/" + key, 0)
                if str(flag).lower() in ("1", "true"):
                    self.allowed.add(key)
        if smoke_test:
            self.apply("Off", [])
        else:
            self.apply(*decode(window.settings.value(CONFIG, "")))

    def forbidden(self, action):
        if WINDOWS:
            for name, (description, actions) in PERMISSIONS.items():
                if action in actions and name not in self.allowed:
                    return description
        return ""

    def permissions(self):
        dialog = QDialog(self.editor or self.window)
        dialog.setWindowTitle("Automation permissions")
        box = QVBoxLayout(dialog)
        box.addWidget(QLabel("Allow live rules to perform these actions on this PC."))
        choices = {}
        for key, (title, _) in PERMISSIONS.items():
            check = choices[key] = QCheckBox(title)
            check.setChecked(key in self.allowed)
            box.addWidget(check)
        box.addWidget(QLabel("Changing permissions pauses live actions until you apply Live again."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        box.addWidget(buttons)
        if dialog.exec():
            self.set_permissions({k for k, c in choices.items() if c.isChecked()})
        dialog.deleteLater()

    def set_permissions(self, allowed):
        if self.allowed == allowed:
            return
        if self.mode == "Live":
            self.apply("Preview", self.rules)
            self.window.settings.setValue(CONFIG, encode(self.mode, self.rules))
        self.allowed = allowed
        for key in PERMISSIONS:
            self.window.settings.setValue("permissions/" + key, int(key in allowed))
        self.window.settings.sync()
        if self.editor:
            self.editor.mode.setCurrentText(self.mode)
            self.editor.status()
            self.editor.tell("Permissions saved. Review the rule before applying Live.")

    def cancel_pending(self):
        for job, _ in self.pending.values():
            job.stop()
        self.pending.clear()

    def apply(self, mode, rules):
        self.cancel_pending()
        if mode == "Live":
            for action in (a for rule in rules if rule.enabled for a in rule.actions):
                reason = platform_limit(action.action)
                if reason or self.forbidden(action.action):
                    mode = "Preview"
                    self.history.appendleft("Live actions blocked. " + (reason or "Review Automation permissions."))
                    break
        self.mode, self.rules = mode, list(rules)
        self.engine = None
        if mode != "Off" and any(r.enabled for r in rules):
            self.engine = Engine(rules)

    def show_window(self):
        if self.window.isMinimized():
            self.window.showNormal()
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def wake_display(self):
        if sys.platform == "win32":
            # Reset the display idle timer once. Do not hold a power request.
            return bool(ctypes.windll.kernel32.SetThreadExecutionState(0x00000002))
        if hyprland():
            return QProcess.startDetached("/usr/bin/hyprctl", [
                "dispatch", 'hl.dsp.dpms({action="on"})'
            ])[0]
        return False

    def perform(self, rule):
        if any(self.forbidden(a.action) for a in rule.actions):
            return False
        for action in rule.actions:
            if not self.dispatch(action, rule.trigger):
                return False
        return True

    def dispatch(self, rule, title):
        if self.forbidden(rule.action):
            return False
        if rule.action == "display":
            return self.wake_display()
        if rule.action == "notify":
            if self.tray and self.tray.isVisible() and QSystemTrayIcon.supportsMessages():
                self.tray.showMessage("Triton", title)
            else:
                self.window.setWindowTitle("Triton  •  " + title)
            return True
        if rule.action == "show":
            self.show_window()
            return True
        if rule.action in ("steam", "wake"):
            if rule.action == "wake" and not self.wake_display():
                return False
            return QDesktopServices.openUrl(QUrl("steam://open/bigpicture"))
        if rule.action == "launch" and executable(rule.path):
            return QProcess.startDetached(rule.path, [])[0]
        if rule.action == "workspace" and hyprland():
            return QProcess.startDetached("/usr/bin/hyprctl", [
                "dispatch", f"hl.dsp.focus({{workspace={rule.workspace}}})"
            ])[0]
        return False

    def record(self, result, rule):
        self.history.appendleft(f"{datetime.now():%H:%M:%S}   {result}   ·   {rule.trigger} → {rule.target}")
        if self.editor:
            self.editor.refresh_history()
            self.editor.flash(rule)

    def finish(self, rule, result):
        if rule in self.pending:
            job, _ = self.pending.pop(rule)
            job.stop()
            self.record(result, rule)

    def step(self, now, readings):
        if self.engine is None:
            return
        for rule, (_, source) in list(self.pending.items()):
            if rule.event == "pickup" and (source not in readings or readings[source].contact == "Docked"):
                self.finish(rule, "Cancelled")
        for rule in self.engine.step(now, readings):
            result = "Preview"
            if self.mode == "Live":
                try:
                    if hyprland() and any(a.action in ("display", "workspace", "wake") for a in rule.actions):
                        from hypr_actions import HyprActions
                        if rule in self.pending:
                            continue
                        job = HyprActions(self.window, rule, self.dispatch)
                        self.pending[rule] = job, self.engine.matched.get(rule)
                        job.finished.connect(lambda outcome, r=rule: self.finish(r, outcome))
                        job.advance()
                        continue
                    result = "Sent" if self.perform(rule) else "Unavailable"
                except (OSError, ValueError, RuntimeError):
                    result = "Failed"
            self.record(result, rule)

    def open(self):
        if self.editor is None:
            self.editor = Editor(self)
            self.editor.finished.connect(self.closed)
        self.editor.show()
        self.editor.raise_()
        self.editor.activateWindow()

    def closed(self, *_):
        if self.editor is None:
            return
        self.editor.stop_test()
        self.editor.board.cancel_drag()
        self.draft = None
        if self.editor.dirty:
            self.draft = self.editor.board.snapshot(), self.editor.mode.currentText()
        self.editor.deleteLater()
        self.editor = None


def choose_app(parent):
    path, _ = QFileDialog.getOpenFileName(parent, "Choose a local application")
    if not path or not executable(path):
        raise ValueError("Choose a local executable to use this action.")
    return path


def platform_limit(key):
    if key == "workspace" and not hyprland():
        if WINDOWS:
            return "Triton can switch Hyprland workspaces on Linux. It can’t switch Windows virtual desktops yet."
        return "Triton needs Hyprland on Linux to switch workspaces."
    if key in ("wake", "display") and not (WINDOWS or hyprland()):
        return "Wake display requires Windows or Hyprland on Linux."
    return ""


def live_warning(reason):
    return f"{reason} Remove this step or disable its rule before going Live."


def combo(options):
    box = QComboBox()
    for key, text in options.items():
        box.addItem(text, key)
    return box


POSITIONS = "automation/layout"


def button(text, callback, tooltip=""):
    item = QPushButton(text)
    item.setAutoDefault(False)
    item.setCursor(Qt.CursorShape.PointingHandCursor)
    item.clicked.connect(lambda: callback())
    if tooltip:
        item.setToolTip(tooltip)
    return item


def label(text, style=""):
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setObjectName(style)
    return item


def row(*items):
    layout = QHBoxLayout()
    layout.setSpacing(7)
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout


def panel():
    frame = QFrame()
    frame.setObjectName("side")
    box = QVBoxLayout(frame)
    box.setContentsMargins(16, 17, 16, 15)
    box.setSpacing(11)
    return frame, box


HELP = {
    "with": "Hold this button together with the shared first button. Each branch has its own hold time.",
    "branch": "Drag conditions and actions below this branch. Without conditions it runs on every match.",
    "pickup": "Starts when the controller leaves a powered Puck. Grip contact is optional.",
    "dock": "Puck contact and a fresh reading of at least 4 V confirm docking.",
    "lost": "Includes sleep and interrupted reports.",
    "low": "Runs once when charge reaches or passes the percentage in the selected direction.",
    "chord": "Hold both buttons on the same controller. Steam still receives them.",
    "grip": "Attach under Lift from Puck. Left or right also matches both hands.",
    "source": "A slot number matches that slot on any connected Puck. Remove this step to allow any connection.",
    "battery": "Requires a fresh reading when the event occurs. Use with pickup, docking or button holds.",
    "workspace": "Requests focus on a numbered Hyprland workspace.",
    "notify": "Shows a desktop alert or updates the window title if alerts are unavailable.",
    "display": "Requests display wake. The computer must be running.",
    "steam": "Opens Steam in Big Picture mode using the Steam URI.",
    "wake": "Requests display wake, then opens Steam in Big Picture mode.",
    "launch": "Choose a local executable. Exported files omit its path.",
    "show": "Restores the Triton window and requests focus.",
}


class ModeSelector(QPushButton):
    """The selection belongs to the draft until Apply succeeds."""
    currentTextChanged = Signal(str)
    choices = {
        "Off": ("Ignore all triggers", "Keep your rules saved without checking for matches."),
        "Preview": ("Log matches, skip actions", "Use the controller to check real matches in Activity. No actions run."),
        "Live": ("Run matching rules", "Run enabled rules when the controller matches their triggers and conditions."),
    }

    def __init__(self, current):
        super().__init__()
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        menu = QMenu(self)
        menu.setObjectName("modeMenu")
        self.group = QActionGroup(self)
        self.options = {}
        for name, (description, detail) in self.choices.items():
            action = menu.addAction(f"{name}\t{description}")
            action.setData(name)
            action.setToolTip(detail)
            action.setCheckable(True)
            self.group.addAction(action)
            self.options[name] = action
        self.setMenu(menu)
        self.group.triggered.connect(lambda action: self.setCurrentText(action.data()))
        self.setCurrentText(current)

    def currentText(self):
        return self.text()

    def setCurrentText(self, name):
        if name == self.text():
            return
        self.options[name].setChecked(True)
        self.setText(name)
        self.setAccessibleName(f"Automation mode, {name}")
        self.setToolTip(self.choices[name][1])
        self.currentTextChanged.emit(name)


class Editor(QDialog):
    def __init__(self, owner):
        super().__init__(owner.window)
        self.owner = owner
        self.setWindowTitle("Triton  •  Automation Studio")
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setMinimumSize(924, 580)
        area = self.screen().availableGeometry()
        self.resize(min(1250, area.width()-60), min(826, area.height()-66))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        t = owner.window.theme
        self.setStyleSheet(f"""
            QWidget {{ background:{t.bg}; color:{t.text}; font-size:13px; }}
            QFrame#side {{ background:{t.panel}; border:1px solid {t.edge}; border-radius:12px; }}
            QLabel,QCheckBox {{ background:transparent; }}
            QLabel#title {{ font-size:20px; font-weight:700; }}
            QLabel#section {{ font-size:15px; font-weight:700; }}
            QLabel#muted {{ font-size:12px; color:{t.soft}; }}
            QLabel#state {{ color:{t.selected_text}; font-weight:700; }}
            QMenu#modeMenu {{ background:{t.panel}; color:{t.text}; border:1px solid {t.control_edge}; padding:5px; }}
            QMenu#modeMenu::item {{ padding:9px 14px 9px 28px; border-radius:5px; }}
            QMenu#modeMenu::item:selected {{ background:{t.selected}; color:{t.selected_text}; }}
            QPushButton,QComboBox,QSpinBox {{ background:{t.control}; color:{t.control_text};
                border:1px solid {t.control_edge}; border-radius:7px; padding:7px 10px; min-height:17px; }}
            QPushButton:hover,QComboBox:focus,QSpinBox:focus {{ border-color:{t.focus_edge}; color:{t.text}; }}
            QPushButton#primary {{ background:{t.left}; color:{'#fff' if t.light else '#08161c'};
                border-color:{t.left}; font-weight:700; padding:7px 16px; }}
            QPushButton#test {{ background:{t.selected}; color:{t.selected_text}; border-color:{t.selected_edge}; font-weight:700; }}
            QPushButton:disabled {{ color:{t.dim}; background:{t.panel}; border-color:{t.edge}; }}
            QListWidget {{ background:{t.panel}; border:none; }}
            QListWidget::item {{ padding:3px 0px; font-size:12px; }}
            QScrollArea, QScrollArea > QWidget > QWidget {{ border:0; background:{t.panel}; }}
            QScrollBar:vertical {{ width:8px; background:{t.panel}; }}
            QScrollBar::handle:vertical {{ background:{t.control_edge}; min-height:22px; border-radius:4px; }}
            QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{ height:0; }}
        """)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.advance)
        self.board = Board(t, {k: reason for k in ACTIONS if (reason := platform_limit(k))})
        self.board.selection.connect(self.inspect)
        self.board.changed.connect(self.changed)
        self.board.message.connect(self.tell)
        self.mode = ModeSelector(owner.mode)
        self.mode.currentTextChanged.connect(self.mode_changed)
        self.apply_button = button("Apply", self.save, "Save all rules and activate the selected mode")
        self.apply_button.setObjectName("primary")
        self.undo_button = button("Undo", self.board.undo, "Ctrl+Z")
        self.redo_button = button("Redo", lambda: self.board.undo(True), "Ctrl+Shift+Z")
        QShortcut("Ctrl+Z", self, activated=self.undo_button.click)
        QShortcut("Ctrl+Shift+Z", self, activated=self.redo_button.click)
        QShortcut("Ctrl+S", self, activated=self.save)
        self.files = QPushButton("File")
        self.files.setAutoDefault(False)
        menu = QMenu(self)
        if WINDOWS:
            menu.addAction("Automation permissions…", owner.permissions)
            menu.addSeparator()
        menu.addAction("Import JSON…", self.load_file)
        menu.addAction("Export JSON…", self.export_file)
        menu.addSeparator()
        menu.addAction("Add example rule", self.example)
        menu.addAction("Revert to saved rules", self.revert)
        self.files.setMenu(menu)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 10)
        root.setSpacing(12)
        icon = QLabel()
        icon.setPixmap(owner.window.windowIcon().pixmap(38, 38))
        self.live_label = label("", "state")
        self.stop_button = button("■   Stop now", self.stop_engine, "Turn off all rules immediately and keep your draft")
        root.addLayout(row(icon, label("Automation", "title"), self.files, self.undo_button,
                           self.redo_button, None, self.stop_button, self.live_label, self.mode, self.apply_button))
        main = QHBoxLayout()
        main.setSpacing(0)
        left, lib = panel()
        left.setFixedWidth(236)
        lib.setContentsMargins(1, 15, 1, 8)
        caption = label("    Step library", "section")
        lib.addWidget(caption)
        self.palette = Palette(self.board)
        scroll = QScrollArea()
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.palette)
        lib.addWidget(scroll)
        main.addWidget(left)
        center = QVBoxLayout()
        center.setContentsMargins(12, 6, 12, 0)
        self.count = label("", "muted")
        zoom_out = button("−", lambda: self.board.zoom(.85), "Zoom out")
        zoom_in = button("+", lambda: self.board.zoom(1/.85), "Zoom in")
        zoom_out.setFixedWidth(34)
        zoom_in.setFixedWidth(34)
        center.addLayout(row(label(" Rule flow", "section"), self.count, None, zoom_out, zoom_in,
                             button("Fit", self.board.fit, "Show all rules"), label(" ")))
        center.addWidget(self.board, 1)
        main.addLayout(center, 1)
        right, side = panel()
        right.setFixedWidth(272)
        self.section = label("Step settings", "section")
        side.addWidget(self.section)
        self.config = QScrollArea()
        self.config.setWidgetResizable(True)
        self.config.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side.addWidget(self.config, 1)
        self.branch_button = button("Add branch", self.board.add_branch,
                                    "Share this trigger with another set of conditions and actions.")
        side.addWidget(self.branch_button)
        self.delete_button = button("Remove", self.board.delete)
        self.duplicate_button = button("Duplicate", self.duplicate)
        side.addLayout(row(self.duplicate_button, self.delete_button))
        self.test = button("▶   Simulate rule", self.run_test, "Assume a match and show each step without sending commands. Live rules stay active.")
        self.test.setObjectName("test")
        side.addWidget(self.test)
        activity, log = panel()
        log.setContentsMargins(14, 10, 14, 10)
        log.addWidget(label("Activity", "section"))
        self.history = QListWidget()
        self.history.setWordWrap(True)
        self.history.setFixedHeight(120)
        self.history.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        log.addWidget(self.history)
        center.addWidget(activity)
        main.addWidget(right)
        root.addLayout(main, 1)
        self.feedback = label("", "muted")
        self.feedback.setWordWrap(True)
        self.feedback.setMinimumHeight(30)
        footer = row(self.feedback, button("Close", self.close))
        footer.setStretch(0, 1)
        root.addLayout(footer)
        self.refresh_history()
        self.dirty = False
        self.example_button = button("Try an example", self.example)
        self.example_button.setParent(self.board)
        self.example_button.setObjectName("test")
        self.example_button.resize(148, 36)
        try:
            positions = json.loads(owner.window.settings.value(POSITIONS, "[]"))
            if not isinstance(positions, list) or not all(
                isinstance(pair, list) and len(pair) == 2
                and all(type(n) in (int, float) and abs(n)<1e6 for n in pair) for pair in positions
            ):
                positions = []
        except (ValueError, TypeError):
            positions = []
        self.saved_positions = positions
        self.mode_changed()
        if owner.draft is None:
            self.board.load(owner.rules, positions)
        else:
            self.board.stacks, draft_mode = owner.draft
            self.mode.setCurrentText(draft_mode)
            self.board.select(None)
            self.dirty = True
            self.tell("Restored your draft. Apply to save it or use File to revert to saved rules.")
        self.status()
        QTimer.singleShot(0, self.arrange)

    def stop_engine(self):
        self.stop_test()
        self.owner.apply("Off", self.owner.rules)
        self.owner.window.settings.setValue(CONFIG, encode("Off", self.owner.rules))
        self.mode.setCurrentText("Off")
        self.status()
        self.tell("Automation stopped. Your draft is unchanged.")

    def revert(self):
        self.stop_test()
        self.board.record()
        self.board.load(self.owner.rules, self.saved_positions)
        self.board.fit()
        self.mode.setCurrentText(self.owner.mode)
        self.dirty = False
        self.status()
        self.tell("Restored saved rules. Undo to recover your previous draft.")

    def reject(self):
        if self.board.dragging or self.palette.pressed:
            self.palette.pressed = None
            self.palette.setCursor(Qt.CursorShape.OpenHandCursor)
            self.board.cancel_drag()
            return
        super().reject()

    def arrange(self):
        self.example_button.move((self.board.width()-148)//2, self.board.height()//2+60)
        if self.board.stacks:
            self.board.fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "example_button"):
            self.history.setFixedHeight(max(48, min(120, (self.height()-420)//3)))
            self.example_button.move((self.board.width()-148)//2, self.board.height()//2+60)

    def tell(self, text):
        self.feedback.setText(text[:180])

    def status(self):
        b = self.board
        self.stop_button.setVisible(self.owner.mode != "Off")
        self.undo_button.setEnabled(bool(b.undo_log))
        self.redo_button.setEnabled(bool(b.redo_log))
        count = f"  {len(b.stacks)} " + ("rule" if len(b.stacks)==1 else "rules")
        branches = sum(len(s.branches) for s in b.stacks)
        self.count.setText(count + (f" · {branches} branches" if branches else ""))
        self.example_button.setVisible(not b.stacks)
        selected = self.mode.currentText()
        active = self.owner.mode
        status = "Mode" if selected == active else f"Now   {active}   →"
        self.live_label.setText(("Unsaved edits    ·    " if self.dirty else "") + status)
        self.apply_button.setText(f"Apply {selected}" if selected != active else "Apply")
        self.apply_button.setToolTip(f"Save all rules in {selected} mode. {self.mode.choices[selected][1]}")

    def mode_changed(self):
        self.status()
        selected = self.mode.currentText()
        if selected != self.owner.mode:
            self.tell(f"{self.owner.mode} stays in effect until you click Apply {selected}. "
                      "The change applies to all rules.")
        else:
            self.tell(self.mode.choices[selected][1])

    def changed(self):
        self.stop_test()
        self.dirty = True
        self.status()
        self.tell("Apply saves all rules. Drag a step to move it and the steps below. Shift-drag to move just one.")

    def example(self):
        self.board.record()
        rule = Rule("pickup", "show", then=(Action("notify"),))
        stack = Stack.from_rule(rule, self.board.free_pos())
        self.board.stacks.append(stack)
        self.board.select((stack, 1))
        self.board.fit()
        self.mode.setCurrentText("Preview")
        self.changed()

    def duplicate(self):
        from copy import deepcopy
        if self.board.selected:
            self.board.record()
            stack, idx = self.board.selected
            original = self.board.root(stack)
            new = deepcopy(original)
            new.pos = self.board.free_pos()
            self.board.stacks.append(new)
            self.board.make_room(new)
            self.board.select((new if original is stack else new.branches[original.branches.index(stack)], idx))
            self.board.fit()
            self.changed()

    def inspect(self):
        b = self.board
        widget = QWidget()
        box = QVBoxLayout(widget)
        box.setContentsMargins(0, 1, 5, 1)
        box.setSpacing(9)
        self.config.setWidget(widget)
        for item in (self.delete_button, self.duplicate_button, self.test):
            item.setEnabled(bool(b.selected))
        self.branch_button.setEnabled(False)
        if not b.selected:
            self.section.setText("Step settings")
            tip = label("Select a step to edit it. Drag a trigger to move its rule. Drag empty space to pan.", "muted")
            tip.setWordWrap(True)
            box.addWidget(tip)
            box.addStretch()
            return
        stack, idx = b.selected
        shared = b.root(stack)
        self.branch_button.setEnabled(shared.blocks[0].key in EVENTS)
        self.test.setEnabled(not stack.branches)
        if not self.timer.isActive():
            self.test.setText("▶   Simulate branch" if shared is not stack else "▶   Simulate rule")
        block = stack.blocks[idx]
        k, v = block.key, block.values
        marker = k in ("with", "branch")
        self.delete_button.setText("Delete branch" if marker else "Delete rule" if k in EVENTS else "Remove")
        self.section.setText("Branch" if marker else "Trigger" if k in EVENTS else "Condition" if k in CONDITIONS else "Action")
        title = label(LABELS[k])
        reason = b.unavailable.get(k)
        title.setStyleSheet(f"font-size:15px; font-weight:700; color:{b.theme.dim if reason else color_for(k, b.theme)};")
        title.setWordWrap(True)
        box.addWidget(title)

        def edit(field, value):
            if v.get(field) == value:
                return
            b.record()
            v[field] = value
            b.update()
            self.changed()

        def choose(field, text, options, default):
            box.addWidget(label(text, "muted"))
            c = combo(options)
            c.setObjectName(field)
            c.setCurrentIndex(c.findData(v.get(field, default)))
            c.currentIndexChanged.connect(lambda: edit(field, c.currentData()))
            box.addWidget(c)

        def number(field, text, default, limits=None):
            box.addWidget(label(text, "muted"))
            n = QSpinBox()
            n.setObjectName(field)
            n.setRange(*(limits or LIMITS.get(field, (1, 99))))
            n.setKeyboardTracking(False)
            n.setValue(v.get(field, default))
            if field.endswith("_ms"):
                n.setSuffix(" ms")
                n.setSingleStep(50)
            elif field in ("minimum", "value"):
                n.setSuffix(" %")
            n.valueChanged.connect(lambda value: edit(field, value))
            box.addWidget(n)
            return n

        if k in EVENTS:
            enabled = QCheckBox("Rule enabled")
            enabled.setObjectName("enabled")
            enabled.setChecked(v.get("enabled", True))
            enabled.toggled.connect(lambda value: edit("enabled", value))
            box.addWidget(enabled)
        if k == "pickup":
            number("dock_ms", "Minimum time on Puck", 1250)
            number("settle_ms", "Wait after removal", 450)
            number("window_ms", "Grip detection window", 5000)
        elif k == "low":
            box.addWidget(label("Trigger when charge", "muted"))
            direction = combo({False: "Falls to", True: "Rises to"})
            direction.setObjectName("rising")
            direction.setCurrentIndex(int(v.get("rising", False)))
            box.addWidget(direction)
            percent = number("value", "Percentage", 15, battery_limits(direction.currentData()))

            def change_direction():
                rising = direction.currentData()
                edit("rising", rising)
                # Keep the automatic clamp and the direction change in one undo step.
                lo, hi = battery_limits(rising)
                v["value"] = min(percent.value(), hi)
                percent.setRange(lo, hi)

            direction.currentIndexChanged.connect(change_direction)
        elif k in ("chord", "with"):
            if k == "chord":
                choose("first", "Shared first button" if stack.branches else "First button", BUTTON_MAP, "L4")
            if not stack.branches:
                choose("second", "Second button", BUTTON_MAP, "R4")
                number("hold_ms", "Hold time", 600)
        elif k == "source":
            choose("source", "Connection", {k: name for k, name in SOURCES.items() if k != "all"}, "puck")
        elif k == "grip":
            choose("grip", "Require contact", {key: name for key, name in GRIPS.items() if key!="any"}, "either")
        elif k == "battery":
            number("minimum", "Battery at least", 20, (1, 100))
        elif k == "workspace":
            number("workspace", "Workspace", 1).setEnabled(not reason)
        elif k == "launch":
            def browse():
                try:
                    edit("path", choose_app(self))
                    self.inspect()
                except ValueError as error:
                    self.tell(str(error))
            program = label(v.get("path") or "No application selected", "muted")
            program.setWordWrap(True)
            box.addWidget(program)
            box.addWidget(button("Choose application…", browse))
        if k in EVENTS:
            number("cooldown_ms", "Cooldown", 2000)
        hint = HELP[k]
        if stack.branches:
            hint += " Changes here affect all branches. Select a branch to simulate it."
        tip = label(live_warning(reason) if reason else hint, "muted")
        tip.setWordWrap(True)
        box.addWidget(tip)
        box.addStretch()

    def refresh_history(self):
        self.history.clear()
        self.history.addItems(list(self.owner.history) or ["No events yet"])

    def stop_test(self):
        self.timer.stop()
        current = self.board.selected
        branch = current and self.board.root(current[0]) is not current[0]
        self.test.setText("▶   Simulate branch" if branch else "▶   Simulate rule")
        self.board.playing = None
        self.board.update()

    def flash(self, rule):
        for root in self.board.stacks:
            for lane in root.branches or [root]:
                try:
                    if root.compile_path(lane) == rule:
                        self.play(lane, False)
                        return
                except ValueError:
                    continue

    def run_test(self):
        if self.timer.isActive() and self.demo:
            self.stop_test()
            self.tell("Simulation stopped.")
            return
        if not self.board.selected:
            return
        stack = self.board.selected[0]
        try:
            self.board.root(stack).compile_path(stack)
        except ValueError as exc:
            self.tell(str(exc))
            return
        self.play(stack, True)

    def play(self, stack, dry):
        self.stop_test()
        self.demo = dry
        root = self.board.root(stack)
        self.play_path = [(root, 0)] if root is not stack else []
        self.play_path.extend((stack, i) for i in range(len(stack.blocks)))
        self.step_index = 0
        if dry:
            self.test.setText("■   Stop simulation")
            self.history.clear()
            self.tell("Simulation assumes a match. Existing Live rules are still active."
                      if self.owner.mode == "Live" else "Simulation assumes a match. No desktop actions run.")
        self.advance()
        self.timer.start(450 if dry else 150)

    def advance(self):
        if self.step_index >= len(self.play_path) or self.play_path[0][0] not in self.board.stacks:
            self.stop_test()
            if self.demo:
                self.tell("Simulation complete. No desktop actions were sent.")
            return
        stack, index = self.play_path[self.step_index]
        self.board.playing = (stack, index)
        if self.demo:
            text = stack.blocks[index].title
            self.history.insertItem(0, f"Simulation  {self.step_index+1:02}   ·   {text}")
            self.history.scrollToTop()
        self.step_index += 1
        self.board.update()

    def compile_rules(self):
        if self.board.dragging:
            raise ValueError("Finish moving the step first.")
        rules = []
        for group, root in enumerate(self.board.stacks, 1):
            for lane in root.branches or [root]:
                try:
                    rule = root.compile_path(lane, group if root.branches else 0)
                    if rule in rules:
                        raise ValueError("This rule duplicates another rule.")
                except ValueError:
                    self.board.select((lane, 0))
                    self.board.reveal(lane, 0)
                    raise
                rules.append(rule)
        if len(rules)>100:
            raise ValueError("Keep at most 100 rules.")
        return rules

    def save(self):
        mode = self.mode.currentText()
        try:
            rules = self.compile_rules()
            if mode=="Live":
                for rule in rules:
                    if not rule.enabled:
                        continue
                    for action in rule.actions:
                        denied = self.owner.forbidden(action.action)
                        if denied:
                            raise ValueError("File → Automation permissions · " + denied)
                        if reason := platform_limit(action.action):
                            raise ValueError(live_warning(reason))
                        if action.action=="launch" and not executable(action.path):
                            raise ValueError("Choose a valid local executable before enabling Live mode.")
        except ValueError as exc:
            self.tell(str(exc))
            return
        settings = self.owner.window.settings
        self.saved_positions = [[s.pos.x(), s.pos.y()] for s in self.board.stacks
                                for _ in s.branches or [s]]
        settings.setValue(POSITIONS, json.dumps(self.saved_positions))
        settings.setValue(CONFIG, encode(mode, rules))
        self.owner.apply(mode, rules)
        self.owner.draft = None
        self.stop_test()
        self.dirty = False
        self.status()
        enabled = sum(s.blocks[0].values.get("enabled", True) for s in self.board.stacks)
        self.tell(f"Saved   ·   {mode}   ·   {enabled} enabled")
        self.refresh_history()

    def load_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import into Preview", "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "rb") as f:
                data = f.read(262145)
            if len(data)>262144:
                raise ValueError("Rule files must be smaller than 256 KiB.")
            additions = import_rules(data.decode("utf-8"), lambda: choose_app(self))
            existing = []
            for root in self.board.stacks:
                for lane in root.branches or [root]:
                    try:
                        existing.append(root.compile_path(lane))
                    except ValueError:
                        continue
            additions = [r for r in additions if r not in existing]
            if sum(len(s.branches) or 1 for s in self.board.stacks)+len(additions)>100:
                raise ValueError("Keep at most 100 rules.")
            if additions:
                self.board.record()
                self.board.append_rules(additions)
                for root in self.board.stacks:
                    if root.branches:
                        self.board.make_room(root)
                self.board.select((self.board.stacks[-1], 0))
                self.board.fit()
                self.changed()
            self.mode.setCurrentText("Preview")
            self.tell(f"Added {len(additions)} rules. Apply to switch to Preview.")
        except (ValueError, TypeError, RecursionError, OSError) as exc:
            self.tell("Import failed. " + str(exc))

    def export_file(self):
        try:
            rules = self.compile_rules()
            if not rules:
                raise ValueError("Add a rule before exporting.")
            path, _ = QFileDialog.getSaveFileName(self, "Export rules", "triton-rules.json", "JSON (*.json)")
            if path:
                Path(path).write_text(export_rules(rules), encoding="utf-8")
                self.tell("Exported rules. Program paths and Live mode stay on this computer.")
        except (OSError, ValueError) as exc:
            self.tell(str(exc))


BUTTON_MAP = {key: key for key in BUTTONS}
