# SPDX-License-Identifier: GPL-3.0-only
import os
import struct
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QQuaternion, QVector3D
import Triton as tr
from controller_view import ControllerView, Orientation, camera_distance, framing_points, pose, read_model
from triton_automation import Rule

ASSET = Path(__file__).resolve().parents[1] / "model/controller.glb"


class Geometry(unittest.TestCase):
    @unittest.skipUnless(ASSET.exists(), "Optional artwork removed")
    def test_asset(self):
        vertices, indices, groups = read_model(ASSET)
        self.assertEqual(len(groups), 24)
        self.assertEqual(len(vertices) % 24, 0)
        self.assertLess(max(memoryview(indices).cast("I")), len(vertices)//24)
        self.assertEqual(sum(n*4 for _, _, draws in groups for _, _, n, _ in draws), len(indices))
        self.assertTrue({"Shell", "L2", "R2", "Stick L", "Stick R", "Trackpad L", "Trackpad R"}
                        <= {name for name, _, _ in groups})

        points = framing_points(vertices)
        for roll in range(0, 360, 15):
            q = QQuaternion.fromEulerAngles(-55, roll, 0)
            distance = camera_distance(q, points)
            for point in points:
                p = q.rotatedVector(point)
                self.assertLess(abs(p.y()), (distance - p.z()) * .172)

    @unittest.skipUnless(ASSET.exists(), "Optional artwork removed")
    def test_shoulder_edges_belong_to_moving_parts(self):
        # CAD points along the bumper wrap and trigger underside used to
        # stay on the chassis when the rest of the part moved.
        vertices, indices, groups = read_model(ASSET)
        faces = memoryview(indices).cast("I")
        landmarks = {
            "1": [(.595, .4795, -.1658), (.5933, .4687, -.1071)],
            "2": [(.4206, .4277, -.3645), (.434, .38289, -.35667), (.599, .3989, -.3016)],
        }
        for name, _, draws in groups:
            if name not in ("L1", "R1", "L2", "R2"):
                continue
            ids = {i for _, _, count, offset in draws for i in faces[offset//4:offset//4 + count]}
            points = []
            for i in ids:
                x, z, back = struct.unpack_from("<3f", vertices, i*24)
                points.append(QVector3D(abs(x), -back, z)*10)
            for landmark in landmarks[name[1]]:
                target = QVector3D(*landmark)
                self.assertTrue(any((p - target).length() < .001 for p in points), name)

    def test_portrait_window_keeps_grips_in_frame(self):
        point = QVector3D(.8, .4, .15)
        distance = camera_distance(QQuaternion(), [point], .65)
        self.assertLess(point.x(), (distance - point.z()) * .172 * .65)

    def test_trigger_tips_move_inward_independently(self):
        for side, name in enumerate(("L2", "R2")):
            x = .47 if side else -.47
            pivot = QVector3D(x, .43, -.21)
            tip = QVector3D(x, .473, -.434)
            positions = []
            for pull in (0, 16384, 32767):
                axes = [0, 0]
                axes[side] = pull
                transform, _, _ = pose(name, pivot, 0, axes)
                self.assertLess((transform.map(pivot) - pivot).length(), 1e-6)
                positions.append(transform.map(tip).y())
                self.assertTrue(pose(name, pivot, 0, axes[::-1])[0].isIdentity())
            self.assertGreater(positions[0], positions[1])
            self.assertGreater(positions[1], positions[2])

    def test_independent_controls(self):
        axes = (32767, 0, 25000, 4000, 0, 0, 0, 0, 6500, 0, 0, 0)
        def part(name, x):
            return pose(name, QVector3D(x, 0, 0), 1 | (1 << 25) | (1 << 28), axes)
        self.assertGreater(part("A", .4)[1], 0)
        self.assertFalse(part("B", .4)[1])
        self.assertTrue(part("Grip R", .6)[1])
        self.assertFalse(part("Grip L", -.6)[1])
        self.assertTrue(part("L2", -.4)[1])
        self.assertFalse(part("R2", .4)[1])
        self.assertGreater(part("Trackpad L", -.3)[2].z(), 0)
        self.assertTrue(part("Trackpad R", .3)[2].isNull())
        self.assertFalse(part("Stick L", -.23)[0].isIdentity())
        self.assertTrue(part("Stick R", .23)[0].isIdentity())

    def test_tracking_initializes_during_rotation(self):
        state = Orientation()
        for i in range(80):
            state.ingest(tr.Sample(i*.004, i, 0, (), i*4000, (0, 0, 16384, 0, 0, 246)))
        self.assertIsNotNone(state.up)
        self.assertFalse(state.rotation.isIdentity())

    def test_orientation_stale_frames(self):
        state = Orientation()
        def move(t, tick):
            state.ingest(tr.Sample(t, 0, 0, (), tick, (0, 0, 16384, 1638, 0, 0)))
        move(1, 0)
        move(1.01, 10000)
        before = state.rotation
        self.assertAlmostEqual(before.toEulerAngles().x(), 1, places=2)
        move(1.02, 10000)
        self.assertEqual(before, state.rotation)
        move(2.02, 20000)
        self.assertTrue(state.rotation.isIdentity())

    def test_sensor_clock_wrap_and_batched_axes(self):
        for unit, wrap in ((1, 2**32), (32, 2**16)):
            for axis in range(3):
                state = Orientation()
                gyro = [0, 0, 0]
                gyro[axis] = 1638
                for i in range(26):
                    tick = (wrap - 250 + i * (4000 // unit)) % wrap
                    state.ingest(tr.Sample(1, i, 0, (), tick, (0, 0, 16384, *gyro), unit))
                direction, angle = state.rotation.getAxisAndAngle()
                self.assertAlmostEqual(angle, 10, delta=.01)
                self.assertGreater(direction.toTuple()[axis], .999)

    def test_gravity_corrects_tilt_without_erasing_yaw(self):
        state = Orientation()
        def rest(i):
            state.ingest(tr.Sample(i*.004, i, 0, (), i*4000, (0, 0, 16384, 0, 0, 0)))
        rest(0)
        state.rotation = QQuaternion.fromEulerAngles(15, 0, 20)
        for i in range(1, 751):
            rest(i)
        self.assertLess(abs(state.rotation.toEulerAngles().x()), 2)
        self.assertAlmostEqual(state.rotation.toEulerAngles().z(), 20, delta=.1)

    def test_return_to_app_rebases_without_changing_zoom(self):
        view = Mock(orient=Orientation(), zoom=1.4, state=None)
        view.reset.side_effect = lambda **kw: ControllerView.reset(view, **kw)
        view.orient.rotation = QQuaternion.fromEulerAngles(12, 30, 18)
        w = Mock(model=view, held=None, motion_channel=None)
        w.popout_active.return_value = False
        tr.Monitor.focus_changed(w, tr.Qt.ApplicationState.ApplicationInactive)
        view.reset.assert_not_called()
        tr.Monitor.focus_changed(w, tr.Qt.ApplicationState.ApplicationActive)
        self.assertTrue(view.orient.rotation.isIdentity())
        self.assertEqual(view.zoom, 1.4)
        self.assertAlmostEqual(view.orbit.rotatedVector(QVector3D(1, 0, 0)).y(), 0.)
        self.assertGreater(view.orbit.rotatedVector(QVector3D(0, 0, 1)).y(), .7)
        view.reset()
        self.assertEqual(view.zoom, 1.)


class Desktop(unittest.TestCase):
    def test_popout_tracks_without_background_history(self):
        self.app = tr.QApplication.instance() or tr.QApplication([])
        with patch.object(tr.Receiver, "scan"), patch.object(tr, "QSettings") as settings:
            settings.return_value.value.side_effect = lambda k, v, **kw: v
            w = tr.Monitor()
            self.addCleanup(w.shutdown)
            ch = tr.Channel("USB-C")
            w.popout = Mock(orient=Orientation())
            w.popout.isMinimized.return_value = False
            w.popout.isVisible.return_value = True
            w.capture(ch)
            w.track_motion(ch)
            self.assertIsNone(ch.trace)
            self.assertIs(ch.orientation, w.popout.orient)
            w.popout.isVisible.return_value = False
            w.track_motion(ch)
            self.assertIsNone(ch.orientation)
            self.assertIsNone(w.motion_channel)

    def test_wake_is_opt_in(self):
        self.app = tr.QApplication.instance() or tr.QApplication([])
        with patch.object(tr.Receiver, "scan"), patch.object(tr, "QSettings") as settings:
            settings.return_value.value.side_effect = lambda k, v, **kw: v
            w = tr.Monitor()
            self.addCleanup(w.close)
            a = w.automations
            a.set_permissions({"Steam", "Display"})
            with patch.object(a, "wake_display", return_value=True) as wake, \
                    patch("automation_ui.QDesktopServices.openUrl", return_value=True) as steam:
                self.assertTrue(a.perform(Rule("pickup", "steam")))
                wake.assert_not_called()
                self.assertTrue(a.perform(Rule("pickup", "wake")))
                wake.assert_called_once()
                self.assertEqual(steam.call_count, 2)
