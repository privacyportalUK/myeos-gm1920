#!/usr/bin/python3
"""Headless camera check: grab frames from each libcamera source through PipeWire
(the same path the camera app uses) and save one JPEG per camera.
usage: camtest.py OUTDIR [frames]"""
import os, sys, time
import gi
gi.require_version("Gst", "1.0"); gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gst, GLib, GdkPixbuf
import numpy as np

Gst.init(None)
out = sys.argv[1]; want = int(sys.argv[2]) if len(sys.argv) > 2 else 40
os.makedirs(out, exist_ok=True)
mon = Gst.DeviceMonitor(); mon.add_filter("Video/Source", None); mon.start()
devs = []
for d in mon.get_devices() or []:
    props = d.get_properties(); text = (props.to_string() if props else "") + " " + (d.get_display_name() or "")
    if "libcamera" in text:
        key = next((k for k in ("imx586", "s5k3m5", "imx481", "imx471") if k in text), "unknown")
        devs.append((key, d))
mon.stop()
print("cameras:", [k for k, _ in devs])

def sharp(g):
    f = g.astype(np.float32); f = f[: f.shape[0]//2*2, : f.shape[1]//2*2]
    f = (f[0::2,0::2]+f[0::2,1::2]+f[1::2,0::2]+f[1::2,1::2])/4
    gx = np.diff(f, axis=1); gy = np.diff(f, axis=0)
    return float((gx*gx).mean()+(gy*gy).mean()) / ((float(f.mean())+16)**2) * 1000

for key, dev in devs:
    p = Gst.Pipeline(); src = dev.create_element("src")
    conv = Gst.ElementFactory.make("videoconvert"); caps = Gst.ElementFactory.make("capsfilter")
    caps.set_property("caps", Gst.Caps.from_string("video/x-raw,format=RGB"))
    sink = Gst.ElementFactory.make("appsink"); sink.set_property("max-buffers", 2); sink.set_property("drop", True); sink.set_property("sync", False)
    for e in (src, conv, caps, sink): p.add(e)
    src.link(conv); conv.link(caps); caps.link(sink)
    t0 = time.time(); p.set_state(Gst.State.PLAYING)
    n = 0; last = None; first_t = None; err = None
    bus = p.get_bus()
    while n < want and time.time() - t0 < 25:
        s = sink.emit("try-pull-sample", 500 * Gst.MSECOND)
        m = bus.pop_filtered(Gst.MessageType.ERROR)
        if m: err = m.parse_error()[0].message; break
        if s is None: continue
        n += 1; last = s
        if first_t is None: first_t = time.time()
    dt = time.time() - (first_t or t0)
    if last is None:
        print(f"{key}: NO FRAMES in {time.time()-t0:.1f}s", "error: " + err if err else ""); p.set_state(Gst.State.NULL); continue
    st = last.get_caps().get_structure(0); w, h = st.get_value("width"), st.get_value("height")
    buf = last.get_buffer(); ok, info = buf.map(Gst.MapFlags.READ)
    stride = len(info.data) // h
    a = np.frombuffer(info.data, np.uint8, h*stride).reshape(h, stride)[:, :w*3].reshape(h, w, 3).copy(); buf.unmap(info)
    p.set_state(Gst.State.NULL)
    g = a.mean(axis=2)
    print(f"{key}: {w}x{h}, {n} frames, {(n-1)/dt if dt>0 else 0:.1f} fps, first frame after {first_t-t0:.1f}s, "
          f"brightness mean {g.mean():.1f} (min {g.min():.0f} max {g.max():.0f}), R/G/B means {a[...,0].mean():.0f}/{a[...,1].mean():.0f}/{a[...,2].mean():.0f}, sharpness {sharp(g[h//3:2*h//3, w//3:2*w//3]):.3f}")
    pix = GdkPixbuf.Pixbuf.new_from_data(a.tobytes(), GdkPixbuf.Colorspace.RGB, False, 8, w, h, w*3)
    sc = pix.scale_simple(800, max(1, 800*h//w), GdkPixbuf.InterpType.BILINEAR) if w > 800 else pix
    sc.savev(os.path.join(out, key + ".jpg"), "jpeg", ["quality"], ["85"])
    time.sleep(1.0)
