# SPDX-License-Identifier: GPL-3.0-only
import os
import struct
import sys
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import Triton as tr
from automation_ui import CONFIG
from PySide6.QtWidgets import QCheckBox
from triton_automation import Engine, Rule, Reading, decode, encode


def sample(t, keys=0, pct=80, dock="Undocked", since=0, power=False):
    return Reading(keys, t, pct, dock, since, power)


class Triggers(unittest.TestCase):
    def test_either_grip_and_one_launch(self):
        rule = Rule("pickup", "steam")
        for hand in (1 << 28, 1 << 29, 3 << 28):
            engine = Engine([rule])
            self.assertFalse(engine.step(1, {1: sample(1, hand, dock="Docked", power=True)}))
            self.assertFalse(engine.step(3.1, {1: sample(3.1, hand, since=3)}))
            self.assertFalse(engine.step(3.6, {1: sample(3.1, hand, since=3)}))
            self.assertFalse(engine.step(3.7, {1: sample(3.7, since=3)}))
            self.assertEqual(engine.step(4, {1: sample(4, hand, since=3)}), [rule])
            self.assertFalse(engine.step(7, {1: sample(7, hand, since=3)}))

    def test_bounce_redock_expiry_and_no_voltage(self):
        for powered, age, redock, delay in [(False, 3, False, 1), (True, .2, False, 1),
                                            (True, 3, True, 1), (True, 3, False, 6)]:
            engine = Engine([Rule("pickup", "notify")])
            engine.step(0, {1: sample(0, dock="Docked", power=powered)})
            engine.step(age, {1: sample(age, since=age)})
            if redock:
                engine.step(age + .1, {1: sample(age + .1, dock="Docked", since=age + .1)})
            self.assertFalse(engine.step(age + delay, {1: sample(age + delay, 1 << 28, since=age)}))

    def test_dock_requires_both_and_no_initial_fire(self):
        r = Rule("dock", "show")
        engine = Engine([r])
        for t, powered in [(0, False), (2, True), (6, False), (8, True)]:
            self.assertFalse(engine.step(t, {1: sample(t, dock="Docked", power=powered)}))
        engine.step(9, {1: sample(9, since=9)})
        self.assertFalse(engine.step(10, {1: sample(10, dock="Docked", since=10)}))
        self.assertEqual(engine.step(11, {1: sample(11, dock="Docked", since=10, power=True)}), [r])

    def test_low_hysteresis_and_missing_reports(self):
        rule = Rule("low", "notify")
        engine = Engine([rule])
        events = [i for i, pct in enumerate([12, 19, None, 15, 16, 15, 17, 11, 18, 15])
                  if engine.step(3*i, {1: sample(3*i, pct=pct)})]
        self.assertEqual(events, [3, 9])

    def test_rising_battery_crossing_and_rearm(self):
        for threshold, readings in [(80, [82, 77, None, 81, 79, 80, 77, 80]),
                                    (100, [100, 97, None, 100, 99, 100, 97, 100])]:
            rule = Rule("low", "notify", threshold, rising=True)
            self.assertEqual(decode(encode("Preview", [rule])), ("Preview", [rule]))
            engine = Engine([rule])
            hits = [t for t, pct in enumerate(readings)
                    if engine.step(3*t, {1: sample(3*t, pct=pct)})]
            self.assertEqual(hits, [3, 7])

    def test_battery_defaults_and_limits(self):
        self.assertEqual(decode('["Live",[{"event":"low","action":"notify","value":25}]]'),
                         ("Live", [Rule("low", "notify", 25)]))
        for value, rising in [(100, False), (101, True), (0, True), (50, "false")]:
            with self.assertRaises(ValueError):
                Rule("low", "notify", value, rising=rising)
        with self.assertRaises(ValueError):
            Rule("dock", "notify", rising=True)

    def test_high_threshold_rearms_at_full_charge(self):
        rule = Rule("low", "notify", 99)
        engine = Engine([rule])
        for t in (0, 4):
            self.assertFalse(engine.step(t, {1: sample(t, pct=100)}))
            self.assertEqual(engine.step(t + 1, {1: sample(t + 1, pct=99)}), [rule])

    def test_no_shared_holds_or_startup_press(self):
        rule = Rule("chord", "show")
        engine = Engine([rule])
        left, right = 1 << 17, 1 << 7
        both = left | right
        def tick(t, a, b=0):
            return engine.step(t, {1: sample(t, a), 2: sample(t, b)})
        for t, a, b in [(0, both, 0), (1, both, 0), (2, left, right),
                        (3, left, right), (4, both, 0), (4.3, both, 0)]:
            self.assertFalse(tick(t, a, b))
        self.assertEqual(tick(4.7, both), [rule])
        self.assertFalse(tick(8, both))
        tick(9, 0)
        tick(10, both)
        self.assertEqual(tick(10.7, both), [rule])

    def test_disabled_and_disconnect(self):
        r = Rule("lost", "notify")
        engine = Engine([r, Rule("lost", "steam", enabled=False)])
        self.assertFalse(engine.step(0, {}))
        engine.step(1, {1: sample(1), 2: sample(1)})
        self.assertEqual(engine.step(3, {}), [r])
        self.assertFalse(engine.step(7, {}))

    def test_invalid_settings_fail_closed(self):
        for raw in ("", "null", '[ "Live", [{"event":"unknown","action":"steam"}]]',
                    '["Live",[{"event":"chord","action":"launch","path":"relative"}]]',
                    '["Live",[{"event":"lost","action":"steam","enabled":"false"}]]'):
            self.assertEqual(decode(raw), ("Off", []))
        rules = [Rule("pickup", "notify"), Rule("chord", "show")]
        self.assertEqual(decode(encode("Preview", rules)), ("Preview", rules))


class Integration(unittest.TestCase):
    def setUp(self):
        self.app = tr.QApplication.instance() or tr.QApplication([])
        self.enterContext(patch("automation_ui.WINDOWS", False))
        self.enterContext(patch.object(tr.Receiver, "scan"))
        self.settings = self.enterContext(patch.object(tr, "QSettings")).return_value
        self.settings.value.side_effect = lambda key, fallback, **kwargs: fallback
        self.w = tr.Monitor()
        self.addCleanup(self.w.close)
        self.auto = self.w.automations

    def test_editor_preview_and_apply(self):
        self.assertIsNone(self.auto.engine)
        self.auto.open()
        d = self.auto.editor
        d.mode.setCurrentText("Preview")
        d.board.load([Rule("pickup", "steam")])
        d.save()
        self.settings.setValue.assert_called_with(CONFIG, encode("Preview", [Rule("pickup", "steam")]))
        with patch.object(self.auto, "perform") as perform:
            self.auto.step(1, {1: sample(1, dock="Docked", power=True)})
            self.auto.step(4, {1: sample(4, 1 << 28, since=3)})
            perform.assert_not_called()
            self.assertIn("Preview", d.history.item(0).text())
        d.board.select((d.board.stacks[0], 0))
        d.config.widget().findChild(QCheckBox, "enabled").setChecked(False)
        d.save()
        self.assertIsNone(self.auto.engine)
        d.board.select((d.board.stacks[0], 0))
        d.board.delete()
        d.save()
        self.assertEqual(self.auto.rules, [])
        d.close()

    def test_raw_reports_and_live_dispatch(self):
        dock = tr.Dock("a")
        ch = tr.Channel("Puck slot 1", "a", 1)
        self.w.rx.channels = {1: ch, 2: dock}
        self.addCleanup(self.w.rx.channels.clear)
        rule = Rule("pickup", "steam")
        self.auto.apply("Live", [rule])
        def send(t, keys):
            ch.ingest(struct.pack("<BBI", 0x42, 1, keys) + bytes(40), t)
            self.w.run_automations(t)
        with patch("automation_ui.QDesktopServices.openUrl", return_value=True) as launch:
            dock.ingest(b"\x79\x02", 1)
            ch.ingest(struct.pack("<BBB6H", 0x43, 4, 100, 4100, 4000, 4800, 0, 0, 0), 1)
            for i in range(1, 6):
                send(i*.5 + .5, 1 << 28)
            dock.ingest(b"\x79\x01", 3.1)
            send(3.3, 0)
            launch.assert_not_called()
            send(3.7, 1 << 29)
            launch.assert_called_once()
            self.assertEqual(launch.call_args.args[0].toString(), "steam://open/bigpicture")

    def test_launch_executable_only(self):
        with patch("automation_ui.QProcess.startDetached", return_value=(True, 123)) as launch:
            self.assertTrue(self.auto.perform(Rule("chord", "launch", path=sys.executable)))
            launch.assert_called_once_with(sys.executable, [])
