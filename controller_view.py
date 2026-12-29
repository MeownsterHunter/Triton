# SPDX-License-Identifier: GPL-3.0-only
"""Interactive controller artwork. Uses the interleaved layout of our bundled GLB."""
from i18n import tr
import ctypes
import json
from math import exp, hypot, radians, sin, cos, tan
from pathlib import Path
import struct

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QMatrix4x4, QQuaternion, QSurfaceFormat, QVector3D
from PySide6.QtOpenGL import QOpenGLBuffer, QOpenGLShader, QOpenGLShaderProgram, QOpenGLVertexArrayObject
from PySide6.QtOpenGLWidgets import QOpenGLWidget


VERTEX = """#version 330 core
layout(location=0) in vec3 pos;
layout(location=1) in vec3 normal;
uniform mat4 camera, transform;
out vec3 N, P, rest;
void main() {
    rest = vec3(pos.x, -pos.z, pos.y) * 10.0;
    P = (transform * vec4(rest,1)).xyz;
    N = mat3(transform) * vec3(normal.x, -normal.z, normal.y);
    gl_Position = camera * vec4(P,1);
}
"""
FRAGMENT = """#version 330 core
in vec3 N, P, rest;
out vec4 pixel;
uniform vec3 base, accent, contact;
uniform float roughness, intensity, eyeZ;
uniform bool grip;
float lobe(vec3 r, vec3 axis, float power) {
    return pow(max(0.,dot(r,normalize(axis))),power);
}
void main() {
    vec3 n=normalize(N), v=normalize(vec3(0,0,eyeZ)-P);
    vec3 r=reflect(-v,n);
    float edge=pow(1.-max(0.,dot(n,v)),3.);
    float light=.25+1.25*max(dot(n,normalize(vec3(-1,1,1.4))),0.);
    float key=exp(-2.4*dot(P.xy-vec2(-.34,.46),P.xy-vec2(-.34,.46)));
    float shade=clamp(.55+key+.15*P.y,.28,1.4);
    light*=shade;
    float shine=1.-roughness;
    float spec=lobe(r,vec3(-.76,.8,.8),14.+80.*shine)
             + .7*lobe(r,vec3(.8,-.1,.5),32.+80.*shine);
    vec3 color=base*light + vec3(.6,.78,1.)*(spec*.75*shine*shine+.07*edge);
    color+=vec3(.03,.52,.95)*(.2+edge)*lobe(r,vec3(-1,0,-.58),5.);
    color+=vec3(.85,.46,.24)*(.27+edge)*lobe(r,vec3(1,.2,-.53),9.);
    color+=vec3(.32,.57,.96)*lobe(r,vec3(.1,1,-.7),9.)*.4;
    color+=vec3(.022,.026,.035)*max(0.,n.y);
    vec2 stick=vec2(abs(rest.x)-.23,rest.y-.185);
    if(rest.z>-.11 && rest.y>-.08) {
        float shadow=distance(stick,vec2(.016,-.048));
        color*=1.-.59*(1.-smoothstep(.06,.17,shadow))*(1.-smoothstep(-.008,.003,rest.z));
    }
    float broad=lobe(r,vec3(-.7,-.3,1),14.);
    float box=lobe(r,vec3(.22,-.38,1),90.);
    color+=vec3(.62,.77,1.)*broad*shine*shine*(.06+.19*key);
    color+=vec3(.91,.93,1.)*box*.45*shine*shine;
    if(rest.z>.069 && length(stick)<.062) {
        float a=atan(stick.y,stick.x);
        color*=.53+.44*cos(2.*a+1.4);
        color+=.12*pow(max(cos(2.*a+1.4),0.),7.);
    }
    if (contact.z>0.) {
        float d=distance(rest.xy,contact.xy);
        float ring=1.-smoothstep(.002,.007,abs(d-contact.z));
        color+=accent*(ring+0.25*exp(-d*30.));
        color+=vec3(.93)*(1.-smoothstep(.009,.016,d));
    }
    // Fade both halves of the grip to zero where the upper shell ends.
    float glow = grip ? intensity * (1. - smoothstep(-.20,.05,rest.y)) : intensity;
    if(base.r < .8) color+=accent*glow*(.42+light*.11+.8*edge);
    pixel=vec4(pow(max(color,vec3(0)),vec3(.455)),1.);
}
"""


def read_model(path):
    raw = Path(path).read_bytes()
    magic, version, size, length, kind = struct.unpack_from("<4sIIII", raw)
    if (magic, version, size, kind) != (b"glTF", 2, len(raw), 0x4E4F534A):
        raise ValueError(tr("Invalid controller artwork"))
    gltf = json.loads(raw[20:20 + length])
    data = raw[28 + length:]
    vertices, indices = gltf["bufferViews"]
    split = indices["byteOffset"]
    if vertices["byteStride"] != 24 or split % 24 or split + indices["byteLength"] != len(data):
        raise ValueError(tr("Unexpected geometry layout"))
    groups = []
    for mesh in gltf["meshes"]:
        x, y, z = mesh["extras"]["pivot"]
        draws = []
        for primitive in mesh["primitives"]:
            acc = gltf["accessors"][primitive["indices"]]
            material = gltf["materials"][primitive["material"]]
            pbr = material["pbrMetallicRoughness"]
            if acc["componentType"] != 5125 or acc["byteOffset"] + acc["count"] * 4 > len(data) - split:
                raise ValueError(tr("Invalid mesh range"))
            draws.append((QVector3D(*pbr["baseColorFactor"][:3]), pbr["roughnessFactor"],
                          acc["count"], acc["byteOffset"]))
        groups.append((mesh["name"], QVector3D(x, -z, y) * 10, draws))
    return data[:split], data[split:], groups


BITS = {"A": 0, "B": 1, "X": 2, "Y": 3, "Quick access": 4, "Menu": 6,
        "R4": 7, "R5": 8, "R1": 9, "View": 14, "Home": 16,
        "L4": 17, "L5": 18, "L1": 19, "Grip L": 29, "Grip R": 28}


def pose(name, pivot, keys, axes):
    """Return local rigid transform, highlight amount and optional pad contact."""
    m = QMatrix4x4()
    amount = 0.
    mark = QVector3D()
    left = pivot.x() < 0
    i = 0 if left else 1
    m.translate(pivot)
    if name in BITS:
        if keys & (1 << BITS[name]):
            amount = .8
            if name.startswith("Grip"):
                amount = .38
            elif name in ("L1", "R1"):
                m.translate(0, -.007, 0)
            elif name in ("L4", "R4", "L5", "R5"):
                m.translate(-.005 if left else .005, 0, .005)
            else:
                m.translate(0, 0, -.006)
    elif name.startswith("Stick"):
        x, y = axes[2 + 2*i:4 + 2*i]
        m.rotate(-y / 2048., 1, 0, 0)
        m.rotate(x / 2048., 0, 1, 0)
        if keys & (1 << (15, 5)[i]):
            m.translate(0, 0, -.009)
            amount = .85
        elif keys & (1 << (24, 20)[i]):
            amount = .25
    elif name in ("L2", "R2"):
        amount = max(0., axes[i] / 32767.)
        m.rotate(-12 * amount, 1, 0, 0)
    elif name == "D-pad":
        x = ((keys >> 11) & 1) - ((keys >> 12) & 1)
        y = ((keys >> 13) & 1) - ((keys >> 10) & 1)
        m.rotate(-5*y, 1, 0, 0)
        m.rotate(5*x, 0, 1, 0)
        amount = .55 if x or y else 0.
    elif name.startswith("Trackpad"):
        if keys & (1 << (25, 21)[i]):
            x, y, pressure = axes[6+3*i:9+3*i]
            a = radians(-9 if left else 9)
            u, v = x * .155 / 32768, y * .15 / 32768
            mark = QVector3D(pivot.x()+u*cos(a)-v*sin(a), pivot.y()+u*sin(a)+v*cos(a),
                             .025+.05*min(pressure/32767., 1.)**.5)
        if keys & (1 << (26, 22)[i]):
            m.translate(0, 0, -.003)
            amount = .38
    m.translate(-pivot)
    return m, amount, mark


class Orientation:
    """Body axes match the shader's rest pose: right, forward, face up."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.rotation = QQuaternion()
        self.previous = self.up = None

    def ingest(self, sample):
        prior = self.previous
        if prior and prior.tick_us == sample.tick_us and prior.tick == sample.tick:
            return
        self.previous = sample
        dt = 0.
        if prior and prior.tick_us != sample.tick_us:
            self.reset()
            self.previous = sample
        elif prior:
            # HID reads can arrive in bursts. Use the wrapping IMU clock.
            modulus = 65536 if sample.tick_us == 32 else 1 << 32
            dt = ((sample.tick - prior.tick) % modulus) * sample.tick_us / 1e6
            if dt >= .1 or sample.time - prior.time > .25:
                self.reset()
                self.previous = sample
                dt = 0.

        x, y, z = sample.motion[3:]
        rate = hypot(x, y, z) * (2000 / 32768)
        if dt and rate > .5:
            step = QQuaternion.fromAxisAndAngle(QVector3D(x, y, z).normalized(), rate * dt)
            self.rotation = (self.rotation * step).normalized()

        # Gravity constrains tilt, never heading. Reject impacts and give
        # stationary sensor noise a dead band so the idle view stays still.
        gravity = QVector3D(*sample.motion[:3])
        if .9 * 16384 < gravity.length() < 1.1 * 16384 and (self.up is None or rate < 8):
            up = self.rotation.rotatedVector(gravity.normalized())
            if self.up is None:
                self.up = up
            elif (self.up - up).lengthSquared() > .0007:
                correction = QQuaternion.rotationTo(up, self.up)
                blend = QQuaternion.slerp(QQuaternion(), correction, 1 - exp(-dt / .55))
                self.rotation = (blend * self.rotation).normalized()


def framing_points(vertices):
    # Approximate the silhouette with support points from the bundled mesh.
    # Sample once on load, then project only the extreme points at draw time.
    points = []
    for offset in range(0, len(vertices), 128 * 24):
        x, z, back = struct.unpack_from("<3f", vertices, offset)
        points.append(QVector3D(10*x, .012 - 10*back, .225 + 10*z))
    extremes = set()
    for x in (-1, 0, 1):
        for y in (-1, 0, 1):
            for z in (-1, 0, 1):
                direction = QVector3D(x, y, z)
                if not direction.isNull():
                    furthest = max(points, key=lambda p: QVector3D.dotProduct(p, direction))
                    extremes.add(furthest.toTuple())
    return [QVector3D(*xyz) for xyz in extremes]


def camera_distance(rotation, points, aspect=1.8):
    # Fit the vertical field of view before applying the user's zoom.
    slope = 1 / tan(radians(9.75)) / .91
    distance = 4.
    for point in points:
        p = rotation.rotatedVector(point)
        distance = max(distance, p.z() + max(abs(p.y()), abs(p.x()) / aspect) * slope)
    return distance


class ControllerView(QOpenGLWidget):
    failed = Signal(str)
    visibility_changed = Signal()

    def __init__(self, parent, path):
        super().__init__(parent)
        fmt = QSurfaceFormat()
        fmt.setVersion(3, 3)
        fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        fmt.setDepthBufferSize(24)
        fmt.setSamples(4)
        self.setFormat(fmt)
        self.setUpdateBehavior(QOpenGLWidget.UpdateBehavior.PartialUpdate)
        self.path = path
        self.ready = False
        self.state = self.anchor = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.retranslate()
        self.orient = Orientation()
        self.reset()

    def retranslate(self):
        self.setToolTip(tr("Drag to rotate · Wheel to zoom · Double-click to recenter"))

    def reset(self, *, keep_zoom=False):
        self.orient.reset()
        # Look down at a level controller from the player's side.
        self.orbit = QQuaternion.fromEulerAngles(-55, 0, 0)
        if not keep_zoom:
            self.zoom = 1.
        if self.state:
            self.state = (*self.state[:3], self.orient.rotation)
        self.update()

    def initializeGL(self):
        try:
            vertices, indices, self.groups = read_model(self.path)
            self.bounds = framing_points(vertices)
            self.gl = self.context().functions()
            # PySide rejects the zero index-buffer offset in glDrawElements.
            proc = self.context().getProcAddress(b"glDrawElements")
            if not proc:
                raise RuntimeError(tr("Indexed drawing unavailable"))
            signature = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
            self.draw = signature(None, ctypes.c_uint, ctypes.c_int, ctypes.c_uint, ctypes.c_void_p)(int(proc))
            self.program = QOpenGLShaderProgram(self)
            for kind, code in [(QOpenGLShader.ShaderTypeBit.Vertex, VERTEX),
                               (QOpenGLShader.ShaderTypeBit.Fragment, FRAGMENT)]:
                if not self.program.addShaderFromSourceCode(kind, code):
                    raise RuntimeError(self.program.log())
            if not self.program.link() or not self.program.bind():
                raise RuntimeError(self.program.log())
            self.loc = {k: self.program.uniformLocation(k) for k in ("camera","transform","intensity","contact","roughness","accent","base","eyeZ","grip")}
            self.vao = QOpenGLVertexArrayObject(self)
            if not self.vao.create():
                raise RuntimeError(tr("Vertex arrays unavailable"))
            self.vao.bind()
            self.buffers = []
            for kind, data in [(QOpenGLBuffer.Type.VertexBuffer, vertices),
                               (QOpenGLBuffer.Type.IndexBuffer, indices)]:
                buf = QOpenGLBuffer(kind)
                if not buf.create() or not buf.bind():
                    raise RuntimeError(tr("GPU buffer unavailable"))
                buf.allocate(data, len(data))
                self.buffers.append(buf)
            for i in (0, 1):
                self.program.enableAttributeArray(i)
                self.program.setAttributeBuffer(i, 0x1406, 12*i, 3, 24)
            self.vao.release()
            self.program.release()
            self.ready = True
            self.context().aboutToBeDestroyed.connect(self.cleanup)
        except (RuntimeError, TypeError, AttributeError, OSError, ValueError, KeyError, struct.error) as exc:
            self.failed.emit(str(exc))

    def cleanup(self):
        if self.ready:
            self.makeCurrent()
            self.ready = False
            self.vao.destroy()
            for buf in self.buffers:
                buf.destroy()
            self.program.removeAllShaders()
            self.doneCurrent()

    def sync(self, sample, keys, theme):
        # Keep sub-pixel stick jitter from waking the GPU on every idle sample.
        axes = tuple(round(value / 128) * 128 for value in sample.analog)
        new = (keys, axes, theme, self.orient.rotation)
        if new != self.state:
            self.state = new
            self.update()

    def paintGL(self):
        if not self.ready or not self.state:
            return
        keys, axes, theme, rotation = self.state
        gl = self.gl
        gl.glClearColor(*QColor(theme.panel).getRgbF())
        gl.glEnable(0x0B71)
        gl.glClear(0x4100)
        camera = QMatrix4x4()
        aspect = max(self.width(), 1) / max(self.height(), 1)
        camera.perspective(19.5/self.zoom, aspect, .1, 100.)
        attitude = self.orbit * rotation
        distance = camera_distance(attitude, self.bounds, aspect)
        camera.translate(0, 0, -distance)
        view = QMatrix4x4()
        view.rotate(attitude)
        view.translate(0, .012, .225)
        self.vao.bind()
        p = self.program
        p.bind()
        p.setUniformValue(self.loc["camera"], camera)
        gl.glUniform1f(self.loc["eyeZ"], distance)
        for name, pivot, draws in self.groups:
            local, amount, mark = pose(name, pivot, keys, axes)
            accent = QColor(theme.pad_left if pivot.x() < 0 else theme.pad_right)
            p.setUniformValue(self.loc["transform"], view * local)
            p.setUniformValue(self.loc["accent"], QVector3D(*(v**2.2 for v in accent.getRgbF()[:3])))
            gl.glUniform1i(self.loc["grip"], int(name.startswith("Grip ")))
            gl.glUniform1f(self.loc["intensity"], float(amount))
            p.setUniformValue(self.loc["contact"], mark)
            for base, rough, count, offset in draws:
                p.setUniformValue(self.loc["base"], base)
                gl.glUniform1f(self.loc["roughness"], rough)
                self.draw(4, count, 0x1405, offset)
        self.vao.release()
        p.release()

    def showEvent(self, event):
        super().showEvent(event)
        self.visibility_changed.emit()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.visibility_changed.emit()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.anchor = event.position()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.anchor is not None:
            delta = event.position() - self.anchor
            self.anchor = event.position()
            turn = QQuaternion.fromEulerAngles(delta.y()*.4, delta.x()*.4, 0)
            self.orbit = (turn * self.orbit).normalized()
            self.update()

    def mouseReleaseEvent(self, event):
        self.anchor = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.reset()

    def wheelEvent(self, event):
        self.zoom = min(2., max(.62, self.zoom*1.12**(event.angleDelta().y()/120)))
        self.update()
