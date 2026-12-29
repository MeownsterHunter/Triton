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

    def test_automation_label_opens_editor(self):
        self.assertEqual(self.w.rules.text(), "Automation")
        self.assertEqual(self.w.tray_rules.text(), "Automation…")
        self.w.tray_rules.trigger()
        self.assertTrue(self.a.editor.isVisible())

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
