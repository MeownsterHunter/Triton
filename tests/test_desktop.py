# SPDX-License-Identifier: GPL-3.0-only
from contextlib import nullcontext
import os
import tempfile
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtTest import QTest
import Triton as tr
import automation_ui as ui
import desktop_runtime as runtime
from triton_automation import Rule, Action, Reading
from hypr_actions import sequence, steam_window, target_output

PICKUP = Rule("pickup", "display", then=(Action("workspace", workspace=2), Action("steam")))


class Desktop(unittest.TestCase):
    def setUp(self):
        self.app = tr.QApplication.instance() or tr.QApplication([])
        self.enterContext(patch.object(tr.Receiver, "scan"))
        self.enterContext(patch.object(tr, "login", return_value=False))
        settings = self.enterContext(patch.object(tr, "QSettings")).return_value
        settings.value.side_effect = lambda name, fallback, **kw: fallback
        self.w = tr.Monitor()
        self.a = self.w.automations
        self.addCleanup(self.w.shutdown)

    def test_puck_badge_tracks_usb_without_active_controller(self):
        self.assertFalse(self.w.puck.art.isNull())
        for present in (True, False, True):
            self.w.rx.puck_present = present
            self.w.refresh()
            self.assertEqual(self.w.puck.connected, present)
            self.assertFalse(self.w.is_docked)

    def test_braid_tracks_theme_and_usb_in_both_views(self):
        self.w.show()
        self.app.processEvents()
        popout = tr.QWidget()
        self.addCleanup(popout.close)
        self.w.popout_puck = tr.PuckBadge(popout, standalone=True)
        popout.resize(680, 400)
        popout.show()
        self.app.processEvents()
        badges = self.w.puck, self.w.popout_puck
        self.assertEqual(popout.width(), badges[1].geometry().right()+1)
        self.w.rx.puck_present = True
        self.w.refresh()
        previous = None
        for theme in tr.THEMES.values():
            self.w.apply_theme(theme)
            for badge in badges:
                self.assertIs(badge.theme, theme)
                self.assertTrue(badge.connected)
            # Inspect only the arc, excluding the Puck body and USB status dot.
            braid = tr.puck_cable(theme.pad_left, 134).toImage().copy(80, 7, 54, 24)
            self.assertFalse(braid.isNull())
            self.assertNotEqual(previous, braid)
            previous = braid
        self.w.rx.puck_present = False
        self.w.refresh()
        for badge in badges:
            self.assertFalse(badge.connected)
            self.assertFalse(badge.grab().isNull())

    def test_language_switch_preserves_engine_activity_draft_and_simulation(self):
        app, w, auto = self.app, self.w, self.a
        self.addCleanup(app.setLayoutDirection, app.layoutDirection())
        self.addCleanup(tr.i18n.set_language, tr.i18n.language())
        w.show()
        rule = Rule("low", "notify", name="Battery alert")
        auto.apply("Preview", [rule])
        auto.record("Preview", rule)
        engine = auto.engine
        auto.open()
        d = auto.editor
        d.rule_name.selectAll()
        QTest.keyClicks(d.rule_name, "My draft")
        undo = len(d.board.undo_log)
        self.assertTrue(undo)
        selected = d.board.selected
        for locale in ("es", "fa", "al_bhed", "en"):
            w.change_language(locale)
            app.processEvents()
            self.assertEqual(w.isRightToLeft(), locale == "fa")
            self.assertIs(auto.engine, engine)
            self.assertIs(auto.editor, d)
            self.assertTrue(d.dirty)
            self.assertEqual(d.rule_name.text(), "My draft")
            self.assertEqual(d.board.selected, selected)
            self.assertEqual(len(d.board.undo_log), undo)
            self.assertEqual(w.tray_rules.text(), tr.tr("Automation…"))
            self.assertEqual(d.heading.text(), tr.tr("Automation"))
            self.assertEqual(d.mode.currentText(), "Preview")
            self.assertEqual(d.mode.text(), tr.tr("Preview"))
            self.assertIn(tr.tr("Preview"), d.history.item(0).text())
            self.assertIn(rule.trigger, d.history.item(0).text())
        d.run_test()
        d.advance()
        w.change_language("es")
        self.assertTrue(d.timer.isActive())
        for row in range(2):
            self.assertIn(d.board.active.blocks[row].title, d.history.item(row).text())
        self.assertEqual(d.history.currentRow(), 1)
        d.stop_test()

    def test_space_keeps_input_automation_and_3d_live(self):
        from dataclasses import replace
        import controller_view
        ch = tr.Channel("Puck slot 1", "1-10", 1)
        ch.info.poll = Mock()
        self.enterContext(patch.object(self.w.rx, "inputs", return_value=[ch]))
        self.a.apply("Preview", [PICKUP])
        self.a.step = Mock()
        self.w.show()
        self.app.processEvents()
        ch.sample = replace(tr.IDLE, time=tr.monotonic(), seq=1)
        self.w.refresh()
        QTest.keyClick(self.w, tr.Qt.Key.Key_Space)
        self.a.step.reset_mock()
        model = Mock()
        model.setVisible.side_effect = lambda visible: self.assertTrue(model.sync.called)
        with patch.object(controller_view, "ControllerView", return_value=model), \
                patch.object(tr.QApplication, "platformName", return_value="wayland"), \
                patch.object(tr.Path, "is_file", return_value=True):
            self.w.view3d.click()
        self.assertTrue(model.setVisible.called)
        self.assertIs(self.w.motion_channel, ch)
        ch.sample = replace(ch.sample, time=tr.monotonic(), keys=1, seq=2)
        self.w.refresh()
        self.assertIs(self.w.view[1], ch.sample)
        self.assertEqual(self.w.view[2], 1)
        self.assertTrue(self.w.source.isEnabled())
        self.assertTrue(self.a.step.called)
        model.sync.assert_called_with(ch.sample, 1, self.w.theme)
        ch.sample = None
        self.w.refresh()
        self.assertIsNone(self.w.motion_channel)
        self.assertIsNone(self.w.trace)
        model.sync.assert_called_with(tr.IDLE, 0, self.w.theme)

    def test_header_groups_power_and_distinguishes_input_from_signal(self):
        def header(power=None, rate=None, gaps=0, online=False, wired=False):
            art = Mock()
            self.w.header(art, power, rate, gaps, online, wired)
            return {call.args[3]: call.args[0] for call in art.txt.call_args_list}

        idle = header()
        self.assertIn("Waiting for input", idle)
        self.assertIn("Dock unknown", idle)
        self.assertNotIn("Undocked", idle)
        self.w.is_docked = True
        full = header((4, 100, 4180, 4980, 106), 264, 0, True)
        self.assertIn("264 input reports/s", full)
        self.assertIn("0 gaps in reports", full)
        self.assertNotIn("LIVE", full)
        for label in ("Docked", "100%", "Full", "Dock input", "4.98 V  ≈106 mA"):
            self.assertTrue(477 <= full[label] < 870)
        self.w.is_docked = False
        wired = header((2, 70, 3940, 5000, 312), 260, 1, True, True)
        self.assertIn("1 gap in reports", wired)
        self.assertIn("USB input", wired)
        self.assertIn("Charging", wired)
        self.assertNotIn("Dock input", wired)

    def test_signal_readout_expires_and_survives_view_switches(self):
        from dataclasses import replace
        ch = tr.Channel("Puck", "1-10", 1)
        ch.info.poll = Mock()
        self.enterContext(patch.object(self.w.rx, "inputs", return_value=[ch]))
        self.w.show()
        now = tr.monotonic()
        ch.sample = replace(tr.IDLE, time=now)
        ch.signal = now, -52
        self.w.refresh()
        self.assertEqual(self.w.source.signal_dbm, -52)
        self.w.choose(tr.GRIPS)
        self.w.refresh()
        self.assertEqual(self.w.source.signal_dbm, -52)
        ch.signal = now - 4, -52
        self.w.refresh()
        self.assertIsNone(self.w.source.signal_dbm)

    def test_stick_contact_tracks_each_side_and_disconnect(self):
        left, right = 1 << 24, 1 << 20
        for bits, connected, expected in (
            (0, True, ("No", "No")),
            (left, True, ("Yes", "No")),
            (right, True, ("No", "Yes")),
            (left | right, True, ("Yes", "Yes")),
            (left | right, False, ("—", "—")),
        ):
            with self.subTest(bits=bits, connected=connected):
                art = Mock()
                self.w.details(art, tr.IDLE, bits, False, connected)
                contact_y = next(c.args[1] for c in art.txt.call_args_list if c.args[3] == "Stick contact")
                row = sorted((c.args[0], c.args[3]) for c in art.txt.call_args_list if c.args[1] == contact_y)
                self.assertEqual([text for _, text in row], ["Stick contact", *expected])

    def test_automation_label_opens_editor(self):
        self.assertEqual(self.w.rules.text(), "Automation")
        self.assertEqual(self.w.tray_rules.text(), "Automation…")
        self.w.tray_rules.trigger()
        self.assertTrue(self.a.editor.isVisible())

    def test_dashboard_quit_stops_background_work(self):
        self.w.launch("show")
        self.a.apply("Preview", [PICKUP])
        self.a.open()
        self.a.editor.close()
        self.assertIsNotNone(self.a.engine)
        self.assertTrue(self.w.quit_button.isVisible())
        self.assertEqual(self.w.quit_button.text(), "Quit")
        self.assertGreater(self.w.quit_button.x(), self.w.themes.geometry().right())
        job = Mock()
        self.a.pending[PICKUP] = job, 1
        with patch.object(tr.QApplication, "quit") as quit_app:
            self.w.quit_button.click()
            quit_app.assert_called_once()
        job.stop.assert_called_once()
        self.assertIsNone(self.a.engine)
        self.assertFalse(self.w.rx.timer.isActive())
        self.assertFalse(self.a.tray.isVisible())

    def test_close_reopen_quit(self):
        self.w.launch("show")
        self.assertTrue(self.w.isVisible())
        self.enterContext(patch.object(self.w, "has_tray", return_value=True))
        self.w.close()
        self.assertFalse(self.w.isVisible())
        self.assertTrue(self.w.frame.isActive())
        action = next(a for a in self.w.tray_menu.actions() if a.text()=="Open Triton")
        action.trigger()
        self.assertTrue(self.w.isVisible())
        self.a.open()
        self.a.apply("Live", [Rule("pickup","show")])
        job = Mock()
        self.a.pending[PICKUP] = job, 1
        with patch.object(tr.QApplication,"quit") as quit_app:
            self.w.quit_action.trigger()
            quit_app.assert_called_once()
        job.stop.assert_called_once()
        self.assertFalse(self.w.frame.isActive())
        self.assertFalse(self.w.rx.timer.isActive())
        self.assertIsNone(self.a.engine)
        self.assertIsNone(self.a.editor)
        self.assertFalse(self.a.tray.isVisible())

    def test_startup_menu_reports_saved_state(self):
        state = False
        def register(enabled=None):
            nonlocal state
            if enabled is not None:
                state = enabled
            return state
        with patch.object(tr, "login", side_effect=register), \
                patch.object(tr.QSystemTrayIcon, "showMessage") as notify:
            for expected in ("On", "Off"):
                self.w.login_action.trigger()
                self.assertTrue(self.w.login_action.text().endswith(expected))
                self.assertFalse(self.w.login_action.icon().isNull())
                self.assertTrue(self.w.frame.isActive())
            self.assertEqual(notify.call_count, 2)

    def test_no_tray(self):
        self.w.show()
        with patch.object(self.w,"has_tray", return_value=False):
            self.w.close()
        self.assertTrue(self.w.closed_down)

    def test_refused_permission_blocks_whole_stack(self):
        self.enterContext(patch.object(ui,"WINDOWS",True))
        rule = Rule("pickup","steam",then=(Action("show"),))
        self.a.set_permissions({"Steam"})
        self.a.apply("Live",[rule])
        self.assertEqual(self.a.mode, "Preview")
        with patch.object(self.a,"dispatch") as send:
            self.assertFalse(self.a.perform(rule))
            send.assert_not_called()
        self.a.set_permissions({"Steam","Triton"})
        self.assertEqual(self.a.mode,"Preview")
        self.a.apply("Live",[rule])
        self.assertEqual(self.a.mode,"Live")
        self.a.set_permissions(set())
        self.assertEqual(self.a.mode,"Preview")
        self.assertFalse(self.a.dispatch(Action("steam"),"pickup"))
        self.assertTrue(self.a.forbidden("wake"))

    def test_ipc(self):
        with tempfile.TemporaryDirectory() as folder:
            first = runtime.Instance(folder)
            second = runtime.Instance(folder)
            self.assertTrue(first.acquire("show"))
            try:
                events = []
                first.requested.connect(events.append)
                script = ("from desktop_runtime import Instance; from PySide6.QtCore import QCoreApplication; "
                          "import sys; app=QCoreApplication([]); peer=Instance(sys.argv[1]); "
                          "sys.exit(int(peer.acquire('automations')))")
                with subprocess.Popen([sys.executable, "-B", "-c", script, folder]) as peer:
                    for _ in range(400):
                        QTest.qWait(25)
                        if events and peer.poll() is not None:
                            break
                    self.assertEqual(peer.wait(timeout=3), 0)
                self.assertEqual(events,["automations"])
            finally:
                first.close()
            self.assertTrue(second.acquire("show"))
            second.close()

    def test_redock_cancels_pending(self):
        self.enterContext(patch("automation_ui.hyprland",return_value=True))
        self.enterContext(patch("automation_ui.WINDOWS",False))
        self.a.apply("Live", [PICKUP])
        dock = Reading(0,0,100,"Docked",0,True)
        self.a.step(0,{1:dock})
        with patch("hypr_actions.HyprActions") as job:
            self.a.step(3,{1:Reading(1<<29,3,100,"Undocked",2,False)})
            job.return_value.advance.assert_called_once()
            self.a.step(4,{1:dock})
            job.return_value.stop.assert_called_once()
            self.assertFalse(self.a.pending)


class Discovery(unittest.TestCase):
    def test_detects_puck_even_when_sleeping_or_access_denied(self):
        rx = Mock(channels={})
        if tr.WINDOWS:
            devices = self.enterContext(patch.object(tr.winhid, "discover"))
            self.enterContext(patch.object(tr.winhid, "connect", side_effect=PermissionError))
        else:
            devices = self.enterContext(patch.object(tr, "endpoints"))
            self.enterContext(patch.object(tr.os, "open", side_effect=PermissionError))
        for interface in (6, 0, 2, None):
            with self.subTest(interface=interface):
                devices.return_value = [] if interface is None else [("dev", "puck", interface)]
                tr.Receiver.scan(rx)
                self.assertEqual(rx.puck_present, interface in (6, 2))
                self.assertEqual(rx.denied, interface is not None)
                self.assertFalse(rx.channels)


class Startup(unittest.TestCase):
    def test_xdg(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,
                XDG_CONFIG_HOME=folder,HYPRLAND_INSTANCE_SIGNATURE=""), patch.object(runtime.sys,"platform","linux"):
            runtime.login(True)
            self.assertTrue(runtime.login())
            text=(Path(folder)/"autostart/triton-monitor.desktop").read_text()
            self.assertNotIn("--tray",text)
            runtime.login(False)
            self.assertFalse(runtime.login())

    @unittest.skipUnless(sys.platform == "linux", "Requires Linux systemd symlink semantics")
    def test_hyprland_toggle_updates_future_sessions_only(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,
                XDG_CONFIG_HOME=folder, HYPRLAND_INSTANCE_SIGNATURE="test"), \
                patch.object(runtime.sys, "platform", "linux"):
            unit = Path(folder)/"systemd/user/triton-monitor.service"
            link = unit.parent/"hyprland-session.target.wants"/unit.name
            def systemctl(*args):
                if args == ("is-active", "--quiet", "hyprland-session.target"):
                    return
                if args == ("enable", unit.name):
                    link.parent.mkdir(exist_ok=True)
                    link.symlink_to(unit)
                elif args == ("disable", unit.name):
                    link.unlink()
                else:
                    self.fail(f"Unexpected command {args}")
            with patch.object(runtime, "systemctl", side_effect=systemctl):
                self.assertFalse(runtime.login())
                self.assertTrue(runtime.login(True))
                self.assertIn("WantedBy=hyprland-session.target", unit.read_text())
                self.assertFalse(runtime.login(False))
                self.assertFalse(link.is_symlink())
                self.assertTrue(unit.is_file())
                self.assertTrue(runtime.login(True))
                unit.unlink()
                self.assertFalse(runtime.login())

    def test_ignored_registration_is_reported(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,
                XDG_CONFIG_HOME=folder, HYPRLAND_INSTANCE_SIGNATURE="test"), \
                patch.object(runtime.sys, "platform", "linux"), patch.object(runtime, "systemctl"):
            with self.assertRaisesRegex(OSError, "did not save"):
                runtime.login(True)
            self.assertFalse(runtime.login())

    def test_windows_pending_change_is_verified(self):
        reg = Mock()
        reg.CreateKeyEx.return_value = nullcontext()
        reg.OpenKey.return_value = nullcontext()
        reg.QueryValueEx.return_value = ('"C:\\Triton.exe"', reg.REG_SZ)
        with patch.dict("sys.modules", winreg=reg), patch.object(runtime.sys, "platform", "win32"):
            with self.assertRaisesRegex(OSError, "did not save"):
                runtime.login(False)
            reg.DeleteValue.assert_called_once()
            reg.QueryValueEx.assert_called_once()

    def test_windows(self):
        reg = Mock()
        reg.CreateKeyEx.return_value = reg.OpenKey.return_value = tempfile.TemporaryDirectory()
        with patch.dict("sys.modules",winreg=reg), patch.object(runtime,"launch_command",return_value=[r"C:\Program Files\Triton.exe"]):
            runtime.windows_login(True)
            self.assertEqual(reg.SetValueEx.call_args.args[-1],r'"C:\Program Files\Triton.exe"')
            reg.CreateKeyEx.return_value = tempfile.TemporaryDirectory()
            runtime.windows_login(False)
            self.assertEqual(reg.DeleteValue.call_args.args[-1], runtime.RUN_NAME)

    def test_special_workspace_without_numeric_id(self):
        monitors = [{"name": "DP-3", "focused": True}, {"name": "DP-4"}]
        special = {"type": "special", "name": "special:magic", "monitor": "DP-4"}
        self.assertEqual(target_output(monitors, [special], 2), "DP-3")
        self.assertEqual(target_output(monitors, [special, {"id": 2, "monitor": "DP-4"}], 2), "DP-4")

    def test_hypr_sequence(self):
        send=Mock(return_value=True)
        job=sequence(PICKUP,send)
        monitor={"name":"DP-3","focused":True,"dpmsStatus":True}
        active={"address":"0x11","class":"steam","mapped":True,"fullscreen":2,
                "workspace":{"id":2}}
        self.assertEqual(next(job),("-j","monitors"))
        self.assertEqual(job.send([monitor]),("-j","workspaces"))
        self.assertIn('monitor="DP-3"',job.send([{"id":2,"monitor":"DP-3"}])[1])
        self.assertEqual(job.send(None),700)
        self.assertEqual(job.send(None),("-j","monitors"))
        self.assertEqual(job.send([monitor]),("-j","locked"))
        self.assertEqual(job.send({"locked":True}),750)
        send.assert_not_called()
        self.assertEqual(job.send(None),("-j","locked"))
        self.assertIn("focus",job.send({"locked":False})[1])
        self.assertIn("workspace=2",job.send(None)[1])
        self.assertEqual(job.send(None),("-j","locked"))
        self.assertEqual(job.send({"locked":False}),750)
        send.assert_called_once_with(Action("steam"),PICKUP.trigger)
        self.assertEqual(job.send(None),("-j","locked"))
        self.assertEqual(job.send({"locked":False}),("-j","clients"))
        desktop = dict(active, title="Steam", fullscreen=0)
        for clients in ([], [desktop]):
            self.assertEqual(job.send(clients), 750)
            self.assertEqual(job.send(None), ("-j", "locked"))
            self.assertEqual(job.send({"locked": False}), ("-j", "clients"))
        send.assert_called_once_with(Action("steam"), PICKUP.trigger)
        self.assertEqual(job.send([active]),("-j","activewindow"))
        self.assertEqual(job.send(active),("-j","activeworkspace"))
        self.assertEqual(job.send({"id":2,"monitor":"DP-3"}),("-j","activewindow"))
        with self.assertRaises(StopIteration) as end:
            job.send(active)
        self.assertEqual(end.exception.value,"Sent")
        self.assertIsNone(steam_window([dict(active,hidden=True)]))
