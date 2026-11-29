#!/usr/bin/python3
# MyeOS Camera: viewfinder, lens switching, contrast autofocus, pinch zoom, photos.
#
# Environment, all optional:
#   MYEOS_CAMERA_SIZE=WxH          picture size asked of the camera
#   MYEOS_CAMERA_DEBUG=1           log to stderr
#   MYEOS_CAMERA_KEEP_RUNNING=1    do not stop the camera when off screen
#
# The cameras come from PipeWire (libcamera underneath). libcamera's software
# pipeline has no autofocus, so this program runs its own: it measures the
# sharpness of a small greyscale copy of the picture and moves the lens motor
# through the kernel's focus control until that peaks.

import fcntl
import glob
import json
import os
import signal
import struct
import subprocess
import sys
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gst", "1.0")
gi.require_version("GstVideo", "1.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Graphene, Gst, GstVideo, Gtk  # noqa: E402

try:
    import numpy as np
except ImportError:  # autofocus needs it; the viewfinder does not
    np = None

APP_ID = "org.myeos.Camera"
VIDIOC_S_CTRL = 0xC008561C
VIDIOC_QUERYCTRL = 0xC0445624
V4L2_CID_FOCUS_ABSOLUTE = 0x009A090A
DEBUG = bool(os.environ.get("MYEOS_CAMERA_DEBUG"))
# Keep the camera running while the window is not on screen (for tests run
# over ssh with the phone locked). Normally it stops, to save the battery.
KEEP_RUNNING = bool(os.environ.get("MYEOS_CAMERA_KEEP_RUNNING"))

# Picture size asked of the camera, "WIDTHxHEIGHT" in the sensor's own
# (landscape) orientation. Both back cameras deliver every size up to
# 2048x1536 at 30 frames a second; photos are taken from this stream.
SIZE = os.environ.get("MYEOS_CAMERA_SIZE", "1600x1200")


def log(*a):
    if DEBUG:
        print("[camera]", *a, file=sys.stderr, flush=True)


# Per-sensor knowledge that the camera stack does not report.
#   lens:  name prefix of the focus motor's V4L2 sub-device, if it has one
#   label: what the lens button says
SENSORS = {
    "imx586": {"label": "1×", "lens": "ak7375", "order": 0},
    "s5k3m5": {"label": "3×", "lens": None, "order": 1},
    "imx481": {"label": "0.6×", "lens": None, "order": -1},
    "imx471": {"label": "Front", "lens": None, "order": 9},
}


class Lens:
    """The focus motor of one camera, through its V4L2 sub-device."""

    def __init__(self, prefix):
        self.fd = None
        self.max = 1023
        self.pos = None
        for d in sorted(glob.glob("/sys/class/video4linux/v4l-subdev*")):
            try:
                name = open(d + "/name").read()
            except OSError:
                continue
            if name.startswith(prefix):
                try:
                    # Holding it open keeps the motor powered
                    self.fd = os.open("/dev/" + os.path.basename(d), os.O_RDWR)
                    q = bytearray(struct.pack("II32siiiiI8x", V4L2_CID_FOCUS_ABSOLUTE, 0, b"", 0, 0, 0, 0, 0))
                    fcntl.ioctl(self.fd, VIDIOC_QUERYCTRL, q)
                    self.max = struct.unpack("II32siiiiI8x", q)[4] or self.max
                except OSError as e:
                    log("lens open failed", e)
                break

    @property
    def ok(self):
        return self.fd is not None

    def move(self, pos):
        pos = max(0, min(self.max, int(pos)))
        if self.fd is None or pos == self.pos:
            return
        try:
            fcntl.ioctl(self.fd, VIDIOC_S_CTRL, struct.pack("Ii", V4L2_CID_FOCUS_ABSOLUTE, pos))
            self.pos = pos
        except OSError as e:
            log("lens move failed", e)

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


class Tilt:
    """Which way up the phone is held, from the orientation sensor, so that a
    photo taken with the phone on its side is saved the right way up. (The
    screen itself may be locked to portrait; the photo should not care.)"""

    # Degrees clockwise to turn a portrait picture for each way of holding
    TURN = {"normal": 0, "left-up": 90, "bottom-up": 180, "right-up": 270}

    def __init__(self):
        self.proxy = None
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            self.proxy = Gio.DBusProxy.new_sync(bus, Gio.DBusProxyFlags.NONE, None, "net.hadess.SensorProxy",
                                                "/net/hadess/SensorProxy", "net.hadess.SensorProxy", None)
            # The value is only kept up to date for programs that claim it
            self.proxy.call_sync("ClaimAccelerometer", None, Gio.DBusCallFlags.NONE, 2000, None)
        except GLib.Error as e:
            log("no orientation sensor:", e.message)
            self.proxy = None

    def name(self):
        value = self.proxy.get_cached_property("AccelerometerOrientation") if self.proxy else None
        return value.get_string() if value is not None else "normal"

    def turn(self):
        return self.TURN.get(self.name(), 0)

    def close(self):
        if self.proxy:
            try:
                self.proxy.call_sync("ReleaseAccelerometer", None, Gio.DBusCallFlags.NONE, 2000, None)
            except GLib.Error:
                pass
            self.proxy = None


class Autofocus:
    """Contrast autofocus: coarse sweep, fine sweep, then watch for change."""

    COARSE = 96
    FINE = 24
    SETTLE = 3  # frames to let the lens and exposure settle after a move

    def __init__(self, lens, on_state):
        self.lens = lens
        self.on_state = on_state
        self.roi = (0.3, 0.3, 0.7, 0.7)
        self.state = "idle"
        self.plan = []
        self.scores = []
        self.skip = 0
        self.acc = []
        self.best = None
        self.locked = None
        self.drift = 0
        self.last = None  # most recent sharpness score
        self.sweeps = {}  # the scores of the last coarse and fine sweeps

    def start(self, roi=None):
        if not self.lens or not self.lens.ok or np is None:
            return
        if roi:
            self.roi = roi
        self.plan = list(range(0, self.lens.max + 1, self.COARSE))
        self.scores = []
        self.state = "coarse"
        self._goto(self.plan[0])
        self.on_state("focusing")

    def _goto(self, pos):
        self.lens.move(pos)
        self.skip = self.SETTLE
        self.acc = []

    def score(self, frame):
        h, w = frame.shape
        x0, y0, x1, y1 = self.roi
        f = frame[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)].astype(np.float32)
        if f.shape[0] < 16 or f.shape[1] < 16:
            return 0.0
        # Average 2x2 blocks first: sensor noise would otherwise count as detail
        f = f[: f.shape[0] // 2 * 2, : f.shape[1] // 2 * 2]
        f = (f[0::2, 0::2] + f[0::2, 1::2] + f[1::2, 0::2] + f[1::2, 1::2]) / 4
        gx = np.diff(f, axis=1)
        gy = np.diff(f, axis=0)
        # Squared gradients favour real edges over the remaining noise
        g = float((gx * gx).mean() + (gy * gy).mean())
        # Normalise by brightness so exposure changes do not look like focus changes
        m = float(f.mean()) + 16.0
        return g / (m * m) * 1000.0

    def feed(self, frame):
        if self.state == "idle":
            return
        s = self.last = self.score(frame)
        if self.skip > 0:
            self.skip -= 1
            return
        if self.state in ("coarse", "fine"):
            self.acc.append(s)
            if len(self.acc) < 2:
                return
            self.scores.append((sum(self.acc) / len(self.acc), self.lens.pos))
            self.plan.pop(0)
            if self.plan:
                self._goto(self.plan[0])
                return
            best = max(self.scores)
            self.sweeps[self.state] = [(round(a, 4), b) for a, b in self.scores]
            log(self.state, "scores", [(round(a, 3), b) for a, b in self.scores], "best", best)
            if self.state == "coarse":
                lo = max(0, best[1] - self.COARSE + self.FINE)
                hi = min(self.lens.max, best[1] + self.COARSE - self.FINE)
                self.plan = list(range(lo, hi + 1, self.FINE))
                self.scores = []
                self.state = "fine"
                self._goto(self.plan[0])
            else:
                self.best = best[1]
                self._goto(self.best)
                self.locked = None
                self.drift = 0
                self.state = "watch"
                self.on_state("focused")
        elif self.state == "watch":
            if self.locked is None:
                self.acc.append(s)
                if len(self.acc) >= 4:
                    self.locked = sum(self.acc) / len(self.acc)
                return
            # The scene changed a lot for a while: focus again
            if s < self.locked * 0.55 or s > self.locked * 1.8:
                self.drift += 1
            else:
                self.drift = max(0, self.drift - 1)
            if self.drift > 12:
                self.start()

    def stop(self):
        self.state = "idle"


class Viewfinder(Gtk.Widget):
    """Draws the whole camera picture upright, as wide as the widget, with
    digital zoom inside that frame. What is in the frame is what a photo holds."""

    def __init__(self):
        super().__init__()
        self.paintable = None
        self.zoom = 1.0
        # Degrees the sensor's picture is turned clockwise to be upright (set by
        # the window from the stream), and the sensor's own frame size. The video sink normally turns the
        # picture itself (it follows the orientation the camera reports), in
        # which case nothing is left to do here: see turn().
        self.rotation = 0
        self.sensor_size = None
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.mark = None  # (x, y, colour) focus marker in widget coordinates

    def set_paintable(self, p):
        self.paintable = p
        if p is not None:
            p.connect("invalidate-contents", lambda *_: self.queue_draw())
            p.connect("invalidate-size", lambda *_: self.queue_draw())
        self.queue_draw()

    def source_size(self):
        """Size of the picture as the sensor delivers it."""
        w, h = self.get_width(), self.get_height()
        if self.paintable is None:
            return w, h
        return self.paintable.get_intrinsic_width() or w, self.paintable.get_intrinsic_height() or h

    def turn(self):
        """Degrees still to turn the paintable when drawing it."""
        if self.rotation in (90, 270) and self.sensor_size and self.paintable is not None:
            pw, ph = self.source_size()
            sw, sh = self.sensor_size
            if (pw > ph) != (sw > sh):
                return 0  # already turned by the sink
        elif self.sensor_size is None:
            return 0  # not known yet: assume the sink does it, as it does here
        return self.rotation

    def frame_rect(self):
        """Where the picture area sits in the widget: x, y, w, h."""
        w, h = self.get_width(), self.get_height()
        pw, ph = self.source_size()
        if self.turn() in (90, 270):
            pw, ph = ph, pw
        s = min(w / pw, h / ph)
        # Nearer the top than the bottom: the controls are at the bottom
        return (w - pw * s) / 2, (h - ph * s) * 0.3, pw * s, ph * s

    def picture_rect(self):
        """Where the whole picture, zoomed, lands in widget coordinates."""
        fx, fy, fw, fh = self.frame_rect()
        z = self.zoom
        return fx + fw * (1 - z) / 2, fy + fh * (1 - z) / 2, fw * z, fh * z

    def to_picture(self, x, y):
        """Widget coordinates to 0..1 coordinates in the upright picture."""
        px, py, pw, ph = self.picture_rect()
        return min(1, max(0, (x - px) / pw)), min(1, max(0, (y - py) / ph))

    def to_sensor(self, u, v):
        """Upright-picture coordinates to the sensor's own 0..1 coordinates."""
        return {90: (v, 1 - u), 180: (1 - u, 1 - v), 270: (1 - v, u)}.get(self.rotation, (u, v))

    def visible_fraction(self):
        """The part of the upright picture in the frame: x0, y0, x1, y1 in 0..1."""
        fx, fy, fw, fh = self.frame_rect()
        x0, y0 = self.to_picture(fx, fy)
        x1, y1 = self.to_picture(fx + fw, fy + fh)
        return x0, y0, x1, y1

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        rect = Graphene.Rect().init(0, 0, w, h)
        snap.append_color(Gdk.RGBA(0, 0, 0, 1), rect)
        if self.paintable is None:
            return
        px, py, pw, ph = self.picture_rect()
        snap.push_clip(Graphene.Rect().init(*self.frame_rect()))
        snap.save()
        # Turn the sensor's picture about the centre of where it is shown
        turn = self.turn()
        snap.translate(Graphene.Point().init(px + pw / 2, py + ph / 2))
        snap.rotate(turn)
        sw, sh = (ph, pw) if turn in (90, 270) else (pw, ph)
        snap.translate(Graphene.Point().init(-sw / 2, -sh / 2))
        self.paintable.snapshot(snap, sw, sh)
        snap.restore()
        if self.mark:
            mx, my, colour = self.mark
            r = 46
            for dx, dy, ww, hh in ((-r, -r, 2 * r, 3), (-r, r - 3, 2 * r, 3), (-r, -r, 3, 2 * r), (r - 3, -r, 3, 2 * r)):
                snap.append_color(colour, Graphene.Rect().init(mx + dx, my + dy, ww, hh))
        snap.pop()


CSS = b"""
window.camera { background: black; }
.shutter { min-width: 76px; min-height: 76px; border-radius: 999px; background: white;
           border: 5px solid rgba(255,255,255,0.35); background-clip: padding-box; padding: 0; }
.shutter:active { background: #bbb; }
.lens { min-width: 52px; min-height: 52px; border-radius: 999px; color: white; font-weight: 700;
        background: rgba(40,40,40,0.72); padding: 0; }
.lens.current { background: rgba(245,245,245,0.92); color: black; }
.pill { color: white; background: rgba(30,30,30,0.72); border-radius: 999px; padding: 6px 14px; font-weight: 600; }
.thumb { min-width: 56px; min-height: 56px; border-radius: 12px; background: rgba(40,40,40,0.72); padding: 0; }
.round { min-width: 44px; min-height: 44px; border-radius: 999px; background: rgba(40,40,40,0.72); color: white; padding: 0; }
"""


class CameraWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Camera")
        self.add_css_class("camera")
        self.set_default_size(720, 1560)
        self.pipeline = None
        self.sink = None
        self.cameras = []
        self.current = None
        self.lens = None
        self.af = None
        self.zoom_start = 1.0
        self.last_photo = None
        self.size = SIZE  # falls back to the camera's own choice if refused
        self.paused = False  # stopped because the window is not on screen
        self.generation = 0  # counts start requests, so a stale one is dropped
        self.starting = False  # a start is waiting for the previous stream to end
        self.attempts = 0  # starts of the current camera without a picture yet
        self.waiting = False  # the "waiting for the camera" message is up
        self.seen = {}  # how often each kind of input arrived (for debug-state)
        self.tilt = Tilt()
        self.inhibit = 0
        self.frames = 0
        self.frames_since = time.monotonic()
        self.fps = 0.0

        self.view = Viewfinder()
        overlay = Gtk.Overlay()
        overlay.set_child(self.view)
        self.set_content(overlay)

        self.status = Gtk.Label(css_classes=["pill"], halign=Gtk.Align.CENTER, valign=Gtk.Align.START,
                                margin_top=56, visible=False)
        overlay.add_overlay(self.status)

        close = Gtk.Button(icon_name="window-close-symbolic", css_classes=["round"], halign=Gtk.Align.END,
                           valign=Gtk.Align.START, margin_top=48, margin_end=18)
        close.connect("clicked", lambda *_: self.close())
        overlay.add_overlay(close)

        bottom = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, valign=Gtk.Align.END,
                         margin_bottom=42)
        overlay.add_overlay(bottom)
        self.lens_box = Gtk.Box(spacing=14, halign=Gtk.Align.CENTER)
        bottom.append(self.lens_box)

        row = Gtk.CenterBox(margin_start=36, margin_end=36)
        bottom.append(row)
        self.thumb = Gtk.Button(css_classes=["thumb"], valign=Gtk.Align.CENTER)
        self.thumb.connect("clicked", self.open_last)
        row.set_start_widget(self.thumb)
        shutter = Gtk.Button(css_classes=["shutter"], valign=Gtk.Align.CENTER)
        shutter.connect("clicked", lambda *_: (self.note("shutter-button"), self.take_photo()))
        row.set_center_widget(shutter)
        self.zoom_label = Gtk.Label(label="1.0×", css_classes=["pill"], valign=Gtk.Align.CENTER)
        row.set_end_widget(self.zoom_label)

        pinch = Gtk.GestureZoom()
        pinch.connect("begin", self.on_pinch_begin)
        pinch.connect("scale-changed", self.on_pinch)
        self.view.add_controller(pinch)
        tap = Gtk.GestureClick()
        tap.connect("pressed", lambda *_: self.note("press"))
        tap.connect("released", self.on_tap)
        self.view.add_controller(tap)

        self.connect("close-request", self.on_close)
        # Not on screen (another app in front, phone locked): camera off
        self.connect("notify::suspended", self.on_suspended)
        GLib.idle_add(self.find_cameras)

    # ---- cameras
    def find_cameras(self):
        mon = Gst.DeviceMonitor()
        mon.add_filter("Video/Source", None)
        mon.start()
        found = []
        for dev in mon.get_devices() or []:
            props = dev.get_properties()
            text = (props.to_string() if props else "") + " " + (dev.get_display_name() or "")
            if "libcamera" not in text:
                continue
            key = next((k for k in SENSORS if k in text), None)
            log("device", dev.get_display_name(), key)
            if key and key not in [c["key"] for c in found]:
                try:
                    rotation = int(props.get_value("api.libcamera.rotation")) % 360
                except (TypeError, ValueError):
                    rotation = 0
                found.append({"key": key, "dev": dev, "rotation": rotation, **SENSORS[key]})
        mon.stop()
        self.cameras = sorted(found, key=lambda c: c["order"])
        for c in self.cameras:
            b = Gtk.Button(label=c["label"], css_classes=["lens"])
            b.connect("clicked", lambda _b, cam=c: (self.note("lens-button"), self.use_camera(cam)))
            c["button"] = b
            self.lens_box.append(b)
        self.lens_box.set_visible(len(self.cameras) > 1)
        if not self.cameras:
            self.say("No camera found", keep=True)
            return False
        main = next((c for c in self.cameras if c["order"] == 0), self.cameras[0])
        self.use_camera(main)
        return False

    def use_camera(self, cam):
        if self.current is cam and (self.pipeline or self.starting):
            return
        self.current = cam
        self.attempts = 0
        for c in self.cameras:
            (c["button"].add_css_class if c is cam else c["button"].remove_css_class)("current")
        self.set_zoom(1.0)
        self.restart(SIZE)

    def restart(self, size):
        """Stop whatever runs, then start the current camera.

        Stopping a stream can take a long time when the camera is not
        answering (half a minute and more was seen while another app held
        it), so it is done off the main loop; and the start waits for it,
        because two streams from one camera block each other."""
        self.generation += 1
        generation = self.generation
        self.starting = True
        self.stop(then=lambda: self.start(generation, size))

    def busy(self, cam):
        """Whether another program has a stream from this camera.

        PipeWire lets a second program join a running camera, but only in the
        format the first one chose; asking for another blocks for half a
        minute and then fails. The stock Camera app keeps the camera while it
        is merely open in the background, so this is common."""
        try:
            out = subprocess.run(["wpctl", "status"], capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            return False
        return ("< %s:" % cam["key"]) in out

    def start(self, generation, size):
        if generation != self.generation or self.current is None:
            return  # overtaken by a later request
        cam = self.current
        if self.busy(cam):
            if not self.waiting:
                log("camera in use by another program: waiting")
            self.waiting = True
            self.say("The camera is in use by another app", keep=True)
            GLib.timeout_add_seconds(2, lambda: (self.start(generation, size), False)[1])
            return
        self.starting = False
        self.size = size
        self.view.rotation = (360 - cam["rotation"]) % 360  # corrected from the stream once it runs
        self.view.sensor_size = None

        p = Gst.Pipeline()
        src = cam["dev"].create_element("src")
        fixed = Gst.ElementFactory.make("capsfilter")
        conv = Gst.ElementFactory.make("videoconvert")
        tee = Gst.ElementFactory.make("tee")
        q1 = Gst.ElementFactory.make("queue")
        sink = Gst.ElementFactory.make("gtk4paintablesink")
        if not (src and fixed and conv and tee and q1 and sink):
            self.say("Camera pipeline could not be built", keep=True)
            return
        if size:
            w, h = size.split("x")
            fixed.set_property("caps", Gst.Caps.from_string("video/x-raw,width=%d,height=%d" % (int(w), int(h))))
        for e in (src, fixed, conv, tee, q1, sink):
            p.add(e)
        src.link(fixed)
        fixed.link(conv)
        conv.link(tee)
        fixed.get_static_pad("src").connect("notify::caps", self.on_caps)
        tee.link(q1)
        q1.link(sink)

        # A small greyscale copy for the autofocus measurement
        q2 = Gst.ElementFactory.make("queue")
        q2.set_property("leaky", 2)
        q2.set_property("max-size-buffers", 1)
        scale = Gst.ElementFactory.make("videoscale")
        conv2 = Gst.ElementFactory.make("videoconvert")
        caps = Gst.ElementFactory.make("capsfilter")
        caps.set_property("caps", Gst.Caps.from_string("video/x-raw,format=GRAY8,width=480,height=360"))
        app = Gst.ElementFactory.make("appsink")
        app.set_property("emit-signals", True)
        app.set_property("max-buffers", 1)
        app.set_property("drop", True)
        app.set_property("sync", False)
        app.connect("new-sample", self.on_small_frame)
        for e in (q2, scale, conv2, caps, app):
            p.add(e)
        tee.link(q2)
        q2.link(scale)
        scale.link(conv2)
        conv2.link(caps)
        caps.link(app)

        self.view.set_paintable(sink.get_property("paintable"))
        bus = p.get_bus()
        bus.add_signal_watch()
        bus.connect("message::error", self.on_error)
        self.pipeline, self.sink = p, sink
        p.set_state(Gst.State.PLAYING)
        self.frames = 0
        self.frames_since = time.monotonic()
        self.attempts += 1
        GLib.timeout_add_seconds(5, self.check_started, p)
        if not self.inhibit:
            # The screen must not blank or lock in the middle of framing a shot
            self.inhibit = self.get_application().inhibit(self, Gtk.ApplicationInhibitFlags.IDLE, "Camera in use")

        self.lens = Lens(cam["lens"]) if cam["lens"] else None
        self.af = Autofocus(self.lens, self.on_af_state) if self.lens and self.lens.ok else None
        if self.af:
            GLib.timeout_add(900, lambda: (self.af and self.af.start(), False)[1])
        elif not cam["lens"] and not self.waiting:
            self.say("Fixed focus on this lens")

    def stop(self, then=None):
        """Stop the camera. then, if given, is called on the main loop once
        the stream is really down."""
        if self.af:
            self.af.stop()
            self.af = None
        p, self.pipeline, self.sink = self.pipeline, None, None
        if self.lens:
            self.lens.close()
            self.lens = None
        self.view.set_paintable(None)
        if self.inhibit:
            self.get_application().uninhibit(self.inhibit)
            self.inhibit = 0
        if p is None:
            if then:
                then()
            return
        p.get_bus().remove_signal_watch()

        def down(element):
            element.set_state(Gst.State.NULL)
            if then:
                GLib.idle_add(lambda: (then(), False)[1])

        p.call_async(down)

    def check_started(self, pipeline):
        if pipeline is not self.pipeline:
            return False
        if self.frames > 0:
            self.attempts = 0
            self.view.rotation = self.upright_turn()
            self.view.queue_draw()
            return False
        # No picture after five seconds. Seen on this phone when another app
        # (the stock Camera, even in the background) holds the camera. Say so
        # and keep trying: it starts as soon as the camera is free.
        log("no picture after 5 s (attempt %d): trying again" % self.attempts)
        self.waiting = True
        self.say("Waiting for the camera" if self.attempts < 2
                 else "The camera is busy or not answering\nClose other camera apps", keep=True)
        self.restart(SIZE)
        return False

    def got_picture(self):
        if self.waiting:
            self.waiting = False
            self.status.set_visible(False)
        return False

    def on_caps(self, pad, _spec):
        caps = pad.get_current_caps()
        if caps is None or caps.get_size() == 0:
            return
        st = caps.get_structure(0)
        size = (st.get_value("width"), st.get_value("height"))
        GLib.idle_add(lambda: (setattr(self.view, "sensor_size", size), self.view.queue_draw(), False)[2])

    def stream_turn(self):
        """Degrees clockwise the stream says its picture must be turned, from
        its orientation tag. This is what the video sink follows, so photos
        and tap-to-focus must follow the same thing. None if it does not say."""
        pad = self.sink.get_static_pad("sink") if self.sink else None
        i = 0
        while pad is not None:
            event = pad.get_sticky_event(Gst.EventType.TAG, i)
            if event is None:
                break
            ok, value = event.parse_tag().get_string("image-orientation")
            if ok and value.startswith("rotate-"):
                try:
                    return int(value.split("-")[1]) % 360
                except ValueError:
                    pass
            i += 1
        return None

    def upright_turn(self):
        turn = self.stream_turn()
        if turn is None:
            # PipeWire turns libcamera's mounting rotation into the opposite
            # clockwise turn (seen on this phone: rotation 90, picture turned 270)
            turn = (360 - self.current["rotation"]) % 360 if self.current else 0
        return turn

    def on_suspended(self, *_):
        if KEEP_RUNNING:
            return
        if self.props.suspended:
            if self.pipeline or self.starting:
                log("window not on screen: camera off")
                self.paused = True
                self.generation += 1  # drop a start that is still waiting
                self.starting = False
                self.stop()
        elif self.paused:
            log("window back on screen: camera on")
            self.paused = False
            self.attempts = 0
            self.restart(SIZE)

    def on_error(self, _bus, msg):
        err, dbg = msg.parse_error()
        log("error", err, dbg)
        if self.size:
            # The size asked for was refused this time: take what the camera
            # offers. The next start asks for the full size again.
            log("retrying without a fixed size")
            self.restart(None)
            return
        self.say("Camera error: %s" % err.message, keep=True)

    # ---- autofocus
    def on_small_frame(self, appsink):
        sample = appsink.emit("pull-sample")
        self.frames += 1
        if self.frames == 1:
            GLib.idle_add(self.got_picture)
        if sample is None or np is None or self.af is None:
            return Gst.FlowReturn.OK
        buf = sample.get_buffer()
        s = sample.get_caps().get_structure(0)
        w, h = s.get_value("width"), s.get_value("height")
        ok, info = buf.map(Gst.MapFlags.READ)
        if ok:
            try:
                stride = len(info.data) // h
                frame = np.frombuffer(info.data, np.uint8, h * stride).reshape(h, stride)[:, :w].copy()
            finally:
                buf.unmap(info)
            GLib.idle_add(self.feed_af, frame)
        return Gst.FlowReturn.OK

    def feed_af(self, frame):
        if self.af:
            self.af.feed(frame)
        return False

    def on_af_state(self, state):
        if self.view.mark:
            x, y, _c = self.view.mark
            colour = Gdk.RGBA(1, 0.8, 0.1, 1) if state == "focusing" else Gdk.RGBA(0.3, 0.95, 0.4, 1)
            self.view.mark = (x, y, colour)
            self.view.queue_draw()
            if state == "focused":
                GLib.timeout_add(900, self.clear_mark)

    def clear_mark(self):
        self.view.mark = None
        self.view.queue_draw()
        return False

    def note(self, what):
        self.seen[what] = self.seen.get(what, 0) + 1
        log("input:", what, self.seen[what])

    def on_pinch_begin(self, *_):
        self.note("pinch-begin")
        self.zoom_start = self.view.zoom

    def on_pinch(self, _gesture, scale):
        self.note("pinch")
        self.set_zoom(self.zoom_start * scale)

    def on_tap(self, _g, _n, x, y):
        fx, fy, fw, fh = self.view.frame_rect()
        self.note("tap")
        if not (fx <= x <= fx + fw and fy <= y <= fy + fh):
            self.note("tap-outside-picture")
            return
        if not self.af:
            self.note("tap-without-autofocus")
            return
        self.view.mark = (x, y, Gdk.RGBA(1, 0.8, 0.1, 1))
        self.view.queue_draw()
        self.af.start(self.focus_area(*self.view.to_picture(x, y)))

    def focus_area(self, u, v):
        """A square around a point of the upright picture, in the sensor's own
        coordinates (which is what the autofocus frames are in)."""
        r = 0.12 / self.view.zoom
        a = self.view.to_sensor(max(0, u - r), max(0, v - r))
        b = self.view.to_sensor(min(1, u + r), min(1, v + r))
        return min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])

    # ---- zoom
    def set_zoom(self, z):
        z = max(1.0, min(8.0, z))
        self.view.zoom = z
        self.view.queue_draw()
        base = {"1×": 1.0, "3×": 3.0, "0.6×": 0.6}.get(self.current["label"], 1.0) if self.current else 1.0
        self.zoom_label.set_label("%.1f×" % (z * base))

    # ---- photos
    def take_photo(self, *_):
        # The frame the sink showed last, as the camera delivered it. Taking
        # it from the stream rather than from the screen works whatever the
        # window is doing, and gives the sensor's orientation every time.
        sample = self.sink.get_property("last-sample") if self.sink else None
        if sample is None:
            self.say("No picture yet")
            return
        try:
            rgb = GstVideo.video_convert_sample(sample, Gst.Caps.from_string("video/x-raw,format=RGB"),
                                                5 * Gst.SECOND)
        except GLib.Error as e:
            log("photo conversion failed", e.message)
            self.say("Could not take the photo", keep=True)
            return
        st = rgb.get_caps().get_structure(0)
        w, h = st.get_value("width"), st.get_value("height")
        buf = rgb.get_buffer()
        ok, info = buf.map(Gst.MapFlags.READ)
        if not ok:
            self.say("Could not take the photo", keep=True)
            return
        try:
            pix = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(info.data), GdkPixbuf.Colorspace.RGB,
                                                  False, 8, w, h, len(info.data) // h)
        finally:
            buf.unmap(info)
        self.view.rotation = self.upright_turn()
        turn = {90: GdkPixbuf.PixbufRotation.CLOCKWISE, 180: GdkPixbuf.PixbufRotation.UPSIDEDOWN,
                270: GdkPixbuf.PixbufRotation.COUNTERCLOCKWISE}.get(self.view.rotation)
        if turn is not None:
            pix = pix.rotate_simple(turn)
        log("photo", pix.get_width(), "x", pix.get_height(), "turned", self.view.rotation)
        x0, y0, x1, y1 = self.view.visible_fraction()
        W, H = pix.get_width(), pix.get_height()
        cx, cy = int(x0 * W), int(y0 * H)
        cw, ch = max(16, int((x1 - x0) * W)), max(16, int((y1 - y0) * H))
        pix = pix.new_subpixbuf(cx, cy, min(cw, W - cx), min(ch, H - cy))
        # Phone held on its side or upside down: save the photo the right way up
        tilt = {90: GdkPixbuf.PixbufRotation.CLOCKWISE, 180: GdkPixbuf.PixbufRotation.UPSIDEDOWN,
                270: GdkPixbuf.PixbufRotation.COUNTERCLOCKWISE}.get(self.tilt.turn())
        if tilt is not None:
            pix = pix.rotate_simple(tilt)
        log("photo saved as", pix.get_width(), "x", pix.get_height(), "phone held", self.tilt.name())
        d = os.path.join(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
                         or os.path.expanduser("~/Pictures"), "Camera")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, time.strftime("IMG_%Y%m%d_%H%M%S.jpg"))
        try:
            pix.savev(path, "jpeg", ["quality"], ["93"])
        except GLib.Error as e:
            self.say("Could not save: %s" % e.message, keep=True)
            return
        self.last_photo = path
        small = pix.scale_simple(56, max(1, 56 * pix.get_height() // pix.get_width()), GdkPixbuf.InterpType.BILINEAR)
        self.thumb.set_child(Gtk.Picture.new_for_pixbuf(small))
        self.say("Saved")

    def open_last(self, *_):
        if self.last_photo:
            Gio.AppInfo.launch_default_for_uri(GLib.filename_to_uri(self.last_photo), None)

    # ---- driving the app without the screen (see CameraApp)
    def refocus(self):
        if self.af:
            self.af.start((0.3, 0.3, 0.7, 0.7))

    def use_lens(self, name):
        for c in self.cameras:
            if name in (c["key"], c["label"]):
                self.use_camera(c)
                return
        self.say("No such lens: %s" % name)

    def write_state(self, path):
        now = time.monotonic()
        fps = self.frames / max(0.001, now - self.frames_since)
        self.frames, self.frames_since = 0, now
        p = self.view.paintable
        af = self.af
        state = {
            "cameras": [{k: c[k] for k in ("key", "label", "rotation", "lens")} for c in self.cameras],
            "current": self.current["key"] if self.current else None,
            "running": self.pipeline is not None,
            "suspended": bool(self.props.suspended),
            "asked_size": self.size,
            "starting": self.starting,
            "attempts": self.attempts,
            "frame_size": [p.get_intrinsic_width(), p.get_intrinsic_height()] if p else None,
            "sensor_size": self.view.sensor_size,
            "turn_when_drawing": self.view.turn(),
            "orientation_tag": self.stream_turn(),
            "upright_turn": self.view.rotation,
            "mapped": self.get_mapped(),
            "window": [self.get_width(), self.get_height()],
            "fps": round(fps, 1),
            "zoom": self.view.zoom,
            "lens": {"ok": self.lens.ok, "pos": self.lens.pos, "max": self.lens.max} if self.lens else None,
            "autofocus": {"state": af.state, "best": af.best, "last_score": af.last, "locked": af.locked,
                          "roi": af.roi, "sweeps": af.sweeps} if af else None,
            "status": self.status.get_label() if self.status.get_visible() else None,
            "input_seen": self.seen,
            "phone_held": self.tilt.name(),
            "active": self.is_active(),
            "last_photo": self.last_photo,
        }
        with open(path, "w") as f:
            json.dump(state, f, indent=1)

    def write_picture(self, path):
        """What the window is drawing right now, as a PNG."""
        w, h = self.get_width(), self.get_height()
        snap = Gtk.Snapshot()
        Gtk.WidgetPaintable.new(self).snapshot(snap, w, h)
        node = snap.to_node()
        if node is None:
            # Nothing is drawn while the window is not on screen; the
            # viewfinder alone can still be drawn directly.
            log("window not being drawn; saving the viewfinder only")
            snap = Gtk.Snapshot()
            self.view.do_snapshot(snap)
            node = snap.to_node()
        if node is None:
            log("nothing to draw")
            return
        rect = Graphene.Rect().init(0, 0, w, h)
        self.get_native().get_renderer().render_texture(node, rect).save_to_png(path)
        log("picture saved", path)

    # ---- misc
    def say(self, text, keep=False):
        self.status.set_label(text)
        self.status.set_visible(True)
        self.said = getattr(self, "said", 0) + 1
        if not keep:
            # Hide it again, unless something else has been said meanwhile
            GLib.timeout_add(1600, lambda n=self.said: (n == self.said and self.status.set_visible(False), False)[1])

    def on_close(self, *_):
        self.stop()
        self.tilt.close()
        return False


class CameraApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)
        # Actions, so the app can be driven and inspected without the screen:
        #   gapplication action org.myeos.Camera lens "'s5k3m5'"
        #   gapplication action org.myeos.Camera debug-state "'/tmp/camera.json'"
        for name, kind, handler in (
            ("shutter", None, lambda w, _p: w.take_photo()),
            ("focus", None, lambda w, _p: w.refocus()),
            ("lens", "s", lambda w, p: w.use_lens(p.get_string())),
            ("zoom", "d", lambda w, p: w.set_zoom(p.get_double())),
            ("debug-state", "s", lambda w, p: w.write_state(p.get_string())),
            ("debug-picture", "s", lambda w, p: w.write_picture(p.get_string())),
        ):
            action = Gio.SimpleAction.new(name, GLib.VariantType.new(kind) if kind else None)
            action.connect("activate", self.on_action, handler)
            self.add_action(action)

    def on_action(self, _action, param, handler):
        win = self.get_active_window()
        if win:
            handler(win, param)

    def do_activate(self):
        win = self.get_active_window()
        if not win:
            Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
            prov = Gtk.CssProvider()
            prov.load_from_data(CSS)
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            win = CameraWindow(self)
        win.present()


def main():
    Gst.init(None)
    app = CameraApp()
    # Stop the camera properly when asked to end, not only when the window closes
    for sig in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, lambda: (app.quit(), False)[1])
    app.connect("shutdown", lambda a: [w.stop() for w in a.get_windows() if hasattr(w, "stop")])
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
