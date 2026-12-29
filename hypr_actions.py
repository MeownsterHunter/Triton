# SPDX-License-Identifier: GPL-3.0-only
"""Run ordered Hyprland actions without blocking Qt or keeping a helper alive."""
from i18n import mark, tr
import json
import re
from time import monotonic

from PySide6.QtCore import QObject, QProcess, QTimer, Signal


def steam_window(clients):
    for c in clients:
        if (c.get("class", "").lower() == "steam" and c.get("mapped") and not c.get("hidden")
                and ("big picture" in c.get("title", "").lower() or c.get("fullscreen") == 2)
                and re.fullmatch(r"0x[0-9a-fA-F]+", c.get("address", ""))):
            return c
    return None


def target_output(monitors, workspaces, workspace):
    assigned = next((w.get("monitor") for w in workspaces if w.get("id") == workspace), None)
    candidates = [m for m in monitors if not m.get("disabled")]
    for test in (lambda m: m["name"] == assigned, lambda m: m.get("focused") and m.get("description"),
                 lambda m: m.get("description"), lambda m: m.get("focused")):
        for m in candidates:
            if test(m) and re.fullmatch(r"[a-zA-Z0-9_.-]+", m["name"]):
                return m["name"]
    raise ValueError(tr("No display available"))


def query(name):
    return ("-j", name)


def dispatch(action):
    return ("dispatch", f"hl.dsp.{action}")


def sequence(rule, send):
    """Yield a hyprctl command or wait in milliseconds. No synthetic input."""
    destination = next((a.workspace for a in rule.actions if a.action == "workspace"), None)
    outputs = yield query("monitors")
    workspaces = (yield query("workspaces")) if destination else []
    output = target_output(outputs, workspaces, destination)
    selected = None
    for action in rule.actions:
        if action.action in ("display", "wake"):
            for delay in (700, 1400, 2100, 3000):
                yield dispatch(f'dpms({{action="on",monitor="{output}"}})')
                yield delay
                displays = yield query("monitors")
                if any(m["name"] == output and m.get("dpmsStatus") for m in displays):
                    break
            else:
                return mark("Wake unconfirmed")
            if action.action == "display":
                continue
        if action.action in ("workspace", "steam", "wake", "launch", "show"):
            deadline = monotonic() + 120
            while (yield query("locked")).get("locked") is not False:
                if monotonic() >= deadline:
                    return mark("Desktop locked")
                yield 750
        if action.action == "workspace":
            selected = action.workspace
            yield dispatch(f'focus({{monitor="{output}"}})')
            yield dispatch(f"focus({{workspace={selected}}})")
            continue
        if action.action == "wake":
            from triton_automation import Action
            action = Action("steam")
        if not send(action, rule.trigger):
            return mark("Unavailable")
        if action.action != "steam" or selected is None:
            continue
        deadline = monotonic() + 75
        while monotonic() < deadline:
            yield 750
            if (yield query("locked")).get("locked") is not False:
                return mark("Desktop locked")
            client = steam_window((yield query("clients")))
            if client is None:
                continue
            address = client["address"]
            if client.get("workspace", {}).get("id") != selected:
                yield dispatch(f'window.move({{window="address:{address}",workspace={selected},follow=true}})')
            if (yield query("activewindow")).get("address") != address:
                yield dispatch(f'focus({{window="address:{address}"}})')
            active = yield query("activeworkspace")
            if (active.get("id") == selected and active.get("monitor") == output
                    and (yield query("activewindow")).get("address") == address):
                break
        else:
            return mark("Focus unconfirmed")
    return mark("Sent")


class HyprActions(QObject):
    finished = Signal(str)

    def __init__(self, parent, rule, send):
        super().__init__(parent)
        self.steps = sequence(rule, send)
        self.command = QProcess(self)
        self.command.finished.connect(self.result)
        self.command.errorOccurred.connect(self.error)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.resume)

    def stop(self):
        self.timer.stop()
        self.steps = None
        if self.command.state() != QProcess.ProcessState.NotRunning:
            self.command.kill()
            self.command.waitForFinished(1000)
        self.deleteLater()

    def error(self, *_):
        if self.steps is not None:
            self.finished.emit(mark("Failed"))

    def resume(self):
        if self.command.state() != QProcess.ProcessState.NotRunning:
            self.error()
        else:
            self.advance()

    def advance(self, result=None):
        if self.steps is None:
            return
        try:
            step = self.steps.send(result)
        except StopIteration as done:
            self.finished.emit(done.value)
            return
        except (AttributeError, ValueError, TypeError, KeyError, OSError, RuntimeError):
            self.error()
            return
        if isinstance(step, int):
            self.timer.start(step)
        else:
            self.timer.start(5000)
            self.command.start("/usr/bin/hyprctl", list(step))

    def result(self, code, status):
        if self.steps is None:
            return
        self.timer.stop()
        if code or status != QProcess.ExitStatus.NormalExit:
            self.error()
            return
        data = bytes(self.command.readAllStandardOutput()).strip()
        if self.command.arguments()[0] == "dispatch":
            if data != b"ok":
                self.error()
            else:
                self.advance()
            return
        try:
            self.advance(json.loads(data))
        except (ValueError, RecursionError):
            self.error()
