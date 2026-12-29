# SPDX-License-Identifier: GPL-3.0-only
import os
from pathlib import Path
import struct
import unittest
from unittest.mock import patch, Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import Triton as tr
import winhid


def report(seq=1, keys=0, tick=0, kind=0x42):
    buf = bytearray(54 if kind == 0x42 else 46)
    struct.pack_into("<BBI", buf, 0, kind, seq, keys)
    struct.pack_into("<hhHhhH", buf, 20 if kind == 0x47 else 18, 1, 2, 3456, 4, 5, 6789)
    struct.pack_into("<H" if kind == 0x47 else "<I", buf, 32 if kind == 0x47 else 30, tick)
    struct.pack_into("<6h", buf, 34, 10, 20, 30, -40, 50, -60)
    return buf


class Protocol(unittest.TestCase):
    def test_reports(self):
        for kind in (0x42, 0x45, 0x47):
            s = tr.parse(report(tick=15, kind=kind), 1)
            self.assertEqual((s.tick, s.analog[8], s.analog[11]), (15, 3456, 6789))
            self.assertEqual(s.tick_us, 32 if kind == 0x47 else 1)
            self.assertEqual(s.motion[3:], (-40, 50, -60))
        self.assertIsNone(tr.parse(b"\x42", 1))
        self.assertIsNone(tr.parse(bytes(54), 1))

    def test_dock(self):
        ch = tr.Channel("Puck slot 1", "1", 1)
        dock = tr.Dock("1")

        def power(mv, t):
            ch.ingest(struct.pack("<BBB6H", 0x43, 4, 100, 4100, 4000, mv, 0, 0, 0), t)

        power(4800, 1)
        self.assertFalse(tr.docked(ch, dock, 1))
        dock.ingest(b"\x79\x02", 2)
        self.assertFalse(tr.docked(ch, dock, 2))
        power(4800, 3)
        self.assertTrue(tr.docked(ch, dock, 3))
        self.assertFalse(tr.docked(ch, dock, 12))
        for mv in (0, 60, 1740, 3999):
            power(mv, 13)
            self.assertFalse(tr.docked(ch, dock, 13))
        power(4800, 14)
        dock.ingest(b"\x79\x01", 15)
        self.assertFalse(tr.docked(ch, dock, 15))

    def test_reconnect_preserves_new_power_in_either_report_order(self):
        dock = tr.Dock("1")
        dock.ingest(b"\x79\x02", 2.0)
        power = struct.pack("<BBB6H", 0x43, 4, 100, 4100, 4000, 4900, 0, 0, 0)
        for order in ((power, report()), (report(), power)):
            with self.subTest(power_first=order[0] == power):
                ch = tr.Channel("Puck slot 1", "1", 1)
                ch.ingest(report(), .5)
                ch.ingest(order[0], 2.1)
                ch.ingest(order[1], 2.2)
                self.assertTrue(tr.docked(ch, dock, 2.3))
                ch.ingest(report(), 4.0)
                self.assertFalse(tr.docked(ch, dock, 4.0))

    def test_full_battery_on_puck(self):
        ch = tr.Channel("Puck slot 1", "1", 1)
        dock = tr.Dock("1")
        dock.info.dock = "Docked"
        for mv, current in ((4920, 106), (4980, 106), (4980, 0), (0, 0)):
            with self.subTest(mv=mv, current=current):
                ch.ingest(struct.pack("<BBB6H", 0x43, 4, 100, 4100, 4000, mv, 0, current, 0), 1)
                self.assertEqual(tr.docked(ch, dock, 1), mv > 0)

    def test_motion_and_grips(self):
        ch = tr.Channel("Puck slot 1")
        ch.trace = tr.Trace(tr.GRIPS)
        for i, state in enumerate((0, 1 << 29, 1 << 28, 3 << 28)):
            ch.ingest(report(i, state, i), 10 + i * 0.004)
        self.assertEqual([s.value for s in ch.trace.rows], [0, 1, 2, 3])
        ch.trace = tr.Trace(tr.GYRO)
        ch.ingest(report(4, tick=3), 10.016)
        self.assertFalse(ch.trace.rows)
        ch.ingest(report(5, tick=4), 10.020)
        self.assertTrue(ch.trace.rows)
        self.assertEqual(ch.gaps, 0)
        with patch.object(tr, "set_motion", return_value=True) as motion:
            ch.fd = 5
            ch.request_motion(10.021)
            ch.release_motion()
            motion.assert_not_called()
            ch.imu_time = 0
            ch.request_motion(10.022)
            ch.release_motion()
            self.assertEqual([c.args[1] for c in motion.call_args_list], [True, False])

    def test_recover_motion_after_three_failed_requests(self):
        ch = tr.Channel("USB-C")
        ch.fd = 5
        ch.orientation = Mock()
        with patch.object(tr, "set_motion", return_value=True) as motion:
            for i, now in enumerate((10, 12, 14, 15, 22)):
                # Keep input flowing while the gyro timestamp stalls.
                while ch.sample and ch.sample.time + .1 < now:
                    ch.ingest(report(i), ch.sample.time + .1)
                ch.ingest(report(i), now)
                ch.request_motion(now)
            self.assertEqual(motion.call_count, 4)
            ch.ingest(report(tick=4000), 23)
            self.assertEqual(ch.motion_tries, 0)
            ch.orientation.ingest.assert_called_once()
            ch.release_motion()
            motion.assert_called_with(5, False)

    def test_firmware(self):
        for rid, pid in [(1, 0x1302), (2, 0x1304)]:
            raw = bytes([rid, 0x83, 10]) + struct.pack("<BIBI", 1, pid, 4, 123456)
            self.assertEqual(tr.firmware_id(raw, rid), 123456)
            self.assertIsNone(tr.firmware_id(raw[:-1], rid))
            self.assertIsNone(tr.firmware_id(raw, 3 - rid))

    def test_windows_collections(self):
        def device(i, usage, serial):
            return dict(
                path=f"test&mi_{i:02x}#slot".encode(),
                vendor_id=0x28DE,
                product_id=0x1304,
                usage_page=0xFF00,
                usage=usage,
                interface_number=-1,
                serial_number=serial,
            )

        rows = [
            device(2, 1, "A"),
            device(6, 2, "A"),
            device(3, 1, "B"),
            device(6, 1, "A"),
            device(0, 1, "A"),
        ]
        found = list(winhid.collections(rows))
        self.assertEqual([r[2] for r in found], [2, 6, 3])
        self.assertEqual(found[0][1], found[1][1])
        self.assertNotEqual(found[0][1], found[2][1])
        hid = Mock()
        hid.read.return_value = [0x7B] + [0] * 53
        self.assertEqual(len(winhid.receive(hid)), 13)
        hid.read.return_value = []
        with self.assertRaises(BlockingIOError):
            winhid.receive(hid)

    def test_about(self):
        app = tr.QApplication.instance() or tr.QApplication([])
        with patch.object(tr.Receiver, "scan"):
            win = tr.Monitor()
            try:
                win.show()
                app.processEvents()
                win.about.click()
                app.processEvents()
                dialog = win.findChild(tr.QDialog)
                self.assertTrue(dialog.isVisible())
                labels = [label.text() for label in dialog.findChildren(tr.QLabel)]
                self.assertIn(f"Triton  {tr.VERSION}", labels)
                root = Path(__file__).resolve().parents[1]
                for notice in (tr.AFFILIATION, tr.TRADEMARKS, tr.HARDWARE_NOTICE):
                    self.assertIn(notice, labels)
                    for doc in ("README.md", "THIRD_PARTY.md"):
                        self.assertIn(notice, (root / doc).read_text(encoding="utf-8"))
                dialog.findChild(tr.QPushButton).click()
                self.assertFalse(dialog.isVisible())
            finally:
                win.close()

    def test_ui(self):
        app = tr.QApplication.instance() or tr.QApplication([])
        with patch.object(tr.Receiver, "scan"):
            win = tr.Monitor()
            try:
                win.show()
                app.processEvents()
                self.assertEqual(win.mode, tr.RADIO)
                for i in range(len(tr.MODES)):
                    win.group.button(i).click()
                    self.assertFalse(win.grab().isNull())
                for palette in tr.THEMES.values():
                    win.apply_theme(palette)
                    self.assertEqual(tr.theme_icon(palette.name, 48).height(), 48)
                    self.assertFalse(win.windowIcon().isNull())
                    self.assertFalse(win.grab().isNull())
            finally:
                win.close()
