# SPDX-License-Identifier: GPL-3.0-only
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import Triton as tr
from blocks import HEIGHT
from PySide6.QtWidgets import QComboBox
from PySide6.QtCore import Qt, QPointF
from PySide6.QtTest import QTest
from triton_automation import (Action, Engine, LEFT, RIGHT, Reading, Rule, decode,
                               encode, export_rules, import_rules)


def read(t, keys, source="1", docked=False):
    return Reading(keys, t, 80, "Docked" if docked else "Undocked",
                   0 if docked else 2, docked, source)


class Programs(unittest.TestCase):
    def test_pickup_conditions_and_freshness(self):
        either, both, left, right, any_grip = [
            Rule("pickup", "notify", grip=g, settle_ms=250, window_ms=2000)
            for g in ("either", "both", "left", "right", "any")]
        long_dock = Rule("pickup", "show", dock_ms=3000)
        wrong_slot = Rule("pickup", "display", source="2")
        engine = Engine([either, both, left, right, any_grip, long_dock, wrong_slot])
        self.assertFalse(engine.step(0, {1: read(0, RIGHT, docked=True)}))
        self.assertFalse(engine.step(2.3, {1: read(2.1, RIGHT)}))
        self.assertEqual(engine.step(2.4, {1: read(2.4, 0)}), [any_grip])
        self.assertEqual(engine.step(2.7, {1: read(2.7, RIGHT)}), [either, right])
        self.assertEqual(engine.step(3, {1: read(3, LEFT)}), [left])
        self.assertEqual(engine.step(3.2, {1: read(3.2, LEFT | RIGHT)}), [both])
        self.assertFalse(engine.step(3.5, {1: read(3.5, LEFT | RIGHT)}))

    def test_grip_timeout_and_history_reset(self):
        engine = Engine([Rule("pickup", "steam", window_ms=250, settle_ms=100)])
        self.assertFalse(engine.step(0, {1: read(0, LEFT, docked=True)}))
        self.assertFalse(engine.step(2.2, {1: read(2.2, 0)}))
        self.assertFalse(engine.step(2.4, {1: read(2.4, LEFT)}))

    def test_usb_filter_and_cooldown(self):
        rule = Rule("chord", "notify", source="usb", hold_ms=250, cooldown_ms=1000)
        engine = Engine([rule])
        keys = (1 << 17) | (1 << 7)
        def step(t, k):
            return engine.step(t, {1: read(t, k, "usb"), 2: read(t, k)})
        step(0, 0)
        step(.1, keys)
        self.assertEqual(step(.4, keys), [rule])
        step(.5, 0)
        step(.6, keys)
        self.assertFalse(step(.9, keys))
        step(1, 0)
        step(1.1, keys)
        self.assertEqual(step(1.5, keys), [rule])
        self.assertFalse(engine.step(2, {2: read(2, 0)}))
        self.assertFalse(engine.step(3, {2: read(3, keys)}))
        self.assertFalse(engine.step(4, {2: read(4, keys)}))

    def test_portable_file(self):
        rule = Rule("pickup", "display", then=(Action("workspace", workspace=6), Action("steam")),
                    source="1", grip="left", dock_ms=2500, cooldown_ms=3500)
        self.assertEqual(import_rules(export_rules([rule])), [rule])
        self.assertEqual(decode(encode("Live", [rule])), ("Live", [rule]))
        self.assertEqual(decode('["Off",[{"event":"pickup","action":"steam"}]]'),
                         ("Off", [Rule("pickup", "steam")]))
        app = Rule("chord", "launch", path=sys.executable)
        portable = export_rules([app])
        self.assertNotIn("path", portable)
        self.assertEqual(import_rules(portable, lambda: sys.executable), [app])
        data = json.loads(portable)
        data["rules"][0]["actions"][0]["path"] = sys.executable
        with self.assertRaises(ValueError):
            import_rules(json.dumps(data))
        with self.assertRaises(ValueError):
            import_rules('{"version":1,"mode":"Live","rules":[]}')

    def test_invalid_times(self):
        for value in (-1, 120000, 1.5, False):
            with self.assertRaises(ValueError):
                Rule("pickup", "notify", settle_ms=value)


class Builder(unittest.TestCase):
    def setUp(self):
        self.app = tr.QApplication.instance() or tr.QApplication([])
        self.enterContext(patch("automation_ui.WINDOWS", False))
        self.enterContext(patch.object(tr.Receiver, "scan"))
        settings = self.enterContext(patch.object(tr, "QSettings")).return_value
        settings.value.side_effect = lambda k, d, **kw: d
        self.window = tr.Monitor()
        self.addCleanup(self.window.close)
        self.auto = self.window.automations

    def test_order_stop_on_failure_and_preview(self):
        rule = Rule("pickup", "notify", then=(Action("show"), Action("steam")))
        self.auto.apply("Preview", [rule])
        with patch.object(self.auto, "dispatch", side_effect=[True, False]) as run:
            self.auto.step(0, {1: read(0, 0, docked=True)})
            self.auto.step(3, {1: read(3, RIGHT)})
            run.assert_not_called()
            self.assertIn("Preview", self.auto.history[0])
            self.auto.apply("Live", [rule])
            self.auto.step(0, {1: read(0, 0, docked=True)})
            self.auto.step(3, {1: read(3, RIGHT)})
            self.assertEqual([c.args[0].action for c in run.call_args_list], ["notify", "show"])
            self.assertIn("Unavailable", self.auto.history[0])

    def test_edit_reorder_import_and_export(self):
        self.auto.open()
        d = self.auto.editor
        b = d.board
        self.app.processEvents()
        def drop(key, row):
            point = QPointF(90, 70 + HEIGHT*row)
            b.drag_new(key, point)
            b.drop(point)

        drop("pickup", 0)
        drop("grip", 1)
        c = d.config.widget().findChild(QComboBox, "grip")
        c.setCurrentIndex(c.findData("both"))
        drop("notify", 2)
        drop("show", 3)
        pos = b.stacks[0].pos + QPointF(50, HEIGHT * 3.5)
        QTest.mousePress(b, Qt.LeftButton, pos=pos.toPoint())
        pos -= QPointF(0, HEIGHT)
        QTest.mouseMove(b, pos.toPoint())
        QTest.mouseRelease(b, Qt.LeftButton, pos=pos.toPoint())
        rule = Rule("pickup", "show", then=(Action("notify"),), grip="both")
        self.assertEqual(d.compile_rules(), [rule])
        with tempfile.TemporaryDirectory() as path:
            folder = Path(path) / "rules.json"
            with patch("automation_ui.QFileDialog.getSaveFileName", return_value=(str(folder), "")):
                d.export_file()
            b.select((b.stacks[0], 0))
            b.delete()
            self.assertEqual(d.compile_rules(), [])
            d.mode.setCurrentText("Live")
            with patch("automation_ui.QFileDialog.getOpenFileName", return_value=(str(folder), "")):
                d.load_file()
            self.assertEqual(d.mode.currentText(), "Preview")
            self.assertEqual(d.compile_rules(), [rule])
            self.assertEqual(self.auto.mode, "Off")
            d.save()
            self.assertEqual(self.auto.mode, "Preview")
