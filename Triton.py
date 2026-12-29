#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Triton • Steam Controller (2026) monitor for Linux and Windows with Python 3 and PySide6.
Queries dock state and firmware builds and requests temporary motion data for the Gyro chart or 3D view.
No network, firmware updates, pairing, input grabs or Steam configuration edits.
"""

import os
import signal
import subprocess
import struct
import sys
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from math import cos, hypot, pi, sin
from pathlib import Path
from statistics import median
from time import gmtime, monotonic, strftime

from PySide6.QtCore import (
    QEvent,
    QPoint,
    QPointF,
    QRectF,
    QSettings,
    QSocketNotifier,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
    QShortcut,
    QTransform,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QLabel,
    QVBoxLayout,
    QMenu,
    QMessageBox,
    QPushButton,
    QToolTip,
    QSystemTrayIcon,
    QWidget,
)

# Arch runs the entry point in isolated mode, with modules under /usr/share.
if not getattr(sys, "frozen", False):
    entry = Path(__file__).resolve()
    module_dir = entry.parent
    if entry.name == "triton-monitor":
        module_dir = entry.parent.parent / "share" / "triton-monitor"
    if str(module_dir) not in sys.path:
        sys.path.insert(0, str(module_dir))

import i18n
from i18n import mark, tr
from automation_ui import Automations
from desktop_runtime import Instance, login
from triton_automation import Reading

VERSION = "0.1.5alpha1"
AFFILIATION = mark("Triton is an independent, open-source project. Valve Corporation does not sponsor, endorse, or support Triton and is not affiliated with the project.")
TRADEMARKS = mark("Valve, Steam, and the Steam logo are trademarks or registered trademarks of Valve Corporation. Triton refers to the Steam Controller and Steam Controller Puck to identify compatible hardware. All other trademarks belong to their respective owners.")
HARDWARE_NOTICE = mark("Triton is an unofficial hardware monitoring utility. Sensor readings and diagnostic information are provided for informational purposes only. Use Triton at your own risk.")
WINDOWS = sys.platform == "win32"
if WINDOWS:
    import winhid
else:
    import fcntl

SANS = "Segoe UI" if WINDOWS else "Adwaita Sans"
MONO = "Consolas" if WINDOWS else "JetBrainsMono NFM"


# Layout and units follow SDL joystick/hidapi/steam/controller_structs.h
# and SDL_hidapi_steam_triton.c. The leading byte is the HID report ID.
@dataclass(frozen=True, slots=True)
class Sample:
    time: float
    seq: int
    keys: int
    analog: tuple
    tick: int
    motion: tuple
    tick_us: int = 1


def parse(buf, now):
    if not buf or buf[0] not in (0x42, 0x45, 0x47) or len(buf) < 46:
        return None
    stamped = buf[0] == 0x47
    seq, keys, *axes = struct.unpack_from("<BI6h", buf, 1)
    axes += struct.unpack_from("<hhHhhH", buf, 20 if stamped else 18)
    tick = struct.unpack_from("<H" if stamped else "<I", buf, 32 if stamped else 30)[0]
    return Sample(now, seq, keys, tuple(axes), tick, struct.unpack_from("<6h", buf, 34), 32 if stamped else 1)


GRIP_BITS = (29, 28)
POWER = {0: mark("Reset"), 1: mark("On battery"), 2: mark("Charging"), 3: mark("Checking power"), 4: mark("Full")}


@dataclass(frozen=True, slots=True)
class RadioView:
    port: str
    points: tuple
    edges: tuple
    wired: bool
    signal: int | None = None
    controller_fw: int | None = None
    puck_fw: int | None = None


# Off-puck residuals reached 1.74 V in the walk test. Powered readings
# started at 4.74 V. Allow two missed 3.5 s reports before dropping power.
DOCK_MIN_MV = 4000
POWER_MAX_AGE = 8.0


def docked(ch, dock, now):
    """Only the selected controller's fresh input voltage can confirm contact."""
    return bool(
        ch
        and dock
        and ch.port == dock.port
        and ch.label != "USB-C"
        and (dock.last or dock.info.dock) == "Docked"
        and ch.battery
        and ch.power_time >= dock.since
        and 0 <= now - ch.power_time < POWER_MAX_AGE
        and ch.battery[3] >= DOCK_MIN_MV
    )


# Linux HIDIOCSFEATURE(64) and HIDIOCGFEATURE(64). The first byte chooses
# the controller (1) or the puck itself (2). No pairing or flash commands.
SET_FEATURE = 0xC0404806
GET_FEATURE = 0xC0404807


def firmware_id(reply, report):
    if len(reply) < 3 or reply[:2] != bytes((report, 0x83)):
        return None
    length = reply[2]
    if length % 5 or length > len(reply) - 3:
        return None
    attrs = dict(struct.iter_unpack("<BI", reply[3 : 3 + length]))
    # Attribute 4 is the firmware build timestamp. Attribute 10 is the bootloader.
    if attrs.get(1) == (0x1302 if report == 1 else 0x1304):
        return attrs.get(4) or None
    return None


def query_feature(fd, report, command):
    request = bytearray(64)
    request[:2] = bytes((report, command))
    try:
        if WINDOWS:
            return winhid.feature(fd, request)
        if fcntl.ioctl(fd, SET_FEATURE, request) != 64:
            return b""
        reply = bytearray(64)
        reply[0] = report
        size = fcntl.ioctl(fd, GET_FEATURE, reply)
    except OSError:
        return b""
    return reply[:size]


def read_info(fd, report):
    if WINDOWS:
        try:
            fd = winhid.connect(fd)
        except OSError:
            return None, ""
    try:
        dock = ""
        if report == 2:
            # B4 on interface 6 reports the puck contact. On 2–5 it would
            # report the wireless link of a particular controller instead.
            reply = query_feature(fd, 2, 0xB4)
            if reply[:3] == bytes((2, 0xB4, 1)) and len(reply) >= 4:
                dock = {1: "Undocked", 2: "Docked"}.get(reply[3], "")
        return firmware_id(query_feature(fd, report, 0x83), report), dock
    finally:
        if WINDOWS:
            fd.close()
        else:
            os.close(fd)


class DeviceInfo:
    """One lookup per connection, with bounded retries for a busy device."""

    def __init__(self, report):
        self.report = report
        self.path = None
        self.build = self.pending = None
        self.dock = ""
        self.attempts = self.retry_at = 0

    def poll(self, fd, pool, now):
        if self.pending is not None and self.pending.done():
            build, dock = self.pending.result()
            self.build = build or self.build
            self.dock = dock or self.dock
            self.pending = None
        if (
            fd is not None
            and (self.build is None or (self.report == 2 and not self.dock))
            and self.pending is None
            and self.attempts < 3
            and now >= self.retry_at
        ):
            self.attempts += 1
            self.retry_at = now + 2
            try:
                copy = self.path if WINDOWS else os.dup(fd)
            except OSError:
                return
            self.pending = pool.submit(read_info, copy, self.report)


def set_motion(fd, enabled):
    # SDL's SETTING_IMU_MODE only. Leave Steam's input mappings untouched.
    request = bytearray(64)
    request[:6] = bytes((1, 0x87, 3, 0x30, 0x18 if enabled else 0, 0))
    try:
        if WINDOWS:
            return fd.send_feature_report(bytes(request)) == 64
        return fcntl.ioctl(fd, SET_FEATURE, request) == 64
    except OSError:
        return False


class Dock:
    """Interface 6 belongs to the whole receiver, not any one radio slot."""

    def __init__(self, port):
        self.port = port
        self.fd = self.watcher = None
        self.info = DeviceInfo(2)
        self.last = ""
        self.since = 0.0

    def ingest(self, buf, t):
        if buf[:2] in (b"\x79\x01", b"\x79\x02"):
            state = "Docked" if buf[1] == 2 else "Undocked"
            if state != (self.last or self.info.dock):
                self.since = t
            self.last = state


class Channel:
    def __init__(self, label, port="", slot=None):
        self.port, self.slot = port, slot
        self.info = DeviceInfo(1)
        self.motion_owned = False
        self.motion_after = self.motion_tries = 0
        self.signal = self.trace = self.orientation = None
        self.trail = deque(maxlen=512)
        self._label = label
        self.sample = self.battery = None
        self.power_time = self.imu_time = 0
        self.rate = None
        self.lit = [0.0] * 32
        self.rate_start = self.rate_time = None
        self.reports = 0
        self.gaps = 0
        self.fd = self.watcher = None

    @property
    def label(self):
        return tr("Puck slot {slot}", slot=self.slot) if self.slot else self._label

    def request_motion(self, now):
        # Observe first so streams already started by Steam stay under its control.
        if (
            self.fd is None
            or now < self.motion_after
            or now - self.sample.time > 0.15
            or now - self.imu_time < 0.5
            or self.info.pending is not None
        ):
            return
        self.motion_tries += 1
        self.motion_after = now + (1.5 if self.motion_tries < 3 else 8.)
        if set_motion(self.fd, True):
            self.motion_owned = True

    def release_motion(self):
        if self.motion_owned and self.fd is not None:
            if not set_motion(self.fd, False):
                print(tr("Could not stop the requested motion stream."), file=sys.stderr)
        self.motion_owned = False
        self.motion_tries = 0

    def clear(self):
        path = self.info.path
        self.info = DeviceInfo(1)
        self.info.path = path
        self.motion_owned = False
        self.motion_tries = self.motion_after = 0
        self.sample = self.battery = self.rate = None
        self.imu_time = self.power_time = 0
        if self.orientation:
            self.orientation.reset()
        self.gaps = 0
        self.signal = None
        self.rate_start = self.rate_time = None
        self.reports = 0
        self.trail.clear()
        if self.trace is not None:
            self.trace.clear()
        self.lit[:] = [0.0] * 32

    def ingest(self, buf, t):
        if not buf:
            return
        # OpenPuck PROTOCOL.md §3.4: payload byte 8 follows the HID ID.
        if buf[0] == 0x7B and len(buf) == 13:
            dbm = struct.unpack_from("b", buf, 9)[0]
            if -127 <= dbm <= 0:
                self.signal = t, dbm
                if self.trace is not None and self.trace.mode == RADIO:
                    self.trace.signal(t, dbm)
            return
        # Power can be the first report after a connection gap. Clear the
        # previous session before accepting either kind of controller data.
        if self.sample and t - self.sample.time > 1 and buf[0] in (0x42, 0x43, 0x45, 0x47):
            self.clear()
        if buf[0] == 0x43 and len(buf) >= 15:
            state, percent, mv, _, vin, _, iin, _ = struct.unpack_from("<BB6H", buf, 1)
            if percent <= 100:
                self.battery = state, percent, mv, vin, iin
                self.power_time = t
            return
        if buf[:2] == b"\x79\x01":
            self.clear()
            return
        s = parse(buf, t)
        if s is None:
            return
        prev = self.sample
        fresh = prev is not None and prev.tick_us == s.tick_us and prev.tick != s.tick
        if prev:
            if fresh:
                self.imu_time = t
                self.motion_tries = 0
                if self.orientation:
                    self.orientation.ingest(s)
            if (s.seq - prev.seq) % 256 != 1:
                self.gaps += 1
        self.sample = s
        # Hold brief button presses for visibility. Grip indicators follow raw contact.
        changed = s.keys ^ (prev.keys if prev else 0)
        while changed:
            k = changed.bit_length() - 1
            if k not in GRIP_BITS and s.keys & (1 << k):
                self.lit[k] = t + 0.085
            changed ^= 1 << k
        # One count per half-second, with a rolling one-second rate.
        self.reports += 1
        if self.rate_start is None:
            self.rate_start = self.rate_time = (t, self.reports)
        elif t - self.rate_time[0] >= 0.5:
            start, count = self.rate_start
            self.rate = (self.reports - count) / (t - start)
            self.rate_start, self.rate_time = self.rate_time, (t, self.reports)
        if self.trace is not None:
            if self.trace.mode != RADIO:
                self.trace.record(s, fresh)
            if s.keys & 0x02200000:
                a = s.analog
                self.trail.append((t, s.keys, a[6], a[7], a[9], a[10]))
                while self.trail[0][0] < t - 0.38:
                    self.trail.popleft()
            elif self.trail:
                self.trail.clear()


def endpoints():
    # Only allow Valve's wired Triton and Proteus radio and dock interfaces.
    for node in Path("/sys/class/hidraw").glob("hidraw*"):
        try:
            dev = (node / "device").resolve(strict=True)
            vendor, product = dev.name.split(".")[0].split(":")[1:]
            interface = int((dev.parent / "bInterfaceNumber").read_text().strip(), 16)
        except (OSError, ValueError):
            continue
        if vendor != "28DE":
            continue
        if product == "1304" and 2 <= interface <= 6:
            yield dev, node.name, interface
        elif product == "1302" and interface == 0:
            yield dev, node.name, 0


class Receiver:
    def __init__(self, owner):
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.channels = {}
        self.puck_present = False
        self.denied = False
        self.timer = QTimer(owner)
        self.timer.timeout.connect(self.scan)
        self.timer.start(1250)
        if WINDOWS:
            self.port_ids = {}
            self.reader = QTimer(owner)
            self.reader.setTimerType(Qt.TimerType.PreciseTimer)
            self.reader.timeout.connect(self.drain)
        self.scan()

    def drain(self):
        for key in tuple(self.channels):
            self.read(key)

    def scan(self):
        self.denied = False
        try:
            present = winhid.discover() if WINDOWS else list(endpoints())
        except OSError:
            self.denied = True
            return
        # A sleeping controller and a denied HID handle both leave the USB Puck present.
        self.puck_present = any(2 <= interface <= 6 for _, _, interface in present)
        for dev in self.channels.keys() - {row[0] for row in present}:
            self.remove(dev)
        for dev, name, interface in present:
            if dev in self.channels:
                continue
            try:
                if WINDOWS:
                    fd = winhid.connect(dev)
                    port = self.port_ids.setdefault(name, str(len(self.port_ids) + 1))
                else:
                    fd = os.open("/dev/" + name, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
                    if (Path("/sys/class/hidraw") / name / "device").resolve() != dev:
                        os.close(fd)
                        continue
                    port = dev.parent.parent.name
            except OSError:
                self.denied = True
                continue
            if interface == 6:
                ch = Dock(port)
            elif interface == 0:
                ch = Channel("USB-C", port)
            else:
                ch = Channel("Puck", port, interface - 1)
            self.channels[dev] = ch
            ch.fd = fd
            ch.info.path = dev
            if isinstance(ch, Dock):
                ch.info.poll(fd, self.pool, monotonic())
            if not WINDOWS:
                ch.watcher = QSocketNotifier(fd, QSocketNotifier.Type.Read, self.timer)
                ch.watcher.activated.connect(lambda *_, key=dev: self.read(key))
        if WINDOWS:
            if self.channels and not self.reader.isActive():
                self.reader.start(4)
            elif not self.channels:
                self.reader.stop()

    def read(self, dev):
        ch = self.channels.get(dev)
        if not ch:
            return
        for _ in range(128):
            if ch.fd is None:  # Shutdown can interrupt this drain loop.
                return
            try:
                raw = winhid.receive(ch.fd) if WINDOWS else os.read(ch.fd, 128)
            except BlockingIOError:
                return
            except OSError:
                raw = None
            if not raw:
                self.remove(dev)
                return
            ch.ingest(raw, monotonic())

    def remove(self, dev):
        ch = self.channels.pop(dev)
        if isinstance(ch, Channel):
            ch.release_motion()
        if WINDOWS:
            ch.fd.close()
        else:
            ch.watcher.setEnabled(False)
            ch.watcher.deleteLater()
            os.close(ch.fd)
        ch.fd = None

    def stop(self):
        self.timer.stop()
        if WINDOWS:
            self.reader.stop()
        for dev in list(self.channels):
            self.remove(dev)
        self.pool.shutdown(wait=False)

    def inputs(self):
        return sorted(
            (c for c in self.channels.values() if isinstance(c, Channel)),
            key=lambda c: (c.port, c.slot or 0),
        )

    def active(self, t):
        return [c for c in self.inputs() if c.sample and t - c.sample.time < 0.85]

    def dock_for(self, ch):
        return next(
            (
                d
                for d in self.channels.values()
                if isinstance(d, Dock) and (ch is None or d.port == ch.port)
            ),
            None,
        )

    def radio(self, ch, t):
        dock = self.dock_for(ch)
        port = ch.port if ch else dock.port if dock else ""
        trace = ch.trace if ch else None
        radio = trace is not None and trace.mode == RADIO
        points = tuple((x - t + 60, y) for x, y in trace.rows if x >= t - 60) if radio else ()
        edges = tuple((x - t + 60, y) for x, y in trace.events if x >= t - 60) if radio else ()
        signal = ch.signal[1] if ch and ch.signal and t - ch.signal[0] < 3 else None
        if dock:
            dock.info.poll(dock.fd, self.pool, t)
        return RadioView(
            port,
            points,
            edges,
            bool(ch and ch.label == "USB-C"),
            signal,
            ch.info.build if ch else None,
            dock.info.build if dock else None,
        )


def mix(a, b, fraction):
    x, y = QColor(a), QColor(b)
    return QColor(
        *(round(v + (w - v) * fraction) for v, w in zip(x.getRgb()[:3], y.getRgb()[:3]))
    ).name()


class Theme:
    """Derive controls, graph grids and controller highlights once per palette."""

    def __init__(self, name, bg, panel, text, left, right, third, green):
        self.name = name
        self.bg, self.panel, self.text = bg, panel, text
        self.left, self.right, self.third, self.green = left, right, third, green
        light = QColor(bg).lightness() > 128
        self.light = light
        self.undocked_fill = mix(green, "#91ffbf", 0.80) if light else green
        self.docked_fill = green if light else mix(panel, green, 0.14)
        self.docked_edge = green if light else mix(panel, green, 0.4)
        self.docked_ink = "#ffffff" if light else green
        self.soft = mix(panel, text, 0.76)
        self.dim = mix(panel, text, 0.70 if light else 0.61)
        self.edge = mix(panel, text, 0.18 if light else 0.13)
        self.control = mix(panel, text, 0.065)
        self.control_edge = mix(panel, text, 0.24 if light else 0.19)
        self.control_text = mix(panel, text, 0.86)
        # Recessed readouts and raised buttons use the same light direction.
        self.well_top = mix(panel, "#000000", 0.10 if light else 0.55)
        self.well_base = mix(panel, "#000000", 0.035 if light else 0.17)
        self.well_edge = mix(panel, "#000000", 0.18 if light else 0.62)
        self.well_rim = "#ffffff" if light else mix(panel, text, 0.16)
        self.button_top = mix(panel, "#ffffff" if light else text, 0.75 if light else 0.13)
        self.button_base = mix(panel, text, 0.08 if light else 0.04)
        self.button_rim = "#ffffff" if light else mix(panel, text, 0.24)
        self.selected = mix(panel, left, 0.15 if light else 0.23)
        self.selected_edge = mix(panel, left, 0.64 if light else 0.48)
        self.selected_text = mix(left, text, 0.28 if light else 0.38)
        self.focus_edge = mix(left, text, 0.1)
        self.stage = (mix(panel, left, 0.11), panel, mix(panel, bg, 0.30))
        self.dot = mix(panel, text, 0.15)
        self.grid = mix(panel, text, 0.17 if light else 0.14)
        self.subgrid = mix(panel, text, 0.10)
        # The hardware is always dark, even on a light interface.
        self.pad_left = mix(left, "#ffffff", 0.39) if light else left
        self.pad_right = mix(right, "#ffffff", 0.39) if light else right
        self.led = mix(green, "#ffffff", 0.4) if light else green
        self.shell = ("#485362", "#313a48", "#242d39", "#151d29", "#121822")
        if name == "Triton":
            self.edge, self.soft, self.dim = "#263243", "#a8b8ca", "#7e92a9"
            self.control, self.control_edge, self.control_text = "#192432", "#304052", "#becddd"
            self.selected, self.selected_edge, self.selected_text = "#294252", "#3f737b", "#a6fcf0"
            self.focus_edge = "#6fa7be"
            self.stage = ("#1d2d40", "#111a26", "#0f1722")
            self.dot, self.grid, self.subgrid = "#2a3a4c", "#2c3b4e", "#223042"
        else:
            tint = mix(self.pad_left, self.pad_right, 0.28)
            self.shell = tuple(mix(c, tint, 0.13) for c in self.shell)

    @property
    def grips(self):
        return ((tr("No contact"), self.soft), (tr("Left"), self.left),
                (tr("Right"), self.right), (tr("Both"), self.third))


THEMES = {
    t.name: t
    for t in (
        # name          background panel     text      left      right     third     live
        Theme("Triton", "#0b1018", "#111924", "#eff4fb", "#54ddd6", "#ffab73", "#c6a8ff", "#72e1a7"),
        Theme("Midnight", "#080d21", "#101933", "#e9efff", "#73bbff", "#e9a6ff", "#ffd787", "#62e3c0"),
        Theme("Orchid", "#180e25", "#251738", "#faf1ff", "#c3a3ff", "#ff92bf", "#7de6eb", "#88edb6"),
        Theme("Ember", "#1a100e", "#2b1915", "#fff3e7", "#ff9966", "#ffdc7a", "#80d4e3", "#b8e787"),
        Theme("Evergreen", "#071912", "#10271f", "#e8fff0", "#74e4a9", "#efcc74", "#9bc3fc", "#a3ec83"),
        Theme("Glacier", "#071923", "#102833", "#e6f8ff", "#70e4ff", "#a1afff", "#ffba8e", "#80e9b0"),
        Theme("Cherry", "#200e19", "#321724", "#fff0f4", "#ff91ad", "#87e5d9", "#ffc58a", "#99ecba"),
        Theme("Graphite", "#111214", "#1c1e21", "#f7f7f8", "#e0e5ee", "#ffb765", "#9bc4fe", "#97deac"),
        Theme("Neon", "#050509", "#101018", "#ffffff", "#c7ff42", "#ff7bd4", "#51e6ff", "#47ffc1"),
        Theme("Daylight", "#e5edf6", "#f9fcff", "#122541", "#00618e", "#b14016", "#7133a8", "#087249"),
        Theme("Sand", "#efe6d5", "#fff9ec", "#352611", "#006d60", "#a83422", "#68449e", "#357024"),
    )
}

A = Qt.AlignmentFlag
CENTER = A.AlignCenter
START, END = A.AlignVCenter | A.AlignLeft, A.AlignVCenter | A.AlignRight


def color(c, opacity=1):
    q = QColor(c)
    q.setAlphaF(opacity)
    return q


def ramp(x, y, w, h, *colors):
    g = QLinearGradient(x, y, x + w, y + h)
    for i, c in enumerate(colors):
        g.setColorAt(i / (len(colors) - 1), QColor(c))
    return g


def radial(x, y, r, *colors):
    g = QRadialGradient(x, y, r)
    for i, c in enumerate(colors):
        g.setColorAt(i / (len(colors) - 1), QColor(c))
    return g


STICK_DOTS = [QPointF(20.5 * cos(j * pi / 12), 20.5 * sin(j * pi / 12)) for j in range(24)]


@lru_cache(maxsize=64)
def text_font(size, bold, mono):
    f = QFont(MONO if mono else SANS)
    f.setPixelSize(size)
    f.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return f


@lru_cache(maxsize=64)
def theme_icon(name, size):
    entry = Path(__file__).absolute()
    folder = entry.parent / "themes"
    if entry.name == "triton-monitor":
        folder = entry.parent.parent / "share" / "triton-monitor" / "themes"
    image = QPixmap(str(folder / (name + ".png")))
    if image.isNull():
        raise FileNotFoundError(f"Missing icon for {name}")
    return image.scaledToHeight(size, Qt.TransformationMode.SmoothTransformation)


class Art:
    def __init__(self, painter, theme):
        self.theme = theme
        self.p = painter
        self.p.setLayoutDirection(Qt.LayoutDirection.LeftToRight)  # Fixed axes, numeric signs and telemetry units.
        self.p.setRenderHint(QPainter.RenderHint.Antialiasing)

    def style(self, fill, stroke=None, thickness=1):
        self.p.setBrush(
            QBrush(QColor(fill) if isinstance(fill, str) else fill) if fill else Qt.BrushStyle.NoBrush
        )
        self.p.setPen(
            QPen(
                QColor(stroke),
                thickness,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            if stroke
            else Qt.PenStyle.NoPen
        )

    def box(self, x, y, w, h, r, fill, stroke=None, thickness=1):
        self.style(fill, stroke, thickness)
        self.p.drawRoundedRect(QRectF(x, y, w, h), r, r)

    def dot(self, x, y, r, fill, stroke=None, thickness=1):
        self.style(fill, stroke, thickness)
        self.p.drawEllipse(QPointF(x, y), r, r)

    def line(self, x, y, u, v, c=None, w=1):
        self.style(None, c or self.theme.edge, w)
        self.p.drawLine(QPointF(x, y), QPointF(u, v))

    def txt(self, x, y, w, txt, size=14, c=None, align=START, bold=False, mono=False):
        text = str(txt)
        face = text_font(size, bold, mono)
        if i18n.language() != "en" and len(text) > 2:
            width = QFontMetrics(face).horizontalAdvance(text)
            if width > w:
                face = text_font(max(10, int(size*w/width)), bold, mono)
                text = QFontMetrics(face).elidedText(text, Qt.TextElideMode.ElideRight, int(w))
        self.p.setFont(face)
        self.p.setPen(QColor(c or self.theme.text))
        self.p.drawText(QRectF(x, y - size, w, size * 2), align | A.AlignAbsolute, text)

    def inset(self, x, y, w, h, radius=10):
        t = self.theme
        self.box(x, y+1, w, h, radius, t.well_rim)
        self.box(x, y, w, h, radius, ramp(x, y, 0, h, t.well_top, t.well_base), t.well_edge)

    def icon(self, x, y, live=True):
        size = max(16, round(62 * self.p.transform().m11() * self.p.device().devicePixelRatioF()))
        img = theme_icon(self.theme.name, size)
        self.p.save()
        self.p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.p.drawPixmap(QRectF(x - 23, y - 31, 62, 62), img, QRectF(img.rect()))
        self.p.restore()

    def shell(self):
        p = self.p
        body = QPainterPath(QPointF(400, 66))
        body.cubicTo(538, 66, 563, 62, 580, 115)
        body.cubicTo(606, 189, 636, 312, 611, 356)
        body.cubicTo(600, 378, 582, 382, 560, 380)
        body.cubicTo(524, 377, 541, 320, 494, 318)
        body.cubicTo(444, 316, 356, 316, 306, 318)
        body.cubicTo(259, 320, 276, 377, 240, 380)
        body.cubicTo(218, 382, 200, 378, 189, 356)
        body.cubicTo(164, 312, 194, 189, 220, 115)
        body.cubicTo(237, 62, 262, 66, 400, 66)
        body.closeSubpath()
        for offset in (15, 10, 6):
            if self.theme.light:
                self.style("#0b02060b", "#0602060b", offset * 1.4)
            else:
                self.style("#4402060b", "#1802060b", offset * 1.4)
            p.drawPath(body.translated(0, offset))
        self.style(ramp(0, 66, 0, 316, *self.theme.shell), "#647286", 1.3)
        p.drawPath(body)
        p.save()
        p.setClipPath(body)
        for x in (189, 611):
            self.dot(
                x,
                255,
                118,
                radial(
                    x,
                    255,
                    118,
                    color(self.theme.pad_left if x < 400 else self.theme.pad_right, 0.21),
                    "#00283748",
                ),
            )
        inset = QPainterPath(QPointF(200, 375))
        inset.cubicTo(257, 175, 222, 173, 325, 173)
        inset.lineTo(475, 173)
        inset.cubicTo(578, 173, 543, 175, 600, 375)
        self.style(ramp(0, 173, 0, 158, "#151b26", "#19202a", "#212936"), "#3b4555", 1)
        p.drawPath(inset)
        p.restore()
        for i in range(2):
            p.save()
            if i:
                p.translate(800, 0)
                p.scale(-1, 1)
            path = QPainterPath(QPointF(240, 371))
            path.cubicTo(205, 370, 181, 366, 194, 253)
            path.cubicTo(197, 221, 212, 157, 225, 124)
            self.style(None, "#415061", 0.8)
            p.drawPath(path)
            p.restore()

    def moving_controls(self, s, keys, trail):
        p = self.p

        def on(k):
            return bool(keys & (1 << k))

        a = s.analog
        for i, c in enumerate((self.theme.pad_left, self.theme.pad_right)):
            if a[i] > 0:
                p.save()
                if i:
                    p.translate(800, 0)
                    p.scale(-1, 1)
                p.translate(269, 68)
                p.rotate(-9)
                self.box(-27, -9, 56 * a[i] / 32767, 3, 1.5, c)
                p.restore()
            if on((25, 21)[i]):
                p.save()
                p.translate((316, 484)[i], 245)
                p.rotate(9 if not i else -9)
                base = 6 + i * 3

                def padpoint(values):
                    return values[base] * 41 / 32768, -values[base + 1] * 41 / 32768

                points = []
                for t, mask, lx, ly, rx, ry in reversed(trail):
                    if s.time - t > 0.38 or not mask & (1 << (25, 21)[i]):
                        break
                    x0, y0 = (rx, ry) if i else (lx, ly)
                    points.append(QPointF(x0 * 41 / 32768, -y0 * 41 / 32768))
                if points:
                    self.style(None, color(c, 0.21), 3.3)
                    p.drawPoints(points)
                u, v = padpoint(a)
                r = 7 + 13 * min(1, a[base + 2] / 32767) ** 0.5
                self.dot(u, v, r, color(c, 0.19), c, 1)
                self.dot(u, v, 3.8, c)
                p.restore()
            x = (335, 465)[i]
            touch = on((24, 20)[i])
            pressed = on((15, 5)[i])
            u = x + 11 * a[2 + 2 * i] / 32768
            v = 158 - 11 * a[3 + 2 * i] / 32768
            self.dot(u, v + 3, 23, "#090e14")
            self.dot(
                u,
                v,
                23,
                radial(u - 4, v - 8, 30, "#4d5a6b", "#26303e", "#121a25"),
                c if touch else "#738092",
                2 if touch else 1,
            )
            self.dot(
                u,
                v,
                18,
                c if pressed else radial(u + 5, v + 8, 25, "#495463", "#273341", "#16202e"),
                "#131a24",
            )
            self.dot(u, v, 14.5, None, color(c, 0.8 if touch else 0.3), 0.85)
            p.save()
            p.translate(u, v)
            self.style(None, "#718093", 1.2)
            p.drawPoints(STICK_DOTS)
            p.restore()

    def controls(self, keys, online):
        p = self.p

        def on(k):
            return bool(keys & (1 << k))

        for i, c in enumerate((self.theme.pad_left, self.theme.pad_right)):
            p.save()
            if i:
                p.translate(800, 0)
                p.scale(-1, 1)
            p.translate(269, 68)
            p.rotate(-9)
            self.box(-32, -12, 67, 20, 9, c if on((19, 9)[i]) else "#394657", "#8390a0")
            self.box(-27, -9, 56, 3, 1.5, "#202c39")
            p.restore()
        self.shell()
        for i, c in enumerate((self.theme.pad_left, self.theme.pad_right)):
            x = (320, 480)[i]
            down = on((14, 6)[i])
            self.box(x - 15, 89, 30, 14, 7, c if down else "#202935", "#10161e", 1.4)
            ink = "#0b1018" if down else "#a8b8ca"
            if not i:
                self.box(x - 5, 93, 7, 4, 0, None, ink, 0.8)
                self.box(x - 2, 95, 7, 4, 0, ink)
            else:
                for v in (93, 96, 99):
                    self.line(x - 5, v, x + 5, v, ink, 1)
            x = (316, 484)[i]
            touched = on((25, 21)[i])
            click = on((26, 22)[i])
            p.save()
            p.translate(x, 245)
            p.rotate(9 if not i else -9)
            self.box(-50, -49, 100, 101, 17, "#0b1019")
            self.box(
                -48,
                -48,
                96,
                96,
                16,
                ramp(0, -48, 0, 96, "#303b49", "#212a36"),
                c if touched else "#596779",
                2 if touched else 1,
            )
            if click:
                self.box(-47, -47, 94, 94, 15, color(c, 0.28))
            for step in range(-30, 31, 10):
                for row in range(-30, 31, 10):
                    self.dot(step, row, 0.7, "#546273")
            self.line(-5, 0, 5, 0, "#7e92a9", 0.7)
            self.line(0, -5, 0, 5, "#7e92a9", 0.7)
            p.restore()
            x = (335, 465)[i]
            self.dot(x, 160, 32, "#131b26", "#606e80", 1)
            self.dot(x, 159, 28, "#090e15", "#374454", 1.5)
            # Rear controls sit beside the front silhouette.
            x = (139, 661)[i]
            shoulder = (self.theme.left, self.theme.right)[i] if on((19, 9)[i]) else self.theme.soft
            self.txt(x - 38, 162, 76, ("LB", "RB")[i], 11, shoulder, CENTER, True, True)
            self.line(x, 150, x, 133, self.theme.edge)
            # Route the shoulder guides below the Puck and its USB connector.
            elbow = (196, 604)[i]
            self.line(x, 133, elbow, 123, self.theme.edge)
            self.line(elbow, 123, (225, 575)[i], 75, self.theme.edge)
            for j in range(2):
                lit = on(((17, 18), (7, 8))[i][j])
                y = 220 + 34 * j
                self.box(x - 19, y - 13, 38, 26, 7, c if lit else "#1b2634", "#354253")
                self.txt(
                    x - 20,
                    y,
                    40,
                    ("L", "R")[i] + str(j + 4),
                    12,
                    "#0b1018" if lit else "#a8b8ca",
                    CENTER,
                    True,
                    True,
                )
            grip = on(GRIP_BITS[i])
            p.save()
            if i:
                p.translate(800, 0)
                p.scale(-1, 1)
            arc = QPainterPath(QPointF(198, 238))
            arc.cubicTo(181, 320, 191, 362, 226, 368)
            self.style(None, color(c, 0.15 if grip else 0.04), 10)
            p.drawPath(arc)
            self.style(None, c if grip else "#4a5b6d", 3)
            p.drawPath(arc)
            p.restore()
        self.dot(
            400,
            95,
            7,
            radial(400, 95, 7, color(self.theme.led, 0.54), color(self.theme.led, 0))
            if online
            else "#303b4a",
        )
        self.dot(400, 95, 2.1, self.theme.led if online else "#7e92a9")
        self.dot(400, 127, 16, self.theme.pad_left if on(16) else "#1d2532", "#0d131b", 1.4)
        c = "#0b1018" if on(16) else "#cfdbe6"
        # Use a generic Home symbol for the controller's system button.
        home = QPainterPath(QPointF(391, 126))
        for x, y in (
            (400, 119),
            (409, 126),
            (407, 126),
            (407, 134),
            (402, 134),
            (402, 129),
            (398, 129),
            (398, 134),
            (393, 134),
            (393, 126),
        ):
            home.lineTo(x, y)
        home.closeSubpath()
        self.style(None, c, 1.8)
        p.drawPath(home)
        self.box(381, 237, 38, 18, 9, self.theme.pad_right if on(4) else "#303a47", "#090e16", 1.6)
        for x in (394, 400, 406):
            self.dot(x, 246, 1.35, "#0b1018" if on(4) else "#eff4fb")
        for letter, x, y, k in [
            ("X", 511, 128, 2),
            ("Y", 537, 103, 3),
            ("B", 563, 128, 1),
            ("A", 537, 153, 0),
        ]:
            self.dot(x, y + 1.4, 15, "#0a1019")
            self.dot(
                x,
                y,
                13.4,
                self.theme.pad_right
                if on(k)
                else ramp(x, y - 14, 0, 27, "#485365", "#1d2633", "#15202f"),
                "#667488",
                0.7,
            )
            self.txt(x - 14, y, 28, letter, 13, "#0b1018" if on(k) else "#eff4fb", CENTER, True)
        self.box(251, 94, 24, 68, 5, "#0d141f")
        self.box(229, 116, 68, 24, 5, "#0d141f")
        for i, k in enumerate((13, 11, 10, 12)):
            p.save()
            p.translate(263, 128)
            p.rotate(90 * i)
            self.box(
                -10,
                -32,
                20,
                27,
                3,
                self.theme.pad_left if on(k) else ramp(-10, -32, 0, 25, "#465365", "#1e2835"),
            )
            self.line(-3, -22, 0, -25, "#0b1018" if on(k) else "#7e92a9", 1.4)
            self.line(0, -25, 3, -22, "#0b1018" if on(k) else "#7e92a9", 1.4)
            p.restore()
        self.box(253, 118, 20, 20, 1, "#1e2835")


IDLE = Sample(0, 0, 0, (0,) * 12, 0, (0,) * 6)
MODES = (mark("Sticks"), mark("Triggers"), mark("Trackpad pressure"), mark("Gyro"), mark("Signal strength"), mark("Grip contact"))
GYRO, RADIO, GRIPS = 3, 4, 5


@dataclass(slots=True)
class GripInterval:
    start: float
    end: float
    value: int


@dataclass(slots=True)
class PlotSegment:
    start: float
    end: float
    paths: list
    peak: float = 0


class Trace:
    """Exactly one selected plot. It owns no full controller reports."""

    def __init__(self, mode):
        self.mode = mode
        self.clear()

    def clear(self):
        self.last = None
        self.rows = deque()
        self.events = deque(maxlen=256)
        self.was_docked = None
        self.cache_key = self.cache = None

    def record_dock(self, t, confirmed):
        if self.was_docked is not None and self.was_docked != confirmed:
            self.events.append((t, "Docked" if confirmed else "Undocked"))
        self.was_docked = confirmed

    def signal(self, t, dbm):
        self.rows.append((t, dbm))
        while self.rows[0][0] < t - 60:
            self.rows.popleft()

    def record(self, s, imu_valid):
        t = s.time
        rows = self.rows
        while rows and rows[0].end < t - 8:
            rows.popleft()
        if self.mode == GYRO and not imu_valid:
            return
        gap = self.last is None or t - self.last > 0.05
        self.last = t
        if self.mode == GRIPS:
            left, right = GRIP_BITS
            value = ((s.keys >> left) & 1) | (((s.keys >> right) & 1) << 1)
            if gap or not rows or rows[-1].value != value:
                if rows and not gap:
                    rows[-1].end = t
                rows.append(GripInterval(t, t, value))
            else:
                rows[-1].end = t
            return

        a = s.analog
        if self.mode == 0:
            values = (
                min(100, hypot(a[2], a[3]) * 100 / 32768),
                min(100, hypot(a[4], a[5]) * 100 / 32768),
            )
        elif self.mode == 1:
            values = (max(0, a[0]) * 100 / 32767, max(0, a[1]) * 100 / 32767)
        elif self.mode == 2:
            values = (a[8], a[11])
        else:
            values = tuple(v * 2000 / 32768 for v in s.motion[3:])

        # Build each segment once in data coordinates. Qt scrolls and clips it.
        if not rows or t - rows[-1].start >= 0.25:
            paths = [QPainterPath() for _ in values]
            if rows and not gap:
                for path, old in zip(paths, rows[-1].paths):
                    path.moveTo(old.currentPosition())
            rows.append(PlotSegment(t, t, paths))
        block = rows[-1]
        block.end = t
        if self.mode in (2, 3):
            block.peak = max(block.peak, max(map(abs, values)))
        for path, value in zip(block.paths, values):
            if gap or not path.elementCount():
                path.moveTo(t, value)
            else:
                path.lineTo(t, value)


class HeaderButton(QPushButton):
    """Keep native click, focus and accessibility behavior for the raised controls."""
    signal_dbm = None

    def paintEvent(self, event):
        owner = self.parentWidget()
        theme = owner.theme
        p = QPainter(self)
        try:
            p.scale(owner.scale, owner.scale)
            d = Art(p, theme)
            w, h = self.width()/owner.scale, self.height()/owner.scale
            source = self is owner.source
            r = 11 if source else 9
            if self.isDown():
                d.inset(1, 1, w-2, h-3, r)
            else:
                edge = theme.focus_edge if self.underMouse() or self.hasFocus() else theme.control_edge
                d.box(0, 2, w, h-2, r, theme.well_edge)
                d.box(.5, .5, w-1, h-3, r, ramp(0, 0, 0, h, theme.button_top, theme.button_base), edge)
                d.line(r, 1.5, w-r, 1.5, theme.button_rim)
            y = (h-2)/2
            if self is owner.quit_button:
                d.txt(4, y, w-8, self.text(), 14, theme.control_text, CENTER, True)
                return
            rtl = self.isRightToLeft()
            arrow = 17 if rtl else w-17
            baseline = y-10 if source else y
            d.txt(30 if rtl else 13, baseline, w-43, self.text(), 14,
                  theme.text, END if rtl else START, True)
            d.line(arrow-4.5, baseline-2, arrow, baseline+2.5, theme.soft, 1.7)
            d.line(arrow, baseline+2.5, arrow+4.5, baseline-2, theme.soft, 1.7)
            if source:
                self.draw_signal(d, w, y+10, rtl)
        finally:
            p.end()

    def draw_signal(self, d, width, y, rtl):
        if self.signal_dbm is None:
            wired = self.text() == "USB-C"
            d.txt(13, y, width-26, "USB" if wired else tr("No signal"), 13,
                  d.theme.soft, END if rtl else START)
            return
        # The bars are a visual scale, the number is the Puck's raw reading.
        for i, threshold in enumerate((-90, -75, -60, -45)):
            height = 5 + 4*i
            x = 14 + 5.5*i
            d.box(width-x-3 if rtl else x, y+8-height, 3.2, height, 1.4,
                  d.theme.left if self.signal_dbm >= threshold else d.theme.control_edge)
        dbm = f"{self.signal_dbm} dBm".replace("-", "−")
        d.txt(13 if rtl else 43, y, width-56, dbm, 13, d.theme.left, END if rtl else START, False, True)


class ThemeMenu(QMenu):
    """Native menu navigation with a swatch of the canvas and graph colors."""

    def __init__(self, owner):
        super().__init__(owner)
        self.setObjectName("themes")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        for name in THEMES:
            action = self.addAction(name)
            action.setCheckable(True)
            action.setChecked(name == owner.theme.name)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        try:
            d = Art(p, self.parentWidget().theme)
            for action in self.actions():
                if action.text() not in THEMES:
                    continue
                theme = THEMES[action.text()]
                rect = self.actionGeometry(action)
                x = rect.right() - 79
                y = rect.center().y() + 0.5
                d.box(x, y - 9, 68, 18, 6, theme.panel, theme.control_edge)
                for i, ink in enumerate((theme.left, theme.right, theme.third)):
                    d.dot(x + 16 + i * 18, y, 5, ink)
        finally:
            p.end()


def tray_symbol(ink, paths):
    image = QPixmap(24, 24)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(ink), 2., Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    for path in paths:
        painter.drawPolyline([QPointF(x, y) for x, y in path])
    painter.end()
    return QIcon(image)


def model_asset(filename):
    entry = Path(__file__).resolve()
    folder = entry.parent if entry.name != "triton-monitor" else entry.parent.parent / "share/triton-monitor"
    return folder / "model" / filename


@lru_cache(maxsize=6)
def puck_cable(accent, width):
    """Tint only the yarn pass and downsample the weave before drawing it."""
    cable = QPixmap(str(model_asset("puck-cable.png")))
    if cable.isNull():
        return cable
    yarn = QPixmap(str(model_asset("puck-braid.png")))
    if not yarn.isNull():
        p = QPainter(yarn)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        p.fillRect(yarn.rect(), QColor(accent))
        p.end()
        p = QPainter(cable)
        p.drawPixmap(0, 0, yarn)
        p.end()
    return cable.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation)


class PuckBadge(QWidget):
    """A fixed view of the USB receiver, independent of controller pose and power."""
    # The cable and Puck use the same orthographic projection. The cord exits
    # at the right edge of the panel, with the connector behind the Puck.
    WIDTH, HEIGHT = 134, 94

    def __init__(self, parent, standalone=False):
        super().__init__(parent)
        self.art = QPixmap(str(model_asset("puck.png")))
        self.connected = self.theme = None
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setStyleSheet("background: transparent;")
        if standalone:
            parent.installEventFilter(self)

    def eventFilter(self, parent, event):
        if event.type() == QEvent.Type.Resize:
            w = min(self.WIDTH, max(70, parent.width() // 5))
            self.setGeometry(parent.width() - w, 0, w, round(w * self.HEIGHT / self.WIDTH))
        return False

    def sync(self, connected, theme):
        if self.connected != connected or self.theme is not theme:
            self.connected, self.theme = connected, theme
            self.setAccessibleName("Puck · USB" if connected else tr("Connect a Steam Controller Puck"))
            self.update()

    def paintEvent(self, event):
        if self.theme is None:
            return
        p = QPainter(self)
        p.scale(self.width()/self.WIDTH, self.height()/self.HEIGHT)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        d = Art(p, self.theme)
        if self.connected and not self.art.isNull():
            cable = puck_cable(self.theme.pad_left, round(self.width() * self.devicePixelRatioF()))
            if not cable.isNull():
                p.drawPixmap(QRectF(0, 0, self.WIDTH, self.HEIGHT), cable, QRectF(cable.rect()))
        p.translate(0, 32)
        p.setOpacity(1.0 if self.connected else .55)
        if not self.art.isNull():
            p.drawPixmap(QRectF(0, 0, 96, 62), self.art, QRectF(self.art.rect()))
        else:
            d.box(6, 12, 82, 39, 12, self.theme.control, self.theme.soft, 1.5)
            for x in (37, 47, 57):
                d.dot(x, 28, 2.4, "#efc260")
        p.setOpacity(1)
        if self.connected:
            d.dot(96, 46, 5.5, self.theme.green, self.theme.panel, 2)
        else:
            red = "#b92536" if self.theme.light else "#ff6571"
            d.dot(96, 46, 10, self.theme.panel, red, 2.8)
            d.line(89, 53, 103, 39, red, 2.8)
        p.end()


class Monitor(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Triton  •  Steam Controller")
        self.resize(1200, 800)
        self.setMinimumSize(840, 560)
        self.settings = QSettings("Triton", "Monitor")
        self.theme = THEMES.get(self.settings.value("theme", "Triton"), THEMES["Triton"])
        self.exiting = False
        self.closed_down = False
        self.restore_model = False
        self.rx = Receiver(self)
        self.current = None
        self.pinned = None
        self.cursor_time = None
        self.builds = (None, None)
        self.setMouseTracking(True)
        self.mode = RADIO
        self.trace = None
        self.recording = None
        self.is_docked = False
        self.targets = []
        self.last_draw = self.fast_until = 0
        self.previous = None
        self.grid = self.face_key = self.face = None
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        buttons = ((RADIO, 134), (0, 74), (1, 88), (2, 158), (GRIPS, 120), (3, 64))
        x = 1152 - sum(w for _, w in buttons) - 6 * (len(buttons) - 1)
        for i, w in buttons:
            b = self.button("", x, 615, w)
            self.group.addButton(b, i)
            b.setCheckable(True)
            b.setChecked(i == RADIO)
            x += w + 6
        self.group.idClicked.connect(self.choose)
        self.themes = self.button("", 882, 19, 100, HeaderButton, 42)
        self.themes.clicked.connect(self.theme_menu)
        QShortcut("T", self, activated=self.themes.click)
        self.language_button = self.button("", 992, 19, 114, HeaderButton, 42)
        self.language_button.clicked.connect(self.language_menu)
        QShortcut("L", self, activated=self.language_button.click)
        self.quit_button = self.button("", 1116, 19, 60, HeaderButton, 42)
        self.quit_button.clicked.connect(self.quit_triton)
        self.source = self.button("", 177, 13, 132, HeaderButton, 54)
        self.source.clicked.connect(self.source_menu)
        QShortcut("G", self, activated=lambda: self.group.button(GRIPS).click())
        QShortcut("R", self, activated=lambda: self.group.button(RADIO).click())
        for i in range(len(MODES)):
            QShortcut(str(i + 1), self, activated=lambda n=i: self.group.button(n).click())
        self.about = self.button("", 18, 18, 144, QPushButton, 42)
        self.about.setObjectName("about")
        self.about.clicked.connect(self.show_about)
        QShortcut("F1", self, activated=self.about.click)
        self.model = self.popout = self.motion_channel = None
        self.puck = PuckBadge(self)
        self.popout_puck = None
        QApplication.instance().applicationStateChanged.connect(self.focus_changed)
        self.view3d = self.button("", 228, 538, 102)
        self.view3d.setCheckable(True)
        self.view3d.toggled.connect(self.toggle_model)
        self.center = self.button("", 340, 538, 110)
        self.center.setEnabled(False)
        self.center.clicked.connect(self.recenter)
        self.rules = self.button("", 460, 538, 132)
        QShortcut("V", self, activated=self.view3d.click)
        QShortcut("C", self, activated=self.recenter)
        self.translate_controls()
        self.set_icon()
        self.automations = Automations(self, smoke_test="--smoke-test" in sys.argv)
        QShortcut("A", self, activated=self.automations.open)
        self.rules.clicked.connect(self.automations.open)
        if "--smoke-test" not in sys.argv:
            self.setup_tray()
            self.restore_model = "--3d" in sys.argv or self.settings.value("model", False, type=bool) is True
        self.frame = QTimer(self)
        self.frame.setTimerType(Qt.TimerType.PreciseTimer)
        self.frame.timeout.connect(self.refresh)
        self.frame.start(16)
        self.refresh()

    def translate_controls(self):
        tips = {
            RADIO: tr("Wireless signal received by the puck over the last minute. Closer to 0 dBm is stronger. (R or 5)"),
            GYRO: tr("Request live gyro and accelerometer data while this chart is visible (4)"),
            2: tr("Raw pressure on the left and right trackpads (3)"),
            GRIPS: tr("Grip contact over eight seconds (G or 6)\n0 No contact   1 Left   2 Right   3 Both"),
        }
        for i, key in enumerate(MODES):
            button = self.group.button(i)
            button.setText(tr(key))
            button.setToolTip(tips.get(i, f"{tr(key)} ({i + 1})"))
        self.themes.setText(tr("Themes"))
        self.quit_button.setText(tr("Quit"))
        self.source.setText(tr("Waiting"))
        self.view3d.setText(tr("3D view"))
        self.center.setText(tr("Recenter"))
        self.rules.setText(tr("Automation"))
        self.language_button.setText("Language" if i18n.language() in i18n.STYLES else tr("Language"))
        self.themes.setToolTip(tr("Preview and choose a color theme (T)"))
        self.language_button.setToolTip(f"Language · {i18n.LANGUAGES[i18n.language()]} (L)")
        self.quit_button.setToolTip(tr("Stop monitoring and background automation (Ctrl+Q)"))
        self.source.setToolTip(tr("Choose a controller or open Automation (A)"))
        self.about.setAccessibleName(tr("About Triton"))
        self.about.setToolTip(tr("About Triton (F1)"))
        self.view3d.setToolTip(tr("Toggle 3D view (V)"))
        self.rules.setToolTip(tr("Edit automation rules (A)"))
        if not self.view3d.isEnabled():
            self.view3d.setToolTip(tr("3D unavailable. Check the model folder and OpenGL 3.3 support."))

    def setup_tray(self):
        tray = self.automations.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray_menu = menu = QMenu(self)
        menu.setObjectName("tray")
        self.tray_status = menu.addAction(tr("Waiting for controller"))
        self.tray_status.setEnabled(False)
        menu.addSeparator()
        self.tray_open = menu.addAction(tr("Open Triton"), self.automations.show_window)
        self.tray_visibility = menu.addAction(tr("Hide Triton"), self.hide)
        self.tray_model = menu.addAction(tr("Pop out 3D controller"), self.open_popout)
        menu.addSeparator()
        self.tray_rules = menu.addAction(tr("Automation…"), self.automations.open)
        if WINDOWS:
            self.tray_permissions = menu.addAction(tr("Automation permissions…"), self.automations.permissions)
        self.login_action = menu.addAction(tr("Start at sign-in"), self.change_login)
        menu.addSeparator()
        self.quit_action = menu.addAction(tr("Quit Triton"), self.quit_triton)
        self.tray_icons()
        self.update_tray_menu()
        menu.aboutToShow.connect(self.update_tray_menu)
        QShortcut("Ctrl+Q", self, activated=self.quit_triton)
        tray.setContextMenu(menu)
        tray.activated.connect(self.tray_click)
        if QApplication.platformName() not in ("minimal", "offscreen"):
            tray.show()
        QShortcut("Ctrl+M", self, activated=self.toggle_window)

    def tray_icons(self):
        # Status notifier hosts paint their own menus. Export the artwork
        # with each action so it also reaches the native desktop menu.
        t = self.theme
        self.tray_status.setIcon(self.windowIcon())
        for action, ink, paths in (
            (self.tray_open, t.left, [[(3,4),(21,4),(21,16),(3,16),(3,4)],[(12,16),(12,20)],[(7,20),(17,20)]]),
            (self.tray_visibility, t.left, [[(5,6),(12,13),(19,6)],[(4,19),(20,19)]]),
            (self.tray_model, t.right, [[(12,2),(21,7),(21,17),(12,22),(3,17),(3,7),(12,2)],
                                        [(3,7),(12,12),(21,7)],[(12,12),(12,22)]]),
            (self.tray_rules, t.third, [[(14,2),(4,14),(11,14),(10,22),(20,10),(13,10),(14,2)]]),
            (self.quit_action, "#e87979", [[(10,4),(4,4),(4,20),(10,20)],[(9,12),(21,12)],[(16,7),(21,12),(16,17)]]),
        ):
            action.setIcon(tray_symbol(ink, paths))
            action.setIconVisibleInMenu(True)
        if WINDOWS:
            self.tray_permissions.setIcon(tray_symbol(t.green, [
                [(12,2),(20,5),(20,12),(18,17),(12,22),(6,17),(4,12),(4,5),(12,2)],
                [(8,11),(11,14),(16,9)]]))
            self.tray_permissions.setIconVisibleInMenu(True)
        self.login_action.setIconVisibleInMenu(True)

    def sync_login(self):
        try:
            enabled = login()
        except (OSError, subprocess.SubprocessError, ValueError):
            enabled = None
        state = {True: tr("On"), False: tr("Off"), None: tr("Unavailable")}[enabled]
        self.login_action.setText(tr("Start at sign-in") + "    ·    " + state)
        self.login_action.setEnabled(enabled is not None)
        if getattr(self, "_login_icon", None) == (enabled, self.theme):
            return
        self._login_icon = (enabled, self.theme)
        symbol = [[(4,12),(10,18),(20,6)]] if enabled else [[(5,12),(19,12)]]
        self.login_action.setIcon(tray_symbol(self.theme.green if enabled else self.theme.dim, symbol))

    def change_login(self):
        try:
            enabled = login(not login())
            message = (tr("Triton will open next time you sign in.") if enabled else
                       tr("Triton will stay closed at next sign-in. This session keeps running."))
            self.automations.tray.showMessage(tr("Triton startup"), message, QSystemTrayIcon.MessageIcon.Information, 3000)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            QMessageBox.warning(self, tr("Triton startup"), str(exc))
        self.sync_login()

    def has_tray(self):
        tray = self.automations.tray
        return bool(tray and tray.isVisible() and QSystemTrayIcon.isSystemTrayAvailable())

    def launch(self, request):
        if self.exiting:
            return
        self.automations.show_window()
        if request == "automations":
            self.automations.open()
        elif request == "model":
            self.open_model()

    def update_tray_menu(self):
        self.sync_login()
        self.tray_visibility.setVisible(self.isVisible() and not self.isMinimized())
        self.tray_model.setText(tr("Close 3D controller") if self.popout_active() else tr("Pop out 3D controller"))
        self.tray_model.setEnabled(self.view3d.isEnabled())

    def tray_click(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_window()

    def toggle_window(self):
        if self.isVisible() and not self.isMinimized() and QSystemTrayIcon.isSystemTrayAvailable():
            self.hide()
        else:
            self.automations.show_window()

    def open_model(self):
        self.automations.show_window()
        self.view3d.setChecked(True)

    def popout_active(self):
        return bool(self.popout and self.popout.isVisible() and not self.popout.isMinimized())

    def open_popout(self):
        if self.popout_active():
            self.popout.close()
            return
        if self.popout is None:
            self.popout = self.new_model(None)
            if self.popout is None:
                return
            self.popout.setWindowTitle(tr("Triton  •  3D controller"))
            self.popout.setWindowIcon(self.windowIcon())
            self.popout_puck = PuckBadge(self.popout, standalone=True)
            self.popout.resize(680, 400)
            self.popout.setMinimumSize(290, 190)
            self.popout.visibility_changed.connect(self.popout_changed)
            QShortcut("C", self.popout, activated=self.popout.reset)
            QShortcut("Esc", self.popout, activated=self.popout.close)
            QShortcut("Ctrl+Q", self.popout, activated=self.quit_triton)
        self.popout.showNormal()
        self.popout.raise_()
        self.popout.activateWindow()
        QTimer.singleShot(500, self.check_model)

    def popout_changed(self):
        if not self.exiting:
            self.update_tray_menu()
            self.refresh()

    def focus_changed(self, state):
        # Keep tracking on a second display. Only rebase on return from
        # another application, not when moving between Triton controls.
        if state != Qt.ApplicationState.ApplicationActive:
            return
        if self.model and self.view3d.isChecked() and self.isVisible():
            self.model.reset(keep_zoom=True)
        if self.popout_active():
            self.popout.reset(keep_zoom=True)
        if self.motion_channel:
            self.motion_channel.motion_after = monotonic() + .25

    def recenter(self):
        if self.model:
            self.model.reset()
            self.refresh()

    def model_failed(self, error):
        self.view3d.setChecked(False)
        self.view3d.setEnabled(False)
        self.view3d.setToolTip(tr("3D unavailable. Check the model folder and OpenGL 3.3 support."))
        if self.popout:
            self.popout.close()
        if self.automations.tray:
            self.update_tray_menu()
            self.automations.tray.showMessage(tr("3D unavailable"), self.view3d.toolTip())
        print("3D view unavailable:", error, file=sys.stderr)

    def new_model(self, parent):
        asset = model_asset("controller.glb")
        if not asset.is_file() or QApplication.platformName() in ("offscreen", "minimal"):
            self.model_failed(tr("Missing artwork or graphics context"))
            return None
        try:
            from controller_view import ControllerView
            model = ControllerView(parent, asset)
            model.failed.connect(self.model_failed, Qt.ConnectionType.QueuedConnection)
            other = self.popout or self.model
            if other:
                model.orient = other.orient
            # Showing a QOpenGLWidget can immediately paint, before the next refresh.
            model.sync(self.view[1], self.view[2], self.theme)
            model.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
            model.recenter_action = model.addAction(tr("Recenter"), model.reset)
            return model
        except (ImportError, RuntimeError, OSError) as error:
            self.model_failed(str(error))
            return None

    def toggle_model(self, enabled):
        if enabled and self.model is None:
            self.model = self.new_model(self)
            if self.model is None:
                return
            self.place_model()
            self.puck.raise_()
        self.settings.setValue("model", enabled)
        self.center.setEnabled(enabled)
        if self.model:
            self.model.setVisible(enabled)
            if enabled:
                self.model.reset(keep_zoom=True)
                QTimer.singleShot(500, self.check_model)
        self.face_key = None
        self.refresh()
        self.update()

    def check_model(self):
        if any(view and view.isVisible() and not view.isValid() for view in (self.model, self.popout)):
            self.model_failed(tr("OpenGL initialization failed"))

    def place_model(self):
        self.puck.setGeometry(round(self.ox + (794 - self.puck.WIDTH)*self.scale),
                              round(self.oy + 108*self.scale),
                              round(self.puck.WIDTH*self.scale), round(self.puck.HEIGHT*self.scale))
        if self.model:
            self.model.setGeometry(round(self.ox + 32*self.scale), round(self.oy + 121*self.scale),
                                   round(754*self.scale), round(404*self.scale))

    def show_about(self):
        dialog = QDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setWindowTitle(tr("About Triton"))
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(10)
        theme = self.theme

        def label(text, size, ink, bold=False):
            widget = QLabel(text)
            widget.setStyleSheet(f"color:{ink};")
            widget.setFont(text_font(size, bold, False))
            widget.setFixedWidth(min(440, self.screen().availableGeometry().width() - 96))
            widget.setWordWrap(True)
            widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(widget)

        label(f"Triton  {VERSION}", 23, theme.text, True)
        label(tr("Steam Controller monitor  •  GPL-3.0-only"), 14, theme.left, True)
        layout.addSpacing(4)
        label(tr("3D artwork"), 15, theme.text, True)
        label(tr("Adapted from Valve Corporation’s 2026 controller CAD. CC BY-NC-SA 4.0. "
              "Noncommercial use only. See model/README.md for credits and changes."), 14, theme.soft)
        label(tr("Trademarks and affiliation"), 15, theme.text, True)
        label(tr(AFFILIATION), 14, theme.soft)
        label(tr(TRADEMARKS), 14, theme.soft)
        layout.addSpacing(4)
        label(tr("Hardware disclaimer"), 15, theme.text, True)
        label(tr(HARDWARE_NOTICE), 14, theme.soft)
        close = QPushButton(tr("Close"))
        close.setFixedSize(94, 34)
        close.setDefault(True)
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)
        dialog.open()

    def set_icon(self):
        icon = QIcon()
        for size in (24, 48, 96, 256):
            icon.addPixmap(theme_icon(self.theme.name, size))
        self.setWindowIcon(icon)
        if hasattr(self, "automations") and self.automations.tray:
            self.automations.tray.setIcon(icon)
            self.tray_icons()
            self.sync_login()
        if self.popout:
            self.popout.setWindowIcon(icon)

    def button(self, name, x, y, w, widget=QPushButton, h=34):
        b = widget(name, self)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.targets.append((b, x, y, w, h))
        return b

    def resizeEvent(self, event):
        self.grid = None
        self.scale = min(self.width() / 1200, self.height() / 800)
        self.ox = (self.width() - 1200 * self.scale) / 2
        self.oy = (self.height() - 800 * self.scale) / 2
        for b, x, y, w, h in self.targets:
            b.setGeometry(
                round(self.ox + x * self.scale),
                round(self.oy + y * self.scale),
                round(w * self.scale),
                round(h * self.scale),
            )
        self.place_model()
        self.style_controls()

    def style_controls(self):
        self.setStyleSheet(f"""
            QWidget {{background:{self.theme.bg};}}
            QToolTip {{color:{self.theme.text}; background:{self.theme.panel}; border:1px solid {self.theme.control_edge}; padding:4px;}}
            QMenu {{color:{self.theme.control_text}; background:{self.theme.panel}; border:1px solid {self.theme.control_edge};
                padding:5px; font:500 {max(10, round(14 * self.scale))}px '{SANS}';}}
            QMenu::item {{padding:7px 18px 7px 28px; border-radius:5px;}}
            QMenu#tray {{padding:9px; border-radius:9px;}}
            QMenu#tray::icon {{padding-left:8px;}}
            QMenu#tray::item {{padding:9px 22px 9px 20px;}}
            QMenu#tray::item:disabled {{color:{self.theme.left}; background:{self.theme.control};}}
            QMenu#tray::separator {{height:1px; background:{self.theme.control_edge}; margin:5px 8px;}}
            QMenu#themes::item {{padding:8px 104px 8px 30px;}}
            QMenu::item:selected {{background:{self.theme.selected}; color:{self.theme.selected_text};}}
            QPushButton {{background:{self.theme.control}; border:1px solid {self.theme.control_edge}; color:{self.theme.control_text};
                font:600 {max(10, round(14 * self.scale))}px '{SANS}'; border-radius:{round(8 * self.scale)}px;}}
            QPushButton#about {{background:transparent; border:1px solid transparent;}}
            QPushButton#about:hover, QPushButton#about:focus {{border-color:{self.theme.focus_edge};}}
            QPushButton:hover, QPushButton:focus {{border-color:{self.theme.focus_edge}; color:{self.theme.text};}}
            QPushButton:checked {{background:{self.theme.selected}; color:{self.theme.selected_text}; border-color:{self.theme.selected_edge};}}
            QPushButton:disabled {{background:{self.theme.panel}; color:{self.theme.soft}; border-color:{self.theme.edge};}}
        """)

        for button, *_ in self.targets:
            if not isinstance(button, HeaderButton):
                self.fit_button(button)

    def fit_button(self, button):
        size = max(10, round(14 * self.scale))
        available = button.width() - 4
        face = QFont(button.font())
        face.setPixelSize(size)
        while size > 9 and QFontMetrics(face).horizontalAdvance(button.text()) > available:
            size -= 1
            face.setPixelSize(size)
        button.setStyleSheet(f"font-size: {size}px;")

    def apply_theme(self, theme):
        if self.theme is theme:
            return
        self.theme = theme
        self.sync_pucks()
        self.grid = self.face_key = self.face = None
        self.style_controls()
        self.set_icon()
        self.update()

    def language_menu(self):
        menu = QMenu(self)
        menu.setObjectName("languages")
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        selected = i18n.language()
        for code, name in i18n.LANGUAGES.items():
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(code == selected)
            action.triggered.connect(lambda checked, locale=code: self.change_language(locale))
        button = self.language_button
        menu.popup(button.mapToGlobal(QPoint(button.width() - menu.sizeHint().width(), button.height() + 5)))

    def change_language(self, locale):
        if locale not in i18n.LANGUAGES:
            return
        self.settings.setValue("language", locale)
        self.settings.sync()
        if locale == i18n.language():
            return
        i18n.set_language(locale)
        QApplication.setLayoutDirection(Qt.LayoutDirection.RightToLeft if locale == "fa"
                                        else Qt.LayoutDirection.LeftToRight)
        self.translate_controls()
        for badge in (self.puck, self.popout_puck):
            if badge:
                badge.connected = None
        if self.automations.tray:
            self.tray_open.setText(tr("Open Triton"))
            self.tray_visibility.setText(tr("Hide Triton"))
            self.tray_rules.setText(tr("Automation…"))
            self.quit_action.setText(tr("Quit Triton"))
            if WINDOWS:
                self.tray_permissions.setText(tr("Automation permissions…"))
            self.update_tray_menu()
        if self.popout:
            self.popout.setWindowTitle(tr("Triton  •  3D controller"))
        for view in (self.model, self.popout):
            if view:
                view.retranslate()
                view.recenter_action.setText(tr("Recenter"))
        if self.automations.editor:
            self.automations.editor.retranslate()
        if hasattr(self, "scale"):
            self.style_controls()
        self.face_key = None
        self.refresh()
        self.update()

    def theme_menu(self):
        menu = ThemeMenu(self)
        original = self.theme
        selected = False

        def choose(action):
            nonlocal selected
            if action.text() not in THEMES:
                return
            selected = True
            self.apply_theme(THEMES[action.text()])
            self.settings.setValue("theme", self.theme.name)
            self.settings.sync()

        def cancel_preview():
            if not selected:
                self.apply_theme(original)

        # Qt hides a popup just before emitting triggered.
        menu.hovered.connect(lambda action: self.apply_theme(THEMES.get(action.text(), original)))
        menu.triggered.connect(choose)
        menu.aboutToHide.connect(lambda: QTimer.singleShot(0, cancel_preview))
        pos = QPoint(self.themes.width() - menu.sizeHint().width(), self.themes.height() + 5)
        menu.popup(self.themes.mapToGlobal(pos))

    def choose(self, i):
        self.mode = i
        self.cursor_time = None
        self.refresh()
        self.update()

    def track_motion(self, ch):
        # One sensor stream for both views. The standalone window never
        # starts the dashboard's history, traces or touch trails.
        dashboard = self.isVisible() and not self.isMinimized()
        model = self.popout if self.popout_active() else (
            self.model if dashboard and self.view3d.isChecked() else None)
        if not (model or (dashboard and self.mode == GYRO)):
            ch = None
        if self.motion_channel is not ch:
            if self.motion_channel:
                self.motion_channel.orientation = None
                self.motion_channel.release_motion()
            self.motion_channel = ch
            if ch:
                ch.motion_after = monotonic() + .25
        if ch:
            target = model.orient if model else None
            if ch.orientation is not target:
                ch.orientation = target
                if target:
                    target.reset()

    def capture(self, ch):
        if not self.isVisible() or self.isMinimized():
            ch = None
        if ch is self.recording and (ch is None or self.trace.mode == self.mode):
            return
        if self.recording:
            self.recording.trace = None
            self.recording.trail.clear()
        self.recording = ch
        if ch:
            self.trace = ch.trace = Trace(self.mode)
        else:
            self.trace = None

    def hideEvent(self, event):
        self.capture(None)
        if not self.popout_active():
            self.track_motion(None)
        if self.automations.tray:
            self.tray_visibility.setVisible(False)
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self.automations.tray:
            self.tray_visibility.setVisible(True)
        if self.restore_model:
            self.restore_model = False
            QTimer.singleShot(0, lambda: self.view3d.setChecked(True) if not self.exiting else None)
        self.refresh()

    def source_menu(self):
        menu = QMenu(self)
        choices = [(tr("Auto select"), None)]
        now = monotonic()
        for ch in self.rx.inputs():
            state = tr("active") if ch.sample and now - ch.sample.time < 0.85 else tr("idle")
            choices.append((f"{ch.label}     USB {ch.port}     {state}", ch))
        for title, ch in choices:
            action = menu.addAction(title)
            action.setCheckable(True)
            action.setChecked(self.pinned is ch)
            action.triggered.connect(lambda _, channel=ch: self.select_input(channel))
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addSeparator()
        menu.addAction(tr("Automation…") + "    A", self.automations.open)
        if WINDOWS:
            menu.addAction(tr("Automation permissions…"), self.automations.permissions)
        menu.popup(self.source.mapToGlobal(self.source.rect().bottomLeft()))

    def select_input(self, ch):
        self.pinned = ch
        self.current = ch
        self.refresh()
        self.update()

    def snapshot(self):
        now = monotonic()
        inputs = self.rx.inputs()
        if self.pinned not in inputs:
            self.pinned = None
        choices = [ch for ch in inputs if ch.sample and now - ch.sample.time < 0.85]
        if self.pinned:
            self.current = self.pinned
        elif self.current not in choices:
            self.current = choices[0] if choices else None
        ch = self.current
        self.capture(ch if ch in choices else None)
        self.track_motion(ch if ch in choices else None)
        if ch not in choices:
            self.is_docked = False
            return (now, IDLE, 0, None, [], None, 0, False, ch.label if ch else "", 0)
        if self.recording is ch:
            ch.info.poll(ch.fd, self.rx.pool, now)
        if self.motion_channel is ch:
            ch.request_motion(now)
        bits = ch.sample.keys
        for i, until in enumerate(ch.lit):
            if until > now:
                bits |= 1 << i
        dock = self.rx.dock_for(ch)
        power = ch.battery if now - ch.power_time < POWER_MAX_AGE else None
        self.is_docked = docked(ch, dock, now)
        if self.recording is ch and self.mode == RADIO:
            # Avoid inventing an edge on startup while waiting for the first
            # matching pair of readings. Later losses of voltage count immediately.
            if self.trace.was_docked is not None or (
                dock and (dock.last or dock.info.dock) and power and ch.power_time >= dock.since
            ):
                self.trace.record_dock(now, self.is_docked)
        return (
            now,
            ch.sample,
            bits,
            power,
            ch.trail,
            ch.rate,
            ch.gaps,
            now - ch.imu_time < 0.25,
            ch.label,
            len(choices),
        )

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip and hasattr(self, "scale"):
            x = (event.pos().x() - self.ox) / self.scale
            y = (event.pos().y() - self.oy) / self.scale
            if 86 <= y <= 112 and (236 <= x <= 472 or 540 <= x <= 768):
                build = self.builds[0 if x <= 472 else 1]
                text = (
                    tr("Firmware built {date} at {time} UTC", date=strftime("%Y-%m-%d", gmtime(build)),
                       time=strftime("%H:%M:%S", gmtime(build)))
                    if build
                    else tr("Firmware build unavailable")
                )
                QToolTip.showText(event.globalPos(), text, self)
                return True
        return super().event(event)

    def mouseMoveEvent(self, event):
        if self.mode != RADIO:
            return
        x = (event.position().x() - self.ox) / self.scale
        y = (event.position().y() - self.oy) / self.scale
        pos = (x - 120) / 17.2 if 120 <= x <= 1152 and 660 <= y <= 748 else None
        if self.cursor_time != pos:
            self.cursor_time = pos
            self.update()

    def leaveEvent(self, event):
        if self.cursor_time is not None:
            self.cursor_time = None
            self.update()

    def run_automations(self, now):
        readings = {}
        for ch in self.rx.active(now):
            dock = self.rx.dock_for(ch) if ch.slot else None
            if dock:
                dock.info.poll(dock.fd, self.rx.pool, now)
            fresh = ch.battery and 0 <= now - ch.power_time < POWER_MAX_AGE
            readings[ch] = Reading(
                ch.sample.keys,
                ch.sample.time,
                ch.battery[1] if fresh else None,
                (dock.last or dock.info.dock) if dock else "",
                dock.since if dock else 0,
                docked(ch, dock, now),
                str(ch.slot) if ch.slot else "usb",
            )
        self.automations.step(now, readings, puck_present=self.rx.puck_present)

    def sync_pucks(self):
        self.puck.sync(self.rx.puck_present, self.theme)
        if self.popout_puck:
            self.popout_puck.sync(self.rx.puck_present, self.theme)

    def refresh(self):
        self.view = self.snapshot()
        self.sync_pucks()
        n = self.view[-1]
        if self.automations.engine:
            self.run_automations(self.view[0])
        title = self.view[-2] or tr("Auto select")
        if self.source.text() != title:
            self.source.setText(title)

        # Check at 60 Hz but avoid repainting a stationary device at that rate.
        now, s, keys, _, _, _, _, motion, *_ = self.view
        signal = self.current.signal if n and self.current else None
        dbm = signal[1] if signal and now - signal[0] < 3 else None
        if self.source.signal_dbm != dbm:
            self.source.signal_dbm = dbm
            self.source.update()
        if self.automations.tray:
            power = self.view[3]
            status = tr("Docked") if self.is_docked else tr("Undocked")
            if not n:
                status = tr("Waiting for controller")
            elif power:
                status += f"   ·   {power[1]}%"
            if dbm is not None:
                status += f"   ·   {dbm} dBm"
            status += "   ·   " + tr("Rules {mode}", mode=tr(self.automations.mode))
            if self.tray_status.text() != status or not self.automations.tray.toolTip():
                self.tray_status.setText(status)
                self.automations.tray.setToolTip("Triton   ·   " + status)
        if self.model and self.view3d.isChecked() and self.isVisible() and not self.isMinimized():
            self.model.sync(s, keys, self.theme)
        if self.popout_active():
            self.popout.sync(s, keys, self.theme)
        state = (self.current, keys, motion, self.is_docked)
        a = s.analog
        if (
            state != self.previous
            or motion
            or keys & 0x02200000
            or max(map(abs, a[2:6])) > 2400
            or max(a[:2]) > 300
        ):
            self.fast_until = now + 0.30
        changed = state != self.previous
        self.previous = state
        if (
            self.isVisible()
            and not self.isMinimized()
            and (changed or now - self.last_draw >= (0.021 if now < self.fast_until else 0.2))
        ):
            self.update()
            self.last_draw = now
        visible = (self.isVisible() and not self.isMinimized()) or self.popout_active()
        target = 160 if not n or not visible else 16 if now < self.fast_until else 40
        if self.frame.interval() != target:
            self.frame.setInterval(target)

    def quit_triton(self):
        self.shutdown()
        QApplication.quit()

    def closeEvent(self, event):
        if not self.exiting and self.has_tray():
            self.hide()
            event.ignore()
            return
        self.shutdown()
        event.accept()
        if getattr(self, "standalone", False):
            QApplication.quit()

    def shutdown(self):
        if self.closed_down:
            return
        self.exiting = self.closed_down = True
        self.automations.apply("Off", [])
        self.capture(None)
        self.track_motion(None)
        self.frame.stop()
        if self.popout:
            self.popout.cleanup()
            self.popout.close()
        if self.model:
            self.model.cleanup()
        if self.automations.editor:
            self.automations.editor.close()
        if self.automations.tray:
            self.automations.tray.hide()
        self.rx.stop()
        self.settings.sync()

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.translate(self.ox, self.oy)
            p.scale(self.scale, self.scale)
            d = Art(p, self.theme)
            self.render_view(d)
        finally:
            p.end()

    def header(self, d, power, rate, gaps, online, wired):
        t = self.theme
        d.icon(38, 39)
        d.txt(71, 39, 70, "Triton", 23, t.text, START, True)
        d.dot(150, 39, 7, None, t.soft, 1.2)
        d.txt(143, 39, 14, "i", 11, t.soft, CENTER, True)
        if online:
            speed = tr("{rate} input reports/s", rate=f"{rate:.0f}" if rate else "—")
            breaks = tr("1 gap in reports") if gaps == 1 else tr("{count} gaps in reports", count=f"{gaps:,}")
            d.txt(314, 29, 158, speed, 14, t.text, CENTER, True)
            d.txt(314, 49, 158, breaks, 13, t.right if gaps else t.soft, CENTER)
        else:
            d.txt(314, 39, 158, tr("Waiting for input"), 14, t.soft, CENTER)

        d.inset(477, 12, 393, 54, 12)
        pct = power[1] if power else None
        battery = (t.green if pct > 15 else t.right) if power else t.dim
        d.box(495, 32, 25, 14, 3, None, battery, 1.55)
        d.line(523, 37, 523, 41, battery, 1.9)
        if power:
            d.box(497.6, 34.6, 19.8 * pct/100, 8.8, 1.3, battery)
        d.txt(534, 29, 66, f"{pct}%" if power else "—", 15, t.text, START, True, True)
        state = tr("Battery")
        if power:
            state = (tr("Charging") if power[0] == 2 else tr("Full") if power[0] == 4
                     else f"{power[2] / 1000:.2f} V")
        d.txt(534, 49, 66, state, 13, t.soft)
        d.txt(606, 29, 132, tr("USB input") if wired else tr("Dock input"), 13, t.soft)
        supply = f"{power[3]/1000:.2f} V  ≈{power[4]} mA" if power else "—"
        d.txt(606, 49, 132, supply, 13, t.text, START, False, True)
        if not online:
            d.txt(747, 39, 107, tr("Dock unknown"), 13, t.dim, CENTER)
        elif self.is_docked:
            fill, ink = t.docked_fill, t.docked_ink
            d.box(747.5, 23.5, 106, 31, 8, fill, t.docked_edge)
            d.dot(768, 39, 7.25, ink)
            d.line(765, 39, 767, 41, fill, 2)
            d.line(767, 41, 772, 36, fill, 2)
            d.txt(779, 39, 69, tr("Docked"), 14, ink, CENTER, True)
        else:
            d.box(747.5, 23.5, 106, 31, 8, t.undocked_fill, t.green)
            d.txt(747, 39, 107, tr("Undocked"), 14, "#101d19", CENTER, True)

    def render_view(self, d):
        p = d.p
        now, s, bits, power, trail, rate, gaps, moving, label, n = self.view
        radio = self.rx.radio(self.current, now)
        self.header(d, power, rate, gaps, n, radio.wired)
        ratio = self.scale * self.devicePixelRatioF()
        if self.grid is None or self.grid.devicePixelRatioF() != ratio:
            self.grid = QPixmap(round(774 * ratio), round(508 * ratio))
            self.grid.setDevicePixelRatio(ratio)
            self.grid.fill(QColor(self.theme.bg))
            brush = QPainter(self.grid)
            layer = Art(brush, self.theme)
            brush.translate(-22, -78)
            layer.box(24, 80, 770, 504, 17, radial(409, 290, 450, *self.theme.stage), self.theme.edge)
            for x in range(46, 783, 22):
                for y in range(100, 570, 22):
                    layer.dot(x, y, 0.78, self.theme.dot)
            brush.end()
        # Rebuild the shell only when buttons, contact or display scale change.
        key = (bits, bool(n), self.grid.cacheKey())
        if self.view3d.isChecked():
            p.drawPixmap(QPointF(22, 78), self.grid)
        elif self.face_key != key:
            self.face = self.grid.copy()
            brush = QPainter(self.face)
            brush.translate(409 - 22, 327 - 78)
            brush.scale(1.29, 1.29)
            brush.translate(-400, -219)
            Art(brush, self.theme).controls(bits, bool(n))
            brush.end()
            self.face_key = key
        if not self.view3d.isChecked():
            p.drawPixmap(QPointF(22, 78), self.face)
        d.txt(47, 100, 150, tr("3D view") if self.view3d.isChecked() else tr("INPUT MAP"),
              12, self.theme.soft, START, True, True)
        self.builds = radio.controller_fw, radio.puck_fw
        d.txt(239, 100, 114, tr("Controller FW"), 13, self.theme.soft, END, True)
        d.txt(364, 100, 110, str(radio.controller_fw or "—"), 13, self.theme.text, START, False, True)
        d.txt(542, 100, 110, tr("Puck FW"), 13, self.theme.soft, END, True)
        d.txt(663, 100, 105, str(radio.puck_fw or "—"), 13, self.theme.text, START, False, True)
        if not self.view3d.isChecked():
            p.save()
            p.translate(409, 327)
            p.scale(1.29, 1.29)
            p.translate(-400, -219)
            d.moving_controls(s, bits, trail)
            p.restore()
        if n:
            for i, c in enumerate((self.theme.left, self.theme.right)):
                x = (47, 647)[i]
                on = bits & (1 << GRIP_BITS[i])
                d.dot(x + 6, 555, 4, c if on else None, c, 1.5)
                d.txt(
                    x + 19,
                    555,
                    110,
                    (tr("Left grip"), tr("Right grip"))[i],
                    14,
                    c if on else self.theme.soft,
                    START,
                    True,
                )
        else:
            msg = tr("Access denied") if self.rx.denied else tr("Wake controller") if self.rx.channels else tr("Connect controller")
            d.txt(41, 555, 182, msg, 13, self.theme.soft, START, True)
        self.details(d, s, bits, moving, n)
        self.scope(d, now, radio, moving, n)

    def details(self, d, s, bits, moving, n):
        d.box(810, 80, 366, 504, 17, self.theme.panel, self.theme.edge)
        for y, height in ((128, 90), (227, 90), (326, 86), (467, 104)):
            d.inset(822, y, 342, height)
        d.txt(834, 104, 150, tr("Sensors"), 18, self.theme.text, START, True)
        a = s.analog
        for i, c in enumerate((self.theme.left, self.theme.right)):
            x = 981 + 90*i
            d.txt(x, 104, 82, (tr("Left"), tr("Right"))[i], 14, c, CENTER, True)

            def number(y, value, lit=True):
                d.txt(
                    x,
                    y,
                    82,
                    value if n else "—",
                    14,
                    c if lit and n else self.theme.soft,
                    CENTER,
                    False,
                    True,
                )

            for j in (0, 1):
                number(147 + 26 * j, f"{a[2 + 2 * i + j] / 32768:+.3f}")
            stick_contact = bits & (1 << (24, 20)[i])
            number(199, tr("Yes") if stick_contact else tr("No"), stick_contact)
            touched = bits & (1 << (25, 21)[i])
            for j in (0, 1):
                number(246 + 26 * j, f"{a[6 + 3 * i + j] / 32768:+.3f}" if touched else "—", touched)
            number(298, f"{a[8 + 3 * i]:,}", touched)
            value = max(0, min(1, a[i] / 32767))
            number(346, f"{value * 100:.1f}%")
            d.box(x + 9, 364, 64, 6, 3, self.theme.edge)
            if value:
                d.box(x + 9, 364, 64 * value, 6, 3, c)
            down = bits & (1 << (27, 23)[i])
            number(390, tr("On") if down else tr("Off"), down)
        for y, txt in (
            (147, tr("Stick X")),
            (173, tr("Stick Y")),
            (199, tr("Stick contact")),
            (246, tr("Pad X")),
            (272, tr("Pad Y")),
            (298, tr("Pad pressure · raw")),
            (346, tr("Trigger · LT / RT")),
            (390, tr("Full pull")),
        ):
            d.txt(834, y, 135, txt, 14, self.theme.soft)
        d.txt(834, 440, 120, tr("Motion"), 18, self.theme.text, START, True)
        d.txt(
            967,
            440,
            185,
            tr("Streaming") if moving else tr("Idle") if n else tr("Offline"),
            13,
            self.theme.green if moving else self.theme.dim,
            END,
            True,
        )
        if moving:
            for j, name in enumerate((tr("Accel · g"), tr("Gyro · °/s"))):
                d.txt(834, 519 + 30 * j, 95, name, 14, self.theme.soft)
                for k in range(3):
                    v = s.motion[j * 3 + k] * (2000 if j else 2) / 32768
                    d.txt(
                        933 + 75 * k,
                        519 + 30 * j,
                        69,
                        f"{v:+.1f}" if j else f"{v:+.2f}",
                        14,
                        self.theme.text,
                        CENTER,
                        False,
                        True,
                    )
            for k, axis in enumerate("XYZ"):
                d.txt(933 + 75 * k, 487, 69, axis, 13, self.theme.soft, CENTER, False, True)
        else:
            if not n:
                message = (tr("Wake the controller to view motion."),)
            elif self.mode != GYRO and not self.view3d.isChecked():
                message = (tr("Open 3D view or select Gyro to start the gyroscope and accelerometer."),)
            elif self.current and self.current.motion_tries >= 3:
                message = (
                    tr("Motion stream stalled."),
                    tr("Triton will retry automatically."),
                )
            else:
                message = (tr("Requesting motion data…"),)
            d.p.setFont(text_font(14, False, False))
            d.p.setPen(QColor(self.theme.soft))
            d.p.drawText(QRectF(834, 477, 318, 84),
                         A.AlignLeft | A.AlignVCenter | A.AlignAbsolute | Qt.TextFlag.TextWordWrap,
                         "\n".join(message))

    def radio_history(self, d, radio, online):
        points = radio.points
        edges = radio.edges
        series = [v for x, v in points]
        focus = None
        if self.cursor_time is not None and points:
            nearest = min(points, key=lambda pt: abs(pt[0] - self.cursor_time))
            if abs(nearest[0] - self.cursor_time) < 1:
                focus = nearest
        if focus:
            info = tr("{signal} dBm   ·   {seconds} s ago", signal=focus[1], seconds=f"{60 - focus[0]:.2f}")
        elif series:
            info = tr("Low {low}  Median {median}  High {high} dBm", low=min(series),
                      median=f"{median(series):g}", high=max(series))
        else:
            info = tr("Received signal  ·  dBm")
        d.txt(205, 632, 268, info.replace("-", "−"), 12, self.theme.left, START, False, True)
        floor = min(-90, 30 * (min(series) // 30)) if series else -90

        def px(x):
            return 120 + x * 17.2

        def py(y):
            return 664 + 78 * y / floor

        for v in range(0, floor - 1, -30):
            y = py(v)
            d.line(120, y, 1152, y, self.theme.grid)
            d.txt(29, y, 78, f"{v} dBm".replace("-", "−"), 11, self.theme.soft, END, False, True)
        for i in range(0, 61, 10):
            x = px(i)
            d.line(x, 664, x, 742, self.theme.subgrid)
            tag = f"−{60 - i}s" if i < 60 else tr("Now")
            d.txt(
                x - 32 if i < 60 else x - 64,
                758,
                64,
                tag,
                11,
                self.theme.soft,
                CENTER if i < 60 else END,
                False,
                True,
            )
        path = QPainterPath()
        last = -99
        for x, y in points:
            (path.moveTo if x - last > 2.8 else path.lineTo)(px(x), py(y))
            last = x
        d.style(None, self.theme.left, 2)
        d.p.drawPath(path)
        if points:
            d.style(None, self.theme.left, 2.9)
            d.p.drawPoints([QPointF(px(x), py(y)) for x, y in points])
        if points and online and points[-1][0] > 57:
            u, v = px(points[-1][0]), py(points[-1][1])
            d.dot(u, v, 7, color(self.theme.left, 0.18))
            d.dot(u, v, 3.6, self.theme.left)
        end_label = 0
        for x, kind in edges:
            u = px(x)
            c = self.theme.control_text if kind == "Undocked" else self.theme.selected_text
            for y in range(664, 740, 7):
                d.line(u, y, u, y + 3, c)
            left = min(1067, max(120, u + 5))
            if left >= end_label:
                d.box(left, 721, 85, 20, 5, self.theme.bg, self.theme.edge)
                d.txt(left, 731, 85, tr(kind), 12, c, CENTER, True)
                end_label = left + 90
        if focus:
            u, v = px(focus[0]), py(focus[1])
            d.line(u, 664, u, 742, self.theme.soft)
            d.dot(u, v, 4, self.theme.bg, self.theme.left, 2)
        if not points:
            msg = (
                tr("USB-C active. Select a puck slot for wireless signal.")
                if radio.wired
                else tr("Waiting for a wireless signal")
                if radio.port
                else tr("Connect a Steam Controller Puck")
            )
            d.txt(200, 703, 845, msg, 14, self.theme.soft, CENTER)

    def grip_history(self, d, now, rows):
        for value, (label, ink) in enumerate(self.theme.grips):
            y = 742 - 26 * value
            d.line(120, y, 1152, y, self.theme.grid)
            d.txt(27, y, 81, f"{value}  {label}", 12, ink, END, True)

        previous_end = previous_y = None
        for row in rows:
            if row.end < now - 8:
                continue
            start, end, value = max(now - 8, row.start), row.end, row.value
            if row is rows[-1] and now - end <= 0.05:
                end = now
            x = 1152 - (now - start) * 129
            u = 1152 - (now - end) * 129
            y = 742 - 26 * value
            label, ink = self.theme.grips[value]
            if previous_end == start:
                d.line(x, previous_y, x, y, self.theme.dim, 1.5)
            d.line(x, y, u, y, ink, 2.6)
            if end == now:
                d.dot(u, y, 7, color(ink, 0.18))
                d.dot(u, y, 3.6, ink)
                d.line(210, 632, 226, 632, ink, 3)
                d.txt(236, 632, 220, f"{value}  ·  {label}", 14, ink, START, True)
            previous_end, previous_y = end, y
        if previous_end is None:
            d.txt(299, 703, 660, tr("Waiting for controller input"), 14, self.theme.soft, CENTER)
        elif previous_end != now:
            d.txt(210, 632, 250, tr("Waiting for input"), 13, self.theme.soft)

    def plot(self, d, rows, now, lo, hi, colors):
        # Scroll finished segments as one cached layer. Only the newest
        # quarter-second needs fresh geometry between segment boundaries.
        def draw(art, blocks, right, baseline):
            transform = QTransform(
                129, 0, 0, -78 / (hi - lo), right - now * 129, baseline + lo * 78 / (hi - lo)
            )
            for i, c in enumerate(colors):
                art.style(None, color(c, 0.87), 1.65)
                for block in blocks:
                    art.p.drawPath(transform.map(block.paths[i]))

        d.p.save()
        d.p.setClipRect(QRectF(119, 662, 1034, 82))
        if len(rows) > 1:
            ratio = self.scale * self.devicePixelRatioF()
            trace = self.trace
            key = (rows[-1].start, lo, hi, ratio, colors)
            if trace.cache_key != key:
                trace.cache = QPixmap(round(1036 * ratio), round(84 * ratio))
                trace.cache.setDevicePixelRatio(ratio)
                trace.cache.fill(Qt.GlobalColor.transparent)
                brush = QPainter(trace.cache)
                draw(Art(brush, self.theme), list(rows)[:-1], 1034, 81)
                brush.end()
                trace.cache_key = key
                trace.cache_time = now
            d.p.drawPixmap(QPointF(118 - (now - trace.cache_time) * 129, 661), trace.cache)
        draw(d, (rows[-1],), 1152, 742)
        d.p.restore()

    def scope(self, d, now, radio, moving, n):
        d.box(24, 600, 1152, 178, 17, self.theme.panel, self.theme.edge)
        d.txt(47, 631, 146, tr("Signal history"), 18, self.theme.text, START, True)
        rows = self.trace.rows if self.trace is not None else ()
        if self.mode == RADIO:
            self.radio_history(d, radio, n)
            return
        for i in range(9):
            x = 120 + 129 * i
            d.line(x, 664, x, 742, self.theme.subgrid)
            d.txt(
                x - 32 if i < 8 else x - 64,
                757,
                64,
                ("−" + str(8 - i) + "s") if i < 8 else tr("Now"),
                11,
                self.theme.soft,
                CENTER if i < 8 else END,
                False,
                True,
            )
        if self.mode == GRIPS:
            self.grip_history(d, now, rows)
            return
        legend = (
            (tr("Left travel"), tr("Right travel")),
            ("LT", "RT"),
            (tr("Left pad"), tr("Right pad")),
            ("X", "Y", "Z"),
        )[self.mode]
        colors = (self.theme.left, self.theme.right, self.theme.third)
        for i, name in enumerate(legend):
            x = 212 + i * (64 if self.mode == 3 else 123)
            d.line(x, 632, x + 13, 632, colors[i], 3)
            d.txt(x + 21, 632, 98, name, 13, self.theme.soft)
        lo, hi = ((0, 100), (0, 100), (0, 32767), (-2000, 2000))[self.mode]
        if self.mode == 2:
            peak = max((block.peak for block in rows), default=0)
            hi = max(1000, 1000 * ((peak + 999) // 1000))
        if self.mode == 3:
            peak = max((block.peak for block in rows), default=0)
            hi = min(2000, 50 * (1 + int(peak / 50)))
            lo = -hi
        unit = ("%", "%", "", "°/s")[self.mode]
        for i in range(3):
            y = 664 + 39 * i
            d.line(120, y, 1152, y, self.theme.grid if i != 1 else self.theme.edge)
            d.txt(
                29,
                y,
                78,
                str(round(hi - (hi - lo) * i / 2)) + unit,
                12,
                self.theme.soft,
                END,
                False,
                True,
            )
        if rows:
            self.plot(d, rows, now, lo, hi, colors[: len(legend)])
        if self.mode == 3 and not moving:
            d.txt(299, 701, 660, tr("Waiting for motion samples"), 14, self.theme.soft, CENTER)
        elif not n:
            d.txt(299, 701, 660, tr("Waiting for controller input"), 14, self.theme.soft, CENTER)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    i18n.load_fonts()
    app.setApplicationName("Triton")
    if i18n.language() == "fa":
        app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    app.setApplicationVersion(VERSION)
    app.setDesktopFileName("triton-monitor")
    smoke = "--smoke-test" in sys.argv
    request = ("automations" if "--automation" in sys.argv or "--automations" in sys.argv else
               "model" if "--3d" in sys.argv else "show")
    if not smoke:
        try:
            instance = Instance()
            if not instance.acquire(request):
                sys.exit(0)
        except OSError as exc:
            QMessageBox.warning(None, tr("Triton startup"), str(exc))
            sys.exit(1)
    app.setQuitOnLastWindowClosed(False)
    win = Monitor()
    win.standalone = True
    if not smoke:
        instance.requested.connect(win.launch)
    if os.getenv("XDG_CURRENT_DESKTOP") == "Hyprland":
        win.setFixedSize(1200, 800)

        def allow_resize():
            win.setMinimumSize(840, 560)
            win.setMaximumSize(16777215, 16777215)

        QTimer.singleShot(500, allow_resize)
    win.launch("show" if smoke else request)
    if smoke:
        app.processEvents()
        if win.grab().isNull():
            sys.exit(1)
        QTimer.singleShot(300, app.quit)
    app.aboutToQuit.connect(win.shutdown)
    if not smoke:
        app.aboutToQuit.connect(instance.close)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: app.quit())
    sys.exit(app.exec())
