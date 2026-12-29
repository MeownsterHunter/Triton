# SPDX-License-Identifier: GPL-3.0-only
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QHelpEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QSpinBox, QToolTip

import Triton as tr
from blocks import HEIGHT, LABELS, WIDTH, Stack
from triton_automation import Action, BUTTONS, Engine, Reading, Rule, decode, encode, export_rules, import_rules


class StackTests(unittest.TestCase):
    def test_round_trip(self):
        for r in [Rule("pickup", "wake", grip="any", enabled=False, source="3"),
                  Rule("pickup", "display", grip="left", then=(Action("steam"),), dock_ms=300),
                  Rule("lost", "notify", source="usb"),
                  Rule("puck_unplugged", "notify", repeat_minutes=7),
                  Rule("low", "workspace", workspace=2, value=12),
                  Rule("low", "notify", value=100, rising=True),
                  Rule("chord", "show", first="LB", hold_ms=1500, minimum=30)]:
            self.assertEqual(Stack.from_rule(r, QPointF()).compile(), r)
            self.assertEqual(import_rules(export_rules([r])), [r])

    def test_simultaneous_matches_follow_rule_order_across_slots(self):
        rules = [Rule("dock", "show", source="2"), Rule("dock", "notify", source="1")]
        engine = Engine(rules)
        def sample(t, docked):
            return engine.step(t, {i: Reading(0, t, 80, "Docked" if docked else "Undocked",
                                               2 if docked else 0, docked, str(i)) for i in (1, 2)})
        sample(0, False)
        self.assertEqual(sample(2, True), rules)

    def test_unknown_or_low_battery_blocks_action(self):
        r = Rule("dock", "notify", minimum=40, source="1")
        for percent, slot, match in [(None, "1", False), (39, "1", False),
                                     (40, "1", True), (80, "2", False)]:
            e = Engine([r])
            e.step(0, {1: Reading(0, 0, 80, "Undocked", 0, False, slot)})
            dock = Reading(0, 2, percent, "Docked", 2, True, slot)
            self.assertEqual(e.step(2, {1: dock}), [r] if match else [])


class CanvasTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.enterContext(patch("automation_ui.WINDOWS", False))
        self.enterContext(patch.object(tr.Receiver, "scan"))
        settings = self.enterContext(patch.object(tr, "QSettings")).return_value
        values = {}
        settings.value.side_effect = lambda k, d, **kw: values.get(k, d)
        settings.setValue.side_effect = values.__setitem__
        window = tr.Monitor()
        self.addCleanup(window.close)
        self.auto = window.automations
        self.auto.open()
        self.d = self.auto.editor
        self.d.resize(1250, 826)
        self.app.processEvents()
        self.b = self.d.board

    def drag(self, widget, start, end, modifiers=Qt.NoModifier):
        QTest.mousePress(widget, Qt.LeftButton, modifiers, start)
        local = widget.mapFromGlobal(self.b.mapToGlobal(end))
        self.app.sendEvent(widget, QMouseEvent(QEvent.MouseMove, QPointF(local),
                           QPointF(widget.mapToGlobal(local)), Qt.NoButton, Qt.LeftButton, modifiers))
        self.assertIsNotNone(self.b.dragging)
        QTest.mouseRelease(widget, Qt.LeftButton, modifiers, local)

    def drag_step(self, key, row=0):
        palette = self.d.palette
        self.drag(palette, palette.entries[key].center().toPoint(), QPoint(95, 70 + HEIGHT*row))

    def drop_below(self, lane, key):
        point = (lane.pos + QPointF(45, HEIGHT * (len(lane.blocks)+.5))) * self.b.scale + self.b.offset
        self.b.drag_new(key, point)
        self.assertEqual(self.b.snap, (lane, len(lane.blocks)))
        self.b.drop(point)

    def test_unplug_notification_interval_and_valid_steps(self):
        palette = self.d.palette
        self.assertTrue(palette.visibleRegion().contains(palette.entries["puck_unplugged"].toRect()))
        self.drag_step("puck_unplugged")
        self.assertEqual(self.d.compile_rules(), [Rule("puck_unplugged", "notify")])
        self.assertEqual(self.b.active.blocks[0].title, "Puck unplugged · 10 min")
        config = self.d.config.widget()
        self.assertFalse(self.d.branch_button.isEnabled())
        self.assertIsNone(config.findChild(QSpinBox, "cooldown_ms"))
        repeat = config.findChild(QSpinBox, "repeat_minutes")
        self.assertEqual((repeat.minimum(), repeat.value(), repeat.maximum()), (1, 10, 1440))
        repeat.setValue(3)
        self.assertEqual(self.b.active.blocks[0].title, "Puck unplugged · 3 min")
        self.b.select((self.b.active, 1))
        self.b.delete()
        for key in ("source", "battery", "grip", "launch", "steam"):
            self.drag_step(key, 1)
            self.assertEqual(len(self.b.stacks[0].blocks), 1)
        self.drag_step("notify", 1)
        self.d.mode.setCurrentText("Preview")
        self.d.save()
        self.d.revert()
        self.assertEqual(self.d.compile_rules(), [Rule("puck_unplugged", "notify", repeat_minutes=3)])

    def test_combo_branch_edit_save_and_fire(self):
        self.b.load([Rule("chord", "steam", first="L4", second="A", hold_ms=400)])
        self.d.branch_button.click()
        root = self.b.stacks[0]
        left, right = root.branches
        self.assertEqual(right.blocks[0].values["second"], "B")
        with self.assertRaisesRegex(ValueError, "Add an action"):
            self.d.compile_rules()
        self.drop_below(right, "show")
        self.b.select((root, 0))
        first = self.d.config.widget().findChild(QComboBox, "first")
        first.setCurrentIndex(first.findData("R4"))
        self.b.select((right, 0))
        self.d.config.widget().findChild(QSpinBox, "hold_ms").setValue(700)
        rules = self.d.compile_rules()
        self.assertEqual([r.first for r in rules], ["R4", "R4"])
        self.assertEqual([r.hold_ms for r in rules], [400, 700])
        self.assertTrue(rules[0].branch_group == rules[1].branch_group != 0)
        for restored in [decode(encode("Preview", rules))[1], import_rules(export_rules(rules))]:
            self.b.load(restored)
            self.assertEqual(len(self.b.stacks), 1)
            self.assertEqual(len(self.b.stacks[0].branches), 2)
            self.assertEqual(self.d.compile_rules(), rules)
        engine = Engine(rules)
        def press(t, *keys):
            bits = sum(1 << BUTTONS[key] for key in keys)
            return engine.step(t, {1: Reading(bits, t, 80, "Undocked", 0, False)})
        press(0)
        press(.01, "R4", "A")
        self.assertEqual(press(.5, "R4", "A"), [rules[0]])
        press(.6, "R4")
        press(.7, "R4", "B")
        self.assertFalse(press(1.2, "R4", "B"))
        self.assertEqual(press(1.5, "R4", "B"), [rules[1]])
        self.d.save()
        self.d.revert()
        self.assertEqual(len(self.b.stacks[0].branches), 2)

    def test_branch_simulation_delete_and_undo(self):
        original = Rule("pickup", "notify", grip="left")
        self.b.load([original])
        self.d.branch_button.click()
        root = self.b.stacks[0]
        lane = root.branches[1]
        self.drop_below(lane, "grip")
        c = self.d.config.widget().findChild(QComboBox, "grip")
        c.setCurrentIndex(c.findData("right"))
        self.drop_below(lane, "show")
        self.assertEqual(self.d.compile_rules(), [original, Rule("pickup", "show", grip="right")])
        with patch.object(self.auto, "dispatch") as send:
            self.d.run_test()
            self.assertEqual(self.b.playing, (root, 0))
            for index in range(3):
                self.d.advance()
                self.assertEqual(self.b.playing, (lane, index))
            self.assertEqual(self.d.history.count(), 4)
            for row, block in enumerate([root.blocks[0], *lane.blocks]):
                self.assertIn(block.title, self.d.history.item(row).text())
            self.d.advance()
            send.assert_not_called()
        self.b.select((lane, 0))
        self.b.delete()
        self.assertFalse(root.branches)
        self.assertEqual(self.d.compile_rules(), [original])
        self.b.undo()
        self.assertEqual(len(self.b.stacks[0].branches), 2)
        self.b.undo(True)
        self.assertEqual(self.d.compile_rules(), [original])

    def test_incompatible_group_rejected(self):
        bad = [Rule("chord", "steam", branch_group=1), Rule("pickup", "notify", branch_group=1)]
        self.assertEqual(decode(encode("Live", bad)), ("Off", []))
        with self.assertRaisesRegex(ValueError, "share"):
            import_rules(export_rules(bad))

    def test_library_clicks_leave_draft_and_selection_unchanged(self):
        palette = self.d.palette
        for populated in (False, True):
            if populated:
                self.b.load([Rule("pickup", "notify")])
            selected = self.b.selected
            before = self.d.compile_rules()
            for key, rect in palette.entries.items():
                QTest.mouseClick(palette, Qt.LeftButton, Qt.NoModifier, rect.center().toPoint())
                self.assertEqual(self.d.compile_rules(), before, key)
                self.assertEqual(self.b.selected, selected)
                self.assertFalse(self.b.undo_log)
                self.assertFalse(self.d.dirty)
                self.assertIsNone(palette.pressed)

    def test_battery_trigger_percentage_and_direction(self):
        self.assertEqual(LABELS["low"], "Battery")
        self.drag_step("low")
        self.drag_step("notify", 1)
        self.b.select((self.b.stacks[0], 0))
        editor = self.d.config.widget()
        percent = editor.findChild(QSpinBox, "value")
        direction = editor.findChild(QComboBox, "rising")
        percent.setValue(37)
        self.assertEqual(self.d.compile_rules(), [Rule("low", "notify", 37)])
        self.assertEqual(self.b.stacks[0].blocks[0].title, "Battery falls to 37%")
        direction.setCurrentText("Rises to")
        percent.setValue(100)
        self.assertEqual(self.b.stacks[0].blocks[0].title, "Battery rises to 100%")
        direction.setCurrentText("Falls to")
        self.assertEqual(self.d.compile_rules(), [Rule("low", "notify", 99)])
        self.b.undo()
        self.assertEqual(self.d.compile_rules(), [Rule("low", "notify", 100, rising=True)])
        self.b.select((self.b.stacks[0], 0))
        self.assertEqual(self.d.config.widget().findChild(QSpinBox, "value").value(), 100)

    def test_platform_action_availability(self):
        from automation_ui import platform_limit
        with patch("automation_ui.hyprland", return_value=False):
            self.assertIn("Hyprland", platform_limit("workspace"))
            self.assertIn("Windows", platform_limit("display"))
            self.assertFalse(platform_limit("steam"))
            with patch("automation_ui.WINDOWS", True):
                self.assertFalse(platform_limit("display"))
                self.assertFalse(platform_limit("wake"))
                self.assertIn("Windows virtual desktops", platform_limit("workspace"))
        with patch("automation_ui.hyprland", return_value=True):
            self.assertFalse(platform_limit("workspace"))
            self.assertFalse(platform_limit("display"))

    def test_windows_unavailable_action_tooltips_and_import(self):
        self.d.close()
        with patch("automation_ui.WINDOWS", True), patch("automation_ui.hyprland", return_value=False):
            self.auto.open()
            d = self.auto.editor
            self.app.processEvents()
            palette, board = d.palette, d.board
            rule = Rule("pickup", "workspace", workspace=2, grip="any")
            board.load([rule])
            board.fit()
            d.status()
            pos = palette.entries["workspace"].center().toPoint()
            step = (board.stacks[0].pos + QPointF(40, HEIGHT*1.5)) * board.scale + board.offset
            for widget, point in [(palette, pos), (board, step.toPoint())]:
                event = QHelpEvent(QEvent.ToolTip, point, widget.mapToGlobal(point))
                with patch.object(QToolTip, "showText") as show:
                    self.app.sendEvent(widget, event)
                    self.assertTrue(show.called, widget)
                    self.assertIn("Windows virtual desktops", show.call_args.args[1])
            QTest.mouseClick(palette, Qt.LeftButton, Qt.NoModifier, pos)
            self.assertIn("Hyprland", d.feedback.text())
            QTest.mousePress(palette, Qt.LeftButton, Qt.NoModifier, pos)
            self.assertIsNone(palette.pressed)
            QTest.mouseMove(palette, pos-QPoint(0, 40))
            self.assertIsNone(board.dragging)
            QTest.mouseRelease(palette, Qt.LeftButton, Qt.NoModifier, pos)
            self.assertEqual(d.compile_rules(), [rule])
            self.assertFalse(board.undo_log)
            board.select((board.stacks[0], 1))
            self.assertFalse(d.config.widget().findChild(QSpinBox, "workspace").isEnabled())
            d.mode.setCurrentText("Live")
            d.save()
            self.assertIn("Windows virtual desktops", d.feedback.text())
            self.assertEqual(self.auto.mode, "Off")
            self.auto.apply("Live", [rule])
            self.assertEqual(self.auto.mode, "Preview")
            board.delete()
            self.assertEqual(len(board.stacks[0].blocks), 1)

    def test_disconnect_uses_the_controller_label_across_the_editor(self):
        self.drag_step("lost")
        self.drag_step("notify", 1)
        label = "Controller Disconnected"
        self.assertEqual(LABELS["lost"], label)
        self.assertEqual(self.b.active.blocks[0].title, label)
        self.assertEqual(self.d.rule_selector.currentText(), label)
        rule, = self.d.compile_rules()
        self.assertEqual(rule.event, "lost")
        self.assertEqual(rule.trigger, label)

    def test_palette_drag_and_save(self):
        for i, k in enumerate(("pickup", "grip", "notify")):
            self.drag_step(k, i)
        self.assertEqual(self.d.compile_rules(), [Rule("pickup", "notify")])
        pos = self.b.stacks[0].pos
        self.d.mode.setCurrentText("Preview")
        self.d.save()
        self.d.close()
        self.auto.open()
        self.assertEqual(self.auto.editor.board.stacks[0].pos, pos)
        self.assertEqual(self.auto.editor.compile_rules(), self.auto.rules)

    def test_delete_selected_step_respects_focus_and_undo(self):
        b, d = self.b, self.d
        rule = Rule("low", "show", then=(Action("notify"),), name="Power")
        b.load([rule], [[40, 40]])
        field = d.config.widget().findChild(QSpinBox, "value")
        field.setFocus()
        QTest.keyClick(field, Qt.Key_Delete)
        self.assertEqual(len(b.stacks), 1)
        QTest.mouseClick(b, Qt.LeftButton, Qt.NoModifier, QPoint(80, 60 + HEIGHT))
        d.rule_name.setFocus()
        d.rule_name.setCursorPosition(0)
        QTest.keyClick(d.rule_name, Qt.Key_Delete)
        self.assertEqual(d.rule_name.text(), "ower")
        self.assertEqual(len(b.active.blocks), 3)
        d.fit_button.setFocus()
        QTest.keyClick(d.fit_button, Qt.Key_Delete)
        self.assertEqual([step.key for step in b.active.blocks], ["low", "notify"])
        b.undo()
        self.assertEqual([step.key for step in b.active.blocks], ["low", "show", "notify"])
        QTest.mouseClick(b, Qt.LeftButton, Qt.NoModifier, QPoint(80, 60 + HEIGHT))
        QTest.keyClick(b, Qt.Key_Delete)
        self.assertEqual([step.key for step in b.active.blocks], ["low", "notify"])
        b.select(None)
        QTest.keyClick(b, Qt.Key_Delete)
        self.assertEqual(len(b.active.blocks), 2)

    def test_return_one_step_to_library_preserves_tail_and_other_rules(self):
        b, d = self.b, self.d
        rules = [Rule("dock", "show", then=(Action("notify"),)), Rule("low", "show")]
        b.load(rules, [[40, 40], [360, 40]])
        start = QPoint(80, 60 + HEIGHT)
        def center(widget):
            return b.mapFromGlobal(widget.mapToGlobal(widget.rect().center()))
        self.drag(b, start, center(d.rule_selector))
        self.assertEqual(d.compile_rules(), rules)
        self.assertFalse(b.undo_log)
        self.drag(b, start, center(d.library_title))
        self.assertEqual(d.compile_rules(), [Rule("dock", "notify"), rules[1]])
        self.assertEqual(len(b.undo_log), 1)
        self.assertEqual(d.library_title.text().strip(), "Step library")
        b.undo()
        self.assertEqual(d.compile_rules(), rules)
        b.undo(True)
        self.assertEqual(d.compile_rules(), [Rule("dock", "notify"), rules[1]])
        self.drag(b, QPoint(80, 60), center(b.remove_target))
        self.assertEqual(d.compile_rules(), rules[1:])
        b.undo()
        self.assertEqual(d.compile_rules(), [Rule("dock", "notify"), rules[1]])

    def test_library_drop_branch_and_cancel(self):
        b, d = self.b, self.d
        rule = Rule("dock", "notify")
        b.load([rule])
        b.add_branch()
        self.drop_below(b.active.branches[1], "show")
        b.fit()
        start = ((b.active.branches[1].pos + QPointF(50, HEIGHT/2)) * b.scale + b.offset).toPoint()
        end = b.mapFromGlobal(d.library_title.mapToGlobal(d.library_title.rect().center()))
        QTest.mousePress(b, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(b, end)
        self.assertIn("Delete branch", d.library_title.text())
        QTest.keyClick(b, Qt.Key_Escape)
        QTest.mouseRelease(b, Qt.LeftButton, Qt.NoModifier, end)
        self.assertFalse(b.over_remove)
        self.assertEqual(len(b.active.branches), 2)
        self.drag(b, start, end)
        self.assertEqual(d.compile_rules(), [rule])
        b.undo()
        self.assertEqual(len(b.active.branches), 2)
        b.drag_new("notify", QPointF(50, 50))
        b.drop(QPointF(end))
        self.assertEqual(len(b.active.branches), 2)

    def test_only_the_current_rule_can_receive_steps(self):
        b = self.b
        rules = [Rule("pickup", "show", grip="any", then=(Action("steam"),)),
                 Rule("low", "notify")]
        b.load(rules, [[40, 40], [360, 40]])
        start = QPoint(80, 60 + HEIGHT)
        hidden = QPoint(400, 60 + HEIGHT)
        self.assertIsNone(b.hit(QPointF(hidden)))
        self.drag(b, start, hidden)
        self.assertEqual(self.d.compile_rules(), rules)
        self.assertFalse(b.undo_log)
        self.drag(b, start, QPoint(80, 60 + 2*HEIGHT), Qt.ShiftModifier)
        self.assertEqual(self.d.compile_rules(), [Rule("pickup", "steam", grip="any",
                         then=(Action("show"),)), rules[1]])
        b.undo()
        self.assertEqual(self.d.compile_rules(), rules)
        b.undo(True)
        self.assertEqual(self.d.compile_rules()[0].action, "steam")
        self.drag_step("dock")
        self.assertEqual(len(b.stacks), 2)
        self.assertIn("New rule", self.d.feedback.text())

    def test_rule_dropdown_keeps_sidebar_fixed_and_scrolls_to_last_rule(self):
        d, b, picker = self.d, self.b, self.d.rule_selector
        d.resize(924, 580)
        self.app.processEvents()
        baseline = d.library_title.mapTo(d, QPoint()).y()
        self.assertFalse(picker.isEnabled())
        rules = [Rule("low", "notify", value=i, name=f"Alert {i}") for i in range(1, 100)]
        rules.append(Rule("dock", "notify", name="x"*64, enabled=False))
        for count in (1, 2, 100):
            b.load(rules[:count])
            self.app.processEvents()
            self.assertEqual(picker.count(), count)
            self.assertEqual(d.library_title.mapTo(d, QPoint()).y(), baseline)
        picker.showPopup()
        self.app.processEvents()
        view = picker.view()
        self.assertTrue(view.isVisible())
        self.assertLessEqual(view.viewport().height(), 6 * view.sizeHintForRow(0))
        self.assertGreater(view.verticalScrollBar().maximum(), 0)
        QTest.keyClick(view, Qt.Key_End)
        QTest.keyClick(view, Qt.Key_Return)
        self.app.processEvents()
        self.assertIs(b.active, b.stacks[-1])
        self.assertEqual(d.rule_name.text(), "x"*64)
        self.assertIn("Disabled", picker.toolTip())
        self.assertEqual(d.library_title.mapTo(d, QPoint()).y(), baseline)

    def test_rule_dropdown_keeps_identical_triggers_distinct_and_reselects_root(self):
        b, picker = self.b, self.d.rule_selector
        b.load([Rule("pickup", "notify"), Rule("pickup", "show")])
        self.assertEqual(picker.itemText(0), picker.itemText(1))
        self.assertNotEqual(picker.itemData(0), picker.itemData(1))
        for _ in range(2):
            picker.showPopup()
            self.app.processEvents()
            view = picker.view()
            point = view.visualRect(picker.model().index(1, 0)).center()
            QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=point)
            self.app.processEvents()
            self.assertIs(b.active, b.stacks[1])
            self.assertEqual(b.selected, (b.active, 0))
            b.select((b.active, 1))
        self.assertFalse(self.d.dirty)

    def test_select_name_reorder_delete_and_restore(self):
        d, b = self.d, self.b
        b.load([Rule("dock", "notify", name="Charging")])
        d.new_button.click()
        self.assertFalse(b.visible_roots())
        self.assertEqual(d.rule_selector.currentIndex(), -1)
        self.assertEqual(d.rule_name.text(), "")
        self.drag_step("show")
        self.assertEqual(len(b.stacks), 1)
        QTest.keyClicks(d.rule_name, "Power")
        self.assertEqual(d.rule_selector.itemText(1), "Power")
        d.rule_selector.setCurrentIndex(0)
        self.assertEqual(d.rule_name.text(), "Charging")
        d.save()
        self.assertIn("trigger", d.feedback.text())
        self.assertEqual(d.rule_selector.currentIndex(), 1)
        self.assertEqual(d.rule_name.text(), "Power")
        self.drag_step("low")
        self.drag_step("show", 1)
        d.move_up.click()
        self.assertEqual(b.visible_roots(), [b.stacks[0]])
        self.assertFalse(d.move_up.isEnabled())
        self.assertTrue(d.move_down.isEnabled())
        d.rule_selector.setCurrentIndex(1)
        self.assertIs(b.active, b.stacks[1])
        self.assertEqual(d.delete_button.text(), "Delete rule")
        d.delete_button.click()
        self.assertEqual(d.rule_name.text(), "Power")
        b.undo()
        self.assertEqual(d.rule_name.text(), "Charging")
        d.rule_name.selectAll()
        QTest.keyClicks(d.rule_name, "On dock")
        d.save()
        self.assertEqual([r.name for r in self.auto.rules], ["Power", "On dock"])
        d.close()
        self.auto.open()
        d = self.auto.editor
        self.assertEqual([s.name for s in d.board.stacks], ["Power", "On dock"])
        d.move_down.click()
        self.assertEqual(d.rule_selector.currentIndex(), 1)
        self.assertEqual(d.rule_name.text(), "Power")
        d.delete_button.click()
        d.delete_button.click()
        self.assertEqual(d.rule_selector.count(), 0)
        self.assertFalse(d.board.visible_roots())
        self.assertEqual(d.rule_name.text(), "")

    def test_branch_group_stays_together_in_list_and_draft(self):
        d, b = self.d, self.b
        b.load([Rule("lost", "show"), Rule("chord", "notify", branch_group=2, second="A"),
                Rule("chord", "show", branch_group=2, second="B")])
        self.assertEqual(d.rule_selector.count(), 2)
        d.rule_selector.setCurrentIndex(1)
        QTest.keyClicks(d.rule_name, "Combos")
        d.move_up.click()
        self.assertEqual(len(b.active.branches), 2)
        names = ["Combos", "Combos", ""]
        rules = d.compile_rules()
        self.assertEqual([r.name for r in decode(encode("Preview", rules))[1]], names)
        self.assertEqual([r.name for r in import_rules(export_rules(rules))], names)
        d.flash(rules[2])
        self.assertIsNone(b.playing)
        d.close()
        self.auto.open()
        d = self.auto.editor
        self.assertEqual(d.rule_name.text(), "Combos")
        d.delete_button.click()
        self.assertEqual(d.compile_rules(), [rules[-1]])
        d.undo_button.click()
        self.assertEqual([r.name for r in d.compile_rules()], names)

    def test_pane_drag_keeps_settings_writes_out_of_the_render_loop(self):
        d = self.d
        save = self.auto.window.settings.setValue
        save.reset_mock()
        for split, start, delta in (
            (d.activity_split, QPoint(100, 3), QPoint(0, -10)),
            (d.settings_split, QPoint(3, 100), QPoint(-10, 0)),
        ):
            pane = split.widget(1)
            initial = split.sizes()[1]
            QTest.mousePress(pane, Qt.LeftButton, Qt.NoModifier, start)
            for step in range(1, 9):
                QTest.mouseMove(pane, start + delta)
                self.app.processEvents()
                self.assertEqual(split.sizes()[1], initial + 10 * step)
                save.assert_not_called()
            QTest.mouseRelease(pane, Qt.LeftButton, Qt.NoModifier, start)
        save.assert_not_called()
        height, width = d.activity_split.sizes()[1], d.settings_split.sizes()[1]
        d.close()
        self.assertEqual(save.call_count, 2)
        save.assert_any_call("automation/activityHeight", height)
        save.assert_any_call("automation/settingsWidth", width)

    def test_resize_from_panel_edges_refits_and_remembers_without_rule_edits(self):
        d, b = self.d, self.b
        b.load([Rule("pickup", "show", then=(Action("notify"),))])
        b.fit()
        def resize(panel, start, delta):
            QTest.mouseMove(panel, start)
            QTest.mousePress(panel, Qt.LeftButton, Qt.NoModifier, start)
            QTest.mouseMove(panel, start + delta)
            QTest.mouseRelease(panel, Qt.LeftButton, Qt.NoModifier, start)
            self.app.processEvents()
        activity = d.activity_split.widget(1)
        settings = d.settings_split.widget(1)
        original = b.size()
        resize(activity, QPoint(100, 3), QPoint(0, -90))
        self.assertEqual(b.height(), original.height()-90)
        resize(activity, QPoint(100, 3), QPoint(0, 30))
        self.assertEqual(b.height(), original.height()-60)
        resize(settings, QPoint(2, 100), QPoint(-140, 0))
        self.assertEqual(b.width(), original.width()-140)
        resize(settings, QPoint(2, 100), QPoint(40, 0))
        self.assertEqual(b.width(), original.width()-100)
        self.assertEqual((b.active.layout().center()*b.scale+b.offset).toPoint(), b.rect().center())
        self.assertFalse(d.dirty)
        sizes = settings.width(), activity.height()
        d.close()
        self.auto.open()
        d = self.auto.editor
        d.resize(1250, 826)
        self.app.processEvents()
        self.assertEqual((d.settings_split.sizes()[1], d.activity_split.sizes()[1]), sizes)
        d.resize(924, 580)
        self.app.processEvents()
        self.assertEqual(d.size().toTuple(), (924, 580))
        self.assertGreaterEqual(d.board.width(), 320)
        self.assertGreaterEqual(d.board.height(), 210)

    def test_fitted_rule_stays_visible_above_activity_after_resize(self):
        rule = Rule("pickup", "display", then=(Action("workspace", workspace=2), Action("steam")))
        self.b.load([rule], [[135, 207]])
        self.d.status()
        self.b.fit()
        self.d.resize(924, 580)
        self.app.processEvents()
        stack = self.b.stacks[0]
        for i, step in enumerate(stack.blocks):
            point = (stack.pos + QPointF(WIDTH/2, HEIGHT*(i+.5))) * self.b.scale + self.b.offset
            self.assertTrue(self.b.rect().contains(point.toPoint()), step.title)
            self.assertEqual(self.b.hit(point), (stack, i))
        self.assertLess(self.b.mapTo(self.d, self.b.rect().bottomLeft()).y(),
                        self.d.history.mapTo(self.d, QPoint()).y())
        self.assertEqual(self.d.compile_rules(), [rule])
        self.assertEqual(stack.pos, QPointF(135, 207))

    def test_invalid_draft_does_not_replace_running_rules(self):
        self.d.example()
        self.d.save()
        self.assertEqual(self.auto.mode, "Preview")
        before = list(self.auto.rules)
        self.d.new_button.click()
        self.drag_step("low")
        self.drag_step("battery", 1)
        self.assertEqual([s.blocks[0].key for s in self.b.stacks], ["pickup", "low"])
        self.d.rule_selector.setCurrentIndex(0)
        self.d.mode.setCurrentText("Live")
        self.d.save()
        self.assertIn("Add an action", self.d.feedback.text())
        self.assertEqual(self.d.rule_selector.currentIndex(), 1)
        self.assertEqual(self.auto.mode, "Preview")
        self.assertEqual(self.auto.rules, before)

    def test_mode_choices_apply_only_when_saved_and_stop_is_immediate(self):
        self.drag_step("low")
        self.drag_step("notify", 1)
        for name in ("Preview", "Live", "Preview", "Off", "Live"):
            previous = self.auto.mode
            option = self.d.mode.options[name]
            self.assertIn(self.d.mode.choices[name][0], option.text())
            option.trigger()
            self.assertTrue(option.isChecked())
            self.assertEqual(self.auto.mode, previous)
            self.assertIn(previous, self.d.live_label.text())
            self.assertEqual(self.d.apply_button.text(), f"Apply {name}")
            self.d.apply_button.click()
            self.assertEqual(self.auto.mode, name)
            self.assertEqual(self.d.mode.text(), name)
            self.assertEqual(self.d.live_label.text(), "Mode")
            self.assertEqual(self.auto.engine is None, name == "Off")
        self.d.mode.options["Preview"].trigger()
        self.d.stop_button.click()
        self.assertEqual(self.auto.mode, "Off")
        self.assertEqual(self.d.mode.currentText(), "Off")
        self.assertIsNone(self.auto.engine)
        self.assertEqual(self.auto.rules, [Rule("low", "notify")])

    def test_simulation_highlights_each_step_without_dispatch(self):
        self.d.example()
        history = self.d.history
        history.setFixedHeight(48)
        self.app.processEvents()
        with patch.object(self.auto, "dispatch") as dispatch:
            self.d.test.click()
            for i in range(4):
                self.assertEqual(self.b.playing, (self.b.stacks[0], i))
                self.assertEqual(history.count(), i+1)
                self.assertEqual(history.currentRow(), i)
                self.assertTrue(history.item(i).isSelected())
                self.assertIn(self.b.stacks[0].blocks[i].title, history.item(i).text())
                self.assertEqual(history.verticalScrollBar().value(), history.verticalScrollBar().maximum())
                self.d.advance()
            self.assertIsNone(self.b.playing)
            self.assertFalse(self.d.timer.isActive())
            dispatch.assert_not_called()
            self.assertEqual(self.auto.mode, "Off")

    def test_activity_shows_last_twelve_results_in_time_order(self):
        history = self.d.history
        for i in range(13):
            self.auto.record("Preview" if i < 12 else "Sent", Rule("low", "notify", name=f"Alert {i:02}"))
        self.assertEqual(history.count(), 12)
        for row in range(12):
            self.assertIn(f"Alert {row+1:02}", history.item(row).text())
        self.assertIn("Preview", history.item(0).text())
        self.assertIn("Sent", history.item(11).text())
        self.assertEqual(history.currentRow(), 11)
        self.assertGreater(history.verticalScrollBar().maximum(), 0)
        self.assertEqual(history.verticalScrollBar().value(), history.verticalScrollBar().maximum())

    def test_preview_replacing_simulation_stays_visible_on_retranslation(self):
        self.d.example()
        self.d.run_test()
        self.d.advance()
        self.auto.record("Preview", Rule("low", "notify", name="Battery alert"))
        self.d.retranslate()
        self.assertFalse(self.d.timer.isActive())
        self.assertEqual(self.d.history.count(), 1)
        self.assertIn("Battery alert", self.d.history.item(0).text())

    def test_stop_and_reopen_an_unfinished_draft(self):
        self.d.example()
        self.d.mode.setCurrentText("Live")
        self.d.save()
        self.assertIsNotNone(self.auto.engine)
        self.d.new_button.click()
        self.drag_step("low")
        self.d.stop_button.click()
        self.assertIsNone(self.auto.engine)
        self.d.close()
        self.auto.open()
        restored = self.auto.editor
        self.assertEqual(restored.mode.currentText(), "Off")
        self.assertEqual(len(restored.board.stacks), 2)
        restored.revert()
        self.assertEqual(restored.compile_rules(), self.auto.rules)
        self.assertEqual(len(restored.board.stacks), 1)
        restored.board.undo()
        self.assertEqual(len(restored.board.stacks), 2)

    def test_reopened_preview_draft_does_not_inherit_live_mode(self):
        self.drag_step("low")
        self.drag_step("notify", 1)
        self.d.mode.setCurrentText("Live")
        self.d.save()
        self.d.example()
        self.d.close()
        self.auto.open()
        self.assertEqual(self.auto.mode, "Live")
        self.assertEqual(self.auto.editor.mode.currentText(), "Preview")
        self.auto.editor.save()
        self.assertEqual(self.auto.mode, "Preview")
