# SPDX-License-Identifier: GPL-3.0-only
"""Triton automation editor and desktop actions."""
from i18n import mark, tr
from collections import deque
from datetime import datetime
import json
import os
import ctypes
from pathlib import Path
import sys

from PySide6.QtCore import QEvent, QProcess, QSignalBlocker, QSize, Qt, QUrl, QTimer, Signal
from PySide6.QtGui import QActionGroup, QColor, QFontMetrics, QDesktopServices, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QLineEdit, QStyle, QStyledItemDelegate, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QListView, QListWidget,
    QPushButton, QSpinBox, QSplitter, QSystemTrayIcon, QVBoxLayout, QWidget, QScrollArea, QMenu, QFrame, QSizePolicy,
)

from blocks import Board, Palette, Stack, LABELS, CONDITIONS, color_for, font
from triton_automation import (
    ACTIONS, BUTTONS, EVENTS, GRIPS, LIMITS, SOURCES, Action, Engine, Rule,
    battery_limits, decode, encode, export_rules, import_rules,
)

CONFIG = "automation/v1"
WINDOWS = sys.platform == "win32"
PERMISSIONS = {
    "Display": (mark("Wake the display while the computer is running"), {"display", "wake"}),
    "Steam": (mark("Open Steam Big Picture"), {"steam", "wake"}),
    "Apps": (mark("Launch applications you select"), {"launch"}),
    "Triton": (mark("Show notifications and bring Triton forward"), {"show", "notify"}),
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
        self._events = deque(maxlen=12)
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
                    return tr(description)
        return ""

    def permissions(self):
        dialog = QDialog(self.editor or self.window)
        dialog.setWindowTitle(tr("Automation permissions"))
        box = QVBoxLayout(dialog)
        box.addWidget(QLabel(tr("Allow live rules to perform these actions on this PC.")))
        choices = {}
        for key, (title, _) in PERMISSIONS.items():
            check = choices[key] = QCheckBox(tr(title))
            check.setChecked(key in self.allowed)
            box.addWidget(check)
        box.addWidget(QLabel(tr("Changing permissions pauses live actions until you apply Live again.")))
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
            self.editor.tell(tr("Permissions saved. Review the rule before applying Live."))

    def cancel_pending(self):
        for job, _ in self.pending.values():
            job.stop()
        self.pending.clear()

    def apply(self, mode, rules):
        self.cancel_pending()
        if mode == "Live":
            for action in (a for rule in rules if rule.enabled for a in rule.actions):
                reason = platform_limit_key(action.action)
                if reason or self.forbidden(action.action):
                    mode = "Preview"
                    self._events.appendleft((None, reason or mark("Review Automation permissions."), None))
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

    @property
    def history(self):
        # Keep results and immutable rules so open activity rows follow the language.
        rows = []
        for when, result, rule in self._events:
            if rule is None:
                rows.append(tr("Live actions blocked.") + " " + tr(result))
                continue
            title = f"{rule.name}   ·   {rule.trigger}" if rule.name else rule.trigger
            rows.append(f"{when:%H:%M:%S}   {tr(result)}   ·   {title} → {rule.target}")
        return rows

    def record(self, result, rule):
        self._events.appendleft((datetime.now(), result, rule))
        if self.editor:
            self.editor.refresh_history()
            self.editor.flash(rule)

    def finish(self, rule, result):
        if rule in self.pending:
            job, _ = self.pending.pop(rule)
            job.stop()
            self.record(result, rule)

    def step(self, now, readings, *, puck_present=None):
        if self.engine is None:
            return
        for rule, (_, source) in list(self.pending.items()):
            if rule.event == "pickup" and (source not in readings or readings[source].contact == "Docked"):
                self.finish(rule, mark("Cancelled"))
        for rule in self.engine.step(now, readings, puck_present=puck_present):
            result = mark("Preview")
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
                    result = mark("Sent") if self.perform(rule) else mark("Unavailable")
                except (OSError, ValueError, RuntimeError):
                    result = mark("Failed")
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
    path, _ = QFileDialog.getOpenFileName(parent, tr("Choose a local application"))
    if not path or not executable(path):
        raise ValueError(tr("Choose a local executable to use this action."))
    return path


def platform_limit_key(key):
    if key == "workspace" and not hyprland():
        if WINDOWS:
            return mark("Triton can switch Hyprland workspaces on Linux. It can’t switch Windows virtual desktops yet.")
        return mark("Triton needs Hyprland on Linux to switch workspaces.")
    if key in ("wake", "display") and not (WINDOWS or hyprland()):
        return mark("Wake display requires Windows or Hyprland on Linux.")
    return ""


def platform_limit(key):
    return tr(platform_limit_key(key))


def live_warning(reason):
    return reason + " " + tr("Remove this step or disable its rule before going Live.")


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
    "with": mark("Hold this button together with the shared first button. Each branch has its own hold time."),
    "branch": mark("Drag conditions and actions below this branch. Without conditions it runs on every match."),
    "pickup": mark("Starts when the controller leaves a powered Puck. Grip contact is optional."),
    "dock": mark("Puck contact and a fresh reading of at least 4 V confirm docking."),
    "lost": mark("Includes sleep and interrupted reports."),
    "puck_unplugged": mark("Get an alert when you unplug the last USB Puck. Reminders stop when you reconnect one."),
    "low": mark("Runs once when charge reaches or passes the percentage in the selected direction."),
    "chord": mark("Hold both buttons on the same controller. Steam still receives them."),
    "grip": mark("Attach under Lift from Puck. Left or right also matches both hands."),
    "source": mark("A slot number matches that slot on any connected Puck. Remove this step to allow any connection."),
    "battery": mark("Requires a fresh reading when the event occurs. Use with pickup, docking or button holds."),
    "workspace": mark("Requests focus on a numbered Hyprland workspace."),
    "notify": mark("Shows a desktop alert or updates the window title if alerts are unavailable."),
    "display": mark("Requests display wake. The computer must be running."),
    "steam": mark("Opens Steam in Big Picture mode using the Steam URI."),
    "wake": mark("Requests display wake, then opens Steam in Big Picture mode."),
    "launch": mark("Choose a local executable. Exported files omit its path."),
    "show": mark("Restores the Triton window and requests focus."),
}


class ModeSelector(QPushButton):
    """The selection belongs to the draft until Apply succeeds."""
    currentTextChanged = Signal(str)
    mode_names = {"Off": mark("Off"), "Preview": mark("Preview"), "Live": mark("Live")}
    descriptions = {
        "Off": (mark("Ignore all triggers"), mark("Keep your rules saved without checking for matches.")),
        "Preview": (mark("Log matches, skip actions"), mark("Use the controller to check real matches in Activity. No actions run.")),
        "Live": (mark("Run matching rules"), mark("Run enabled rules when the controller matches their triggers and conditions.")),
    }

    def __init__(self, current):
        super().__init__()
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        menu = QMenu(self)
        menu.setObjectName("modeMenu")
        self.group = QActionGroup(self)
        self.options = {}
        for name in self.descriptions:
            action = menu.addAction("")
            action.setData(name)
            action.setCheckable(True)
            self.group.addAction(action)
            self.options[name] = action
        self.setMenu(menu)
        self.group.triggered.connect(lambda action: self.setCurrentText(action.data()))
        self.current = current
        self.options[current].setChecked(True)
        self.retranslate()

    def retranslate(self):
        self.names = {key: tr(name) for key, name in self.mode_names.items()}
        self.choices = {key: (tr(short), tr(detail)) for key, (short, detail) in self.descriptions.items()}
        for name, action in self.options.items():
            description, detail = self.choices[name]
            action.setText(f"{self.names[name]}\t{description}")
            action.setToolTip(detail)
        self.update_label()

    def currentText(self):
        return self.current

    def setCurrentText(self, name):
        if name == getattr(self, "current", None):
            return
        self.options[name].setChecked(True)
        self.current = name
        self.update_label()
        self.currentTextChanged.emit(name)

    def update_label(self):
        name = self.current
        self.setText(self.names[name])
        self.setAccessibleName(tr("Automation mode, {name}", name=self.names[name]))
        self.setToolTip(self.choices[name][1])


class RuleRow(QStyledItemDelegate):
    def __init__(self, parent, theme):
        super().__init__(parent)
        self.theme = theme

    def sizeHint(self, option, index):
        return QSize(180, 48)

    def paint(self, p, option, index):
        t = self.theme
        if not index.isValid():
            p.save()
            p.setPen(QColor(t.soft))
            p.drawText(option.rect.adjusted(10, 0, -10, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeading,
                       self.parent().placeholderText())
            p.restore()
            return
        selected = option.state & QStyle.StateFlag.State_Selected
        hovered = option.state & QStyle.StateFlag.State_MouseOver
        rect = option.rect.adjusted(1, 1, -1, -1)
        p.save()
        if selected or hovered:
            p.setRenderHint(p.RenderHint.Antialiasing)
            p.setPen(QColor(t.selected_edge if selected else t.control_edge))
            p.setBrush(QColor(t.selected if selected else t.control))
            p.drawRoundedRect(rect, 7, 7)
        for offset, text, ink, face in (
            (4, index.data(), t.selected_text if selected else t.text, font(13)),
            (23, index.data(Qt.ItemDataRole.UserRole), t.soft, font(11, 400)),
        ):
            p.setFont(face)
            p.setPen(QColor(ink))
            line = rect.adjusted(10, offset, -8, 0)
            line.setHeight(18)
            p.drawText(line, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeading,
                       p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, line.width()))
        p.restore()


class RuleSelector(QComboBox):
    """Keep one summary in the sidebar and scroll the rest in the popup."""

    def __init__(self, theme):
        super().__init__()
        self.setObjectName("ruleSelector")
        self.theme = theme
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMaxVisibleItems(6)
        view = QListView()
        view.setMinimumWidth(344)
        view.setUniformItemSizes(True)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setMouseTracking(True)
        self.setView(view)
        self.setItemDelegate(RuleRow(self, theme))
        self.setLabelDrawingMode(QComboBox.LabelDrawingMode.UseDelegate)

    def paintEvent(self, event):
        super().paintEvent(event)
        t = self.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        x = 16 if rtl else self.width() - 16
        y = self.height() // 2
        edge = x + 15 if rtl else x - 15
        p.setPen(QColor(t.control_edge))
        p.drawLine(edge, 9, edge, self.height() - 9)
        p.setPen(QPen(QColor(t.text if self.isEnabled() else t.dim), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        dy = -2 if self.view().isVisible() else 2
        p.drawLine(x - 5, y - dy, x, y + dy)
        p.drawLine(x, y + dy, x + 5, y - dy)
        p.end()

    def wheelEvent(self, event):
        # Scrolling over the sidebar must not switch the rule being edited.
        event.ignore()


class PaneSplitter(QSplitter):
    def __init__(self, orientation, primary, pane, owner, key, default):
        super().__init__(orientation)
        self.horizontal = orientation == Qt.Orientation.Horizontal
        self.drag_offset = None
        self.setChildrenCollapsible(False)
        self.setOpaqueResize(True)
        self.setHandleWidth(12)
        self.addWidget(primary)
        self.addWidget(pane)
        pane.setMouseTracking(True)
        pane.installEventFilter(self)
        self.setStretchFactor(0, 1)
        self.setStretchFactor(1, 0)
        self.settings = owner.window.settings
        self.key = key
        self.saved_size = self.settings.value(key, default, type=int)
        self.preferred_size = self.saved_size
        self.setSizes([1000, self.saved_size if self.saved_size > 0 else default])
        self.splitterMoved.connect(self.remember_size)

    def remember_size(self):
        # Keep disk I/O out of the drag and ignore automatic resizing by the window.
        self.preferred_size = self.sizes()[1]

    def save_size(self):
        if self.preferred_size != self.saved_size:
            self.settings.setValue(self.key, self.preferred_size)
            self.saved_size = self.preferred_size

    def axis(self, point):
        return point.x() if self.horizontal else point.y()

    def eventFilter(self, pane, event):
        kind = event.type()
        if kind == QEvent.Type.MouseMove and self.drag_offset is not None:
            pos = self.axis(self.mapFromGlobal(event.globalPosition()))
            self.moveSplitter(round(pos - self.drag_offset), 1)
            return True
        if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            self.drag_offset = None
            if not pane.rect().contains(event.position().toPoint()) or self.axis(event.position()) >= 9:
                pane.unsetCursor()
        if kind in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress):
            if self.axis(event.position()) < 9:
                pane.setCursor(Qt.CursorShape.SizeHorCursor if self.horizontal else Qt.CursorShape.SizeVerCursor)
                if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                    self.drag_offset = self.axis(event.position()) + self.handleWidth()
                    return True
            else:
                pane.unsetCursor()
        elif kind == QEvent.Type.Leave and self.drag_offset is None:
            pane.unsetCursor()
        return super().eventFilter(pane, event)


class Editor(QDialog):
    def __init__(self, owner):
        super().__init__(owner.window)
        self.owner = owner
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setMinimumSize(924, 580)
        area = self.screen().availableGeometry()
        self.resize(min(1250, area.width()-60), min(826, area.height()-66))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        t = owner.window.theme
        self.setStyleSheet(f"""
            QWidget {{ background:{t.bg}; color:{t.text}; font-size:13px; }}
            QSplitter::handle {{ background:{t.bg}; }}
            QFrame#side {{ background:{t.panel}; border:1px solid {t.edge}; border-radius:12px; }}
            QLabel,QCheckBox {{ background:transparent; }}
            QLabel#title {{ font-size:20px; font-weight:700; }}
            QLabel#section {{ font-size:15px; font-weight:700; }}
            QLabel#muted {{ font-size:12px; color:{t.soft}; }}
            QLabel#state {{ color:{t.selected_text}; font-weight:700; }}
            QMenu#modeMenu {{ background:{t.panel}; color:{t.text}; border:1px solid {t.control_edge}; padding:5px; }}
            QMenu#modeMenu::item {{ padding:9px 14px 9px 28px; border-radius:5px; }}
            QMenu#modeMenu::item:selected {{ background:{t.selected}; color:{t.selected_text}; }}
            QPushButton,QComboBox,QSpinBox,QLineEdit {{ background:{t.control}; color:{t.control_text};
                border:1px solid {t.control_edge}; border-radius:7px; padding:7px 10px; min-height:17px; }}
            QPushButton:hover,QComboBox:focus,QSpinBox:focus,QLineEdit:focus {{ border-color:{t.focus_edge}; color:{t.text}; }}
            QPushButton#primary {{ background:{t.left}; color:{'#fff' if t.light else '#08161c'};
                border-color:{t.left}; font-weight:700; padding:7px 16px; }}
            QPushButton#test {{ background:{t.selected}; color:{t.selected_text}; border-color:{t.selected_edge}; font-weight:700; }}
            QPushButton:disabled {{ color:{t.dim}; background:{t.panel}; border-color:{t.edge}; }}
            QComboBox#ruleSelector {{ padding:0; min-height:48px; max-height:48px; combobox-popup:0; }}
            QComboBox#ruleSelector:hover,QComboBox#ruleSelector:on {{ border-color:{t.focus_edge}; }}
            QComboBox#ruleSelector::drop-down {{ width:30px; border:none; }}
            QComboBox#ruleSelector::down-arrow {{ image:none; }}
            QComboBox#ruleSelector QListView {{ background:{t.panel}; border:1px solid {t.control_edge}; padding:3px; }}
            QListWidget {{ background:{t.panel}; border:none; }}
            QListWidget::item {{ padding:3px 0px; font-size:12px; }}
            QListWidget::item:selected {{ background:{t.selected}; color:{t.selected_text}; border-radius:4px; }}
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
        self.apply_button = button("", self.save)
        self.apply_button.setObjectName("primary")
        self.undo_button = button("", self.board.undo, "Ctrl+Z")
        self.redo_button = button("", lambda: self.board.undo(True), "Ctrl+Shift+Z")
        QShortcut("Ctrl+Z", self, activated=self.undo_button.click)
        QShortcut("Ctrl+Shift+Z", self, activated=self.redo_button.click)
        QShortcut("Ctrl+S", self, activated=self.save)
        self.files = QPushButton()
        self.files.setAutoDefault(False)
        menu = QMenu(self)
        if WINDOWS:
            self.permissions_action = menu.addAction("", owner.permissions)
            menu.addSeparator()
        self.load_file_action = menu.addAction("", self.load_file)
        self.export_file_action = menu.addAction("", self.export_file)
        menu.addSeparator()
        self.example_action = menu.addAction("", self.example)
        self.revert_action = menu.addAction("", self.revert)
        self.files.setMenu(menu)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 10)
        root.setSpacing(12)
        icon = QLabel()
        icon.setPixmap(owner.window.windowIcon().pixmap(38, 38))
        self.live_label = label("", "state")
        self.stop_button = button("", self.stop_engine)
        self.heading = label("", "title")
        self.header = row(icon, self.heading, self.files, self.undo_button, self.redo_button,
                          None, self.stop_button, self.live_label, self.mode, self.apply_button)
        root.addLayout(self.header)
        main = QHBoxLayout()
        main.setSpacing(0)
        sidebar = QVBoxLayout()
        sidebar.setSpacing(10)
        rules_panel, rules = panel()
        rules_panel.setFixedWidth(236)
        rules.setContentsMargins(9, 9, 9, 9)
        rules.setSpacing(5)
        self.new_button = button("", self.new_rule)
        self.move_up = button("↑", lambda: self.move_rule(-1))
        self.move_down = button("↓", lambda: self.move_rule(1))
        for arrow in (self.move_up, self.move_down):
            arrow.setFixedWidth(30)
            arrow.setStyleSheet("padding: 4px 0; font-size: 16px;")
        self.list_title = label("", "section")
        self.rule_toolbar = row(self.list_title, None, self.move_up, self.move_down)
        rules.addLayout(self.rule_toolbar)
        self.rules_layout = rules
        self.rule_selector = RuleSelector(t)
        self.rule_selector.currentIndexChanged.connect(self.open_rule)
        self.rule_selector.activated.connect(self.reselect_rule)
        rules.addWidget(self.rule_selector)
        sidebar.addWidget(rules_panel)
        left, lib = panel()
        left.setFixedWidth(236)
        lib.setContentsMargins(1, 15, 1, 8)
        self.library_title = label("", "section")
        lib.addWidget(self.library_title)
        self.board.remove_target = left
        self.board.remove_hover.connect(self.show_remove_target)
        self.palette = Palette(self.board)
        scroll = QScrollArea()
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.palette)
        lib.addWidget(scroll)
        sidebar.addWidget(left, 1)
        main.addLayout(sidebar)
        workspace = QWidget()
        center = QVBoxLayout(workspace)
        center.setContentsMargins(12, 6, 0, 0)
        self.naming = None
        self.rule_name = QLineEdit()
        self.rule_name.setMaxLength(64)
        self.rule_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.rule_name.textEdited.connect(self.rename_rule)
        self.rule_name.editingFinished.connect(self.finish_rename)
        self.zoom_out = button("−", lambda: self.board.zoom(.85))
        self.zoom_in = button("+", lambda: self.board.zoom(1/.85))
        self.zoom_out.setFixedWidth(34)
        self.zoom_in.setFixedWidth(34)
        self.canvas_title = label("", "section")
        self.fit_button = button("", self.board.fit)
        controls = row(self.canvas_title, self.rule_name, self.zoom_out, self.zoom_in, self.fit_button)
        controls.setStretch(1, 1)
        center.addLayout(controls)
        right, side = panel()
        right.setMinimumWidth(232)
        self.section = label(tr("Step settings"), "section")
        side.addWidget(self.section)
        self.config = QScrollArea()
        self.config.setWidgetResizable(True)
        self.config.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side.addWidget(self.config, 1)
        self.branch_button = button("", self.board.add_branch)
        side.addWidget(self.branch_button)
        self.delete_button = button("", self.remove_selection)
        self.duplicate_button = button("", self.duplicate)
        self.edit_actions = row(self.duplicate_button, self.delete_button)
        side.addLayout(self.edit_actions)
        self.test = button("", self.run_test)
        self.test.setObjectName("test")
        side.addWidget(self.test)
        activity, log = panel()
        log.setContentsMargins(14, 10, 14, 10)
        self.activity_title = label("", "section")
        log.addWidget(self.activity_title)
        self.history = QListWidget()
        self.history.setWordWrap(True)
        self.history.setMinimumHeight(48)
        self.history.setResizeMode(QListView.ResizeMode.Adjust)
        self.history.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        log.addWidget(self.history)
        self.activity_split = PaneSplitter(Qt.Orientation.Vertical, self.board, activity, owner,
                                           "automation/activityHeight", 170)
        center.addWidget(self.activity_split, 1)
        self.settings_split = PaneSplitter(Qt.Orientation.Horizontal, workspace, right, owner,
                                           "automation/settingsWidth", 272)
        self.finished.connect(self.activity_split.save_size)
        self.finished.connect(self.settings_split.save_size)
        main.addWidget(self.settings_split, 1)
        self.board.installEventFilter(self)
        root.addLayout(main, 1)
        self.feedback = label("", "muted")
        self.feedback.setWordWrap(True)
        self.feedback.setMinimumHeight(30)
        self.close_button = button("", self.close)
        footer = row(self.feedback, self.close_button)
        footer.setStretch(0, 1)
        root.addLayout(footer)
        self.refresh_history()
        self.dirty = False
        self.example_button = button("", self.example)
        self.example_button.setObjectName("test")
        empty = QVBoxLayout(self.board)
        empty.setContentsMargins(0, 0, 0, 0)
        empty.addStretch()
        empty.addSpacing(154)
        empty.addWidget(self.example_button, 0, Qt.AlignmentFlag.AlignHCenter)
        empty.addStretch()
        self.translate_controls()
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
            snapshot, draft_mode = owner.draft
            self.mode.setCurrentText(draft_mode)
            self.board.restore(snapshot)
            self.dirty = True
            self.tell(tr("Restored your draft. Apply to save it or use File to revert to saved rules."))
        self.status()
        QTimer.singleShot(0, self.arrange)

    def translate_controls(self):
        self.setWindowTitle("Triton  •  " + tr("Automation Studio"))
        self.heading.setText(tr("Automation"))
        self.files.setText(tr("File"))
        if WINDOWS:
            self.permissions_action.setText(tr("Automation permissions…"))
        self.load_file_action.setText(tr("Import JSON…"))
        self.export_file_action.setText(tr("Export JSON…"))
        self.example_action.setText(tr("Add example rule"))
        self.revert_action.setText(tr("Revert to saved rules"))
        self.rule_selector.setAccessibleName(tr("Rules"))
        self.rule_selector.setPlaceholderText(tr("New rule"))
        self.list_title.setText(" " + tr("Rules"))
        self.library_title.setText("    " + tr("Step library"))
        self.activity_title.setText(tr("Activity"))
        self.rule_name.setAccessibleName(tr("Rule name"))
        self.rule_name.setPlaceholderText(tr("Rule name"))
        self.canvas_title.setText(" " + tr("Rule canvas"))
        self.fit_button.setText(tr("Fit"))
        self.fit_button.setToolTip(tr("Fit this rule"))
        self.close_button.setText(tr("Close"))
        self.stop_button.setText("■   " + tr("Stop now"))
        self.stop_button.setToolTip(tr("Turn off all rules immediately and keep your draft"))
        self.new_button.setText("+ " + tr("New rule"))
        self.new_button.setToolTip(tr("Start with a blank canvas"))
        self.move_up.setToolTip(tr("Move rule up"))
        self.move_down.setToolTip(tr("Move rule down"))
        self.zoom_out.setToolTip(tr("Zoom out"))
        self.zoom_in.setToolTip(tr("Zoom in"))
        self.branch_button.setText(tr("Add branch"))
        self.branch_button.setToolTip(tr("Share this trigger with another set of conditions and actions."))
        self.test.setToolTip(tr("Assume a match and show each step without sending commands. Live rules stay active."))
        self.undo_button.setText(tr("Undo"))
        self.redo_button.setText(tr("Redo"))
        self.duplicate_button.setText(tr("Duplicate"))
        self.example_button.setText(tr("Try an example"))
        self.move_up.setAccessibleName(self.move_up.toolTip())
        self.move_down.setAccessibleName(self.move_down.toolTip())
        self.example_button.setFixedSize(min(300, max(148, QFontMetrics(font(13)).horizontalAdvance(
            self.example_button.text())+30)), 36)
        metrics = QFontMetrics(font(13, 400))
        width = QFontMetrics(font(15)).horizontalAdvance(self.list_title.text())
        if width + metrics.horizontalAdvance(self.new_button.text()) <= 112:
            self.rule_toolbar.addWidget(self.new_button)
        else:
            self.rules_layout.insertWidget(1, self.new_button)
        labels = (tr("Remove"), tr("Delete rule"), tr("Delete branch"))
        vertical = metrics.horizontalAdvance(self.duplicate_button.text()) + max(map(metrics.horizontalAdvance, labels)) > 184
        self.edit_actions.setDirection(QHBoxLayout.Direction.TopToBottom if vertical else QHBoxLayout.Direction.LeftToRight)

    def retranslate(self):
        self.translate_controls()
        self.mode.retranslate()
        self.board.unavailable = {k: reason for k in ACTIONS if (reason := platform_limit(k))}
        self.inspect()
        self.palette.update()
        self.board.update()
        if self.timer.isActive() and self.demo:
            self.status()
            self.test.setText("■   " + tr("Stop simulation"))
            self.simulation_message()
            for step, (stack, index) in enumerate(self.play_path[:self.step_index], 1):
                self.history.item(step-1).setText(self.simulation_step(step, stack, index))
            self.history.scrollToBottom()
        else:
            self.refresh_history()
            self.mode_changed()

    def stop_engine(self):
        self.stop_test()
        self.owner.apply("Off", self.owner.rules)
        self.owner.window.settings.setValue(CONFIG, encode("Off", self.owner.rules))
        self.mode.setCurrentText("Off")
        self.status()
        self.tell(tr("Automation stopped. Your draft is unchanged."))

    def revert(self):
        self.stop_test()
        self.board.record()
        self.board.load(self.owner.rules, self.saved_positions)
        self.board.fit()
        self.mode.setCurrentText(self.owner.mode)
        self.dirty = False
        self.status()
        self.tell(tr("Restored saved rules. Undo to recover your previous draft."))

    def show_remove_target(self, hovered):
        t = self.board.theme
        self.board.remove_target.setStyleSheet(
            f"QFrame#side {{ border-color:{t.focus_edge}; background:{t.selected}; }}"
            f"QLabel#section {{ color:{t.selected_text}; }}" if hovered else "")
        self.library_title.setText("    ×  " + self.delete_button.text() if hovered else "    " + tr("Step library"))

    def keyPressEvent(self, event):
        if (event.key() == Qt.Key.Key_Delete and not event.modifiers()
                and not isinstance(self.focusWidget(), (QLineEdit, QSpinBox, QComboBox))):
            if not event.isAutoRepeat() and not self.palette.pressed:
                self.board.delete()
            return
        super().keyPressEvent(event)

    def reject(self):
        if self.board.dragging or self.palette.pressed:
            self.palette.pressed = None
            self.palette.setCursor(Qt.CursorShape.OpenHandCursor)
            self.board.cancel_drag()
            return
        super().reject()

    def arrange(self):
        if self.board.stacks:
            self.board.fit()

    def eventFilter(self, widget, event):
        if widget is self.board and event.type() == QEvent.Type.Resize:
            self.canvas_title.setVisible(event.size().width() >= 450)
        return super().eventFilter(widget, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "example_button"):
            self.fit_header()

    def fit_header(self):
        available = self.width() - 32
        width = sum(item.sizeHint().width() + 7 for item in
                    (self.header.itemAt(0).widget(), self.files, self.undo_button, self.redo_button,
                     self.stop_button, self.mode, self.apply_button) if not item.isHidden())
        status_width = self.live_label.fontMetrics().horizontalAdvance(self.full_status)
        self.heading.setVisible(width + self.heading.sizeHint().width() + status_width + 12 <= available)
        text = self.full_status if width + status_width <= available else self.short_status
        if width + self.live_label.fontMetrics().horizontalAdvance(text) > available:
            text = "•" if self.dirty else ""
        self.live_label.setText(text)
        self.live_label.setToolTip(self.full_status)

    def tell(self, text):
        self.feedback.setText(text[:180])

    def status(self):
        b = self.board
        self.stop_button.setVisible(self.owner.mode != "Off")
        self.undo_button.setEnabled(bool(b.undo_log))
        self.redo_button.setEnabled(bool(b.redo_log))
        self.sync_rules()
        selected = self.mode.currentText()
        active = self.owner.mode
        status = tr("Mode") if selected == active else tr("Now   {mode}   →", mode=self.mode.names[active])
        self.full_status = (tr("Unsaved edits") + "    ·    " if self.dirty else "") + status
        self.short_status = ("•  " if self.dirty else "") + status
        self.apply_button.setText(tr("Apply {mode}", mode=self.mode.names[selected]) if selected != active else tr("Apply"))
        self.fit_header()
        self.apply_button.setToolTip(tr("Save all rules in {mode} mode.", mode=self.mode.names[selected]) + " " + self.mode.choices[selected][1])

    def sync_rules(self):
        b = self.board
        active = b.active
        row = b.stacks.index(active) if active else -1
        selector = self.rule_selector
        with QSignalBlocker(selector):
            while selector.count() > len(b.stacks):
                selector.removeItem(selector.count()-1)
            for i, stack in enumerate(b.stacks):
                name, detail = stack.summary()
                if stack.blocks and not stack.blocks[0].values.get("enabled", True):
                    detail = tr("Disabled") + "  ·  " + detail
                if i == selector.count():
                    selector.addItem(name, detail)
                else:
                    selector.setItemText(i, name)
                    selector.setItemData(i, detail)
                selector.setItemData(i, f"{name}\n{detail}", Qt.ItemDataRole.ToolTipRole)
            selector.setCurrentIndex(row)
        selector.setEnabled(bool(b.stacks))
        selector.setToolTip(selector.currentData(Qt.ItemDataRole.ToolTipRole) or "")
        self.move_up.setEnabled(row > 0)
        self.move_down.setEnabled(0 <= row < len(b.stacks)-1)
        name = active.name if active else ""
        if self.rule_name.text() != name:
            self.rule_name.setText(name)
        self.example_button.setVisible(not b.has_trigger())
        if not b.has_trigger():
            self.delete_button.setEnabled(bool(active))

    def new_rule(self):
        self.stop_test()
        self.board.focus_rule(None)
        self.rule_name.setFocus()
        self.tell(tr("Name your rule and drag a trigger onto the canvas."))

    def open_rule(self, row):
        if 0 <= row < len(self.board.stacks):
            self.stop_test()
            self.board.focus_rule(self.board.stacks[row])

    def reselect_rule(self, row):
        if self.board.selected != (self.board.active, 0):
            self.open_rule(row)

    def move_rule(self, delta):
        row = self.rule_selector.currentIndex()
        self.board.move_rule(row, row+delta)

    def remove_selection(self):
        if self.board.selected:
            self.board.delete()
        elif self.board.active:
            self.board.delete_rule(self.board.active)

    def rename_rule(self, text):
        b = self.board
        if not b.active or self.naming is not b.active:
            b.record()
            if not b.active:
                b.active = Stack(b.free_pos(), [])
                b.stacks.append(b.active)
            self.naming = b.active
        b.active.name = text
        self.changed()

    def finish_rename(self):
        self.naming = None

    def mode_changed(self):
        self.status()
        selected = self.mode.currentText()
        if selected != self.owner.mode:
            self.tell(tr("{active} stays in effect until you click Apply {selected}. The change applies to all rules.",
                         active=self.mode.names[self.owner.mode], selected=self.mode.names[selected]))
        else:
            self.tell(self.mode.choices[selected][1])

    def changed(self):
        self.stop_test()
        self.dirty = True
        self.status()
        self.tell(tr("Apply saves all rules. Drag a step to move it and the steps below. Shift-drag to move just one."))

    def example(self):
        self.board.record()
        blank = self.board.active if not self.board.has_trigger() else None
        rule = Rule("pickup", "show", then=(Action("notify"),), name=blank.name if blank else "")
        stack = Stack.from_rule(rule, self.board.free_pos())
        if blank:
            self.board.stacks[self.board.stacks.index(blank)] = stack
        else:
            self.board.stacks.append(stack)
        self.board.select((stack, 1))
        self.board.fit()
        self.mode.setCurrentText("Preview")
        self.changed()

    def duplicate(self):
        from copy import deepcopy
        if self.board.selected and not self.board.dragging and not self.board.press:
            self.board.record()
            stack, idx = self.board.selected
            original = self.board.root(stack)
            new = deepcopy(original)
            new.pos = self.board.free_pos()
            self.board.stacks.append(new)
            new.name = tr("{name} copy", name=original.summary()[0][:55])[:64]
            self.board.select((new if original is stack else new.branches[original.branches.index(stack)], idx))
            self.board.fit()
            self.changed()

    def inspect(self):
        b = self.board
        self.sync_rules()
        widget = QWidget()
        box = QVBoxLayout(widget)
        box.setContentsMargins(0, 1, 5, 1)
        box.setSpacing(9)
        self.config.setWidget(widget)
        for item in (self.delete_button, self.duplicate_button, self.test):
            item.setEnabled(bool(b.selected))
        self.branch_button.setEnabled(False)
        if not b.selected:
            self.test.setText("▶   " + tr("Simulate rule"))
            self.delete_button.setText(tr("Remove") if b.has_trigger() else tr("Delete rule"))
            self.delete_button.setEnabled(bool(b.active) and not b.has_trigger())
            self.section.setText(tr("Step settings"))
            tip = label(tr("Select a step to edit it. Drag empty space to pan.") if b.has_trigger() else
                        tr("Choose a rule to edit it, or start a new one by dragging a trigger onto the canvas."), "muted")
            tip.setWordWrap(True)
            box.addWidget(tip)
            box.addStretch()
            return
        stack, idx = b.selected
        shared = b.root(stack)
        self.branch_button.setEnabled(shared.blocks[0].key in EVENTS and shared.blocks[0].key != "puck_unplugged")
        self.test.setEnabled(not stack.branches)
        if not self.timer.isActive():
            self.test.setText("▶   " + tr("Simulate branch") if shared is not stack else "▶   " + tr("Simulate rule"))
        block = stack.blocks[idx]
        k, v = block.key, block.values
        marker = k in ("with", "branch")
        self.delete_button.setText(tr("Delete branch") if marker else tr("Delete rule") if k in EVENTS else tr("Remove"))
        self.section.setText(tr("Branch") if marker else tr("Trigger") if k in EVENTS else tr("Condition") if k in CONDITIONS else tr("Action"))
        title = label(tr(LABELS[k]))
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

        def add_caption(text):
            caption = label(text, "muted")
            caption.setWordWrap(True)
            box.addWidget(caption)

        def choose(field, text, options, default):
            add_caption(text)
            c = combo(options)
            c.setObjectName(field)
            c.setCurrentIndex(c.findData(v.get(field, default)))
            c.currentIndexChanged.connect(lambda: edit(field, c.currentData()))
            box.addWidget(c)

        def number(field, text, default, limits=None):
            add_caption(text)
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
            enabled = QCheckBox(tr("Rule enabled"))
            enabled.setObjectName("enabled")
            enabled.setChecked(v.get("enabled", True))
            enabled.toggled.connect(lambda value: edit("enabled", value))
            box.addWidget(enabled)
        if k == "pickup":
            number("dock_ms", tr("Minimum time on Puck"), 1250)
            number("settle_ms", tr("Wait after removal"), 450)
            number("window_ms", tr("Grip detection window"), 5000)
        elif k == "low":
            box.addWidget(label(tr("Trigger when charge"), "muted"))
            direction = combo({False: tr("Falls to"), True: tr("Rises to")})
            direction.setObjectName("rising")
            direction.setCurrentIndex(int(v.get("rising", False)))
            box.addWidget(direction)
            percent = number("value", tr("Percentage"), 15, battery_limits(direction.currentData()))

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
                choose("first", tr("Shared first button") if stack.branches else tr("First button"), BUTTON_MAP, "L4")
            if not stack.branches:
                choose("second", tr("Second button"), BUTTON_MAP, "R4")
                number("hold_ms", tr("Hold time"), 600)
        elif k == "source":
            choose("source", tr("Connection"), {k: tr(name, slot=k) for k, name in SOURCES.items() if k != "all"}, "puck")
        elif k == "grip":
            choose("grip", tr("Require contact"), {key: tr(name) for key, name in GRIPS.items() if key!="any"}, "either")
        elif k == "battery":
            number("minimum", tr("Battery at least"), 20, (1, 100))
        elif k == "workspace":
            number("workspace", tr("Workspace"), 1).setEnabled(not reason)
        elif k == "launch":
            def browse():
                try:
                    edit("path", choose_app(self))
                    self.inspect()
                except ValueError as error:
                    self.tell(str(error))
            program = label(v.get("path") or tr("No application selected"), "muted")
            program.setWordWrap(True)
            box.addWidget(program)
            box.addWidget(button(tr("Choose application…"), browse))
        if k == "puck_unplugged":
            number("repeat_minutes", tr("Repeat every (minutes)"), Rule.repeat_minutes)
        elif k in EVENTS:
            number("cooldown_ms", tr("Cooldown"), 2000)
        hint = tr(HELP[k])
        if stack.branches:
            hint += " " + tr("Changes here affect all branches. Select a branch to simulate it.")
        tip = label(live_warning(reason) if reason else hint, "muted")
        tip.setWordWrap(True)
        box.addWidget(tip)
        box.addStretch()

    def refresh_history(self):
        if self.timer.isActive() and self.demo:
            self.stop_test()
            self.tell(tr("Simulation stopped."))
        self.history.clear()
        rows = self.owner.history
        if rows:
            self.history.addItems(rows[::-1])
            self.select_latest_event()
        else:
            self.history.addItem(tr("No events yet"))

    def select_latest_event(self):
        self.history.setCurrentRow(self.history.count()-1)
        self.history.scrollToBottom()

    def stop_test(self):
        self.timer.stop()
        current = self.board.selected
        branch = current and self.board.root(current[0]) is not current[0]
        self.test.setText("▶   " + tr("Simulate branch") if branch else "▶   " + tr("Simulate rule"))
        self.board.playing = None
        self.board.update()

    def flash(self, rule):
        for root in self.board.visible_roots():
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
            self.tell(tr("Simulation stopped."))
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
            self.test.setText("■   " + tr("Stop simulation"))
            self.history.clear()
            self.simulation_message()
        self.advance()
        self.timer.start(450 if dry else 150)

    def simulation_message(self):
        self.tell(tr("Simulation assumes a match. Existing Live rules are still active.")
                  if self.owner.mode == "Live" else tr("Simulation assumes a match. No desktop actions run."))

    @staticmethod
    def simulation_step(step, stack, index):
        return tr("Simulation  {step:02}   ·   {text}", step=step, text=stack.blocks[index].title)

    def advance(self):
        if self.step_index >= len(self.play_path) or self.play_path[0][0] not in self.board.stacks:
            self.stop_test()
            if self.demo:
                self.tell(tr("Simulation complete. No desktop actions were sent."))
            return
        stack, index = self.play_path[self.step_index]
        self.board.playing = (stack, index)
        if self.demo:
            self.history.addItem(self.simulation_step(self.step_index+1, stack, index))
            self.select_latest_event()
        self.step_index += 1
        self.board.update()

    def compile_rules(self):
        if self.board.dragging:
            raise ValueError(tr("Finish moving the step first."))
        rules = []
        for group, root in enumerate(self.board.stacks, 1):
            if not root.blocks:
                self.board.focus_rule(root)
                raise ValueError(tr("Drag a trigger onto the blank canvas or delete this draft rule."))
            for lane in root.branches or [root]:
                try:
                    rule = root.compile_path(lane, group if root.branches else 0)
                    if rule in rules:
                        raise ValueError(tr("This rule duplicates another rule."))
                except ValueError:
                    self.board.focus_rule(root)
                    self.board.select((lane, 0))
                    self.board.reveal(lane, 0)
                    raise
                rules.append(rule)
        if len(rules)>100:
            raise ValueError(tr("Keep at most 100 rules."))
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
                            raise ValueError(tr("File → Automation permissions ·") + " " + denied)
                        if reason := platform_limit(action.action):
                            raise ValueError(live_warning(reason))
                        if action.action=="launch" and not executable(action.path):
                            raise ValueError(tr("Choose a valid local executable before enabling Live mode."))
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
        self.tell(tr("Saved   ·   {mode}   ·   {enabled} enabled", mode=self.mode.names[mode], enabled=enabled))
        self.refresh_history()

    def load_file(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Import into Preview"), "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "rb") as f:
                data = f.read(262145)
            if len(data)>262144:
                raise ValueError(tr("Rule files must be smaller than 256 KiB."))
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
                raise ValueError(tr("Keep at most 100 rules."))
            if additions:
                self.board.record()
                self.board.append_rules(additions)
                self.board.select((self.board.stacks[-1], 0))
                self.board.fit()
                self.changed()
            self.mode.setCurrentText("Preview")
            self.tell(tr("Added {count} rules. Apply to switch to Preview.", count=len(additions)))
        except (ValueError, TypeError, RecursionError, OSError) as exc:
            self.tell(tr("Import failed.") + " " + str(exc))

    def export_file(self):
        try:
            rules = self.compile_rules()
            if not rules:
                raise ValueError(tr("Add a rule before exporting."))
            path, _ = QFileDialog.getSaveFileName(self, tr("Export rules"), "triton-rules.json", "JSON (*.json)")
            if path:
                Path(path).write_text(export_rules(rules), encoding="utf-8")
                self.tell(tr("Exported rules. Program paths and Live mode stay on this computer."))
        except (OSError, ValueError) as exc:
            self.tell(str(exc))


BUTTON_MAP = {key: key for key in BUTTONS}
