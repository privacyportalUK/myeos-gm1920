#!/usr/bin/python3
"""Frame rate each camera reaches at a given size, through PipeWire. usage: camsizes.py KEY WxH [WxH...]"""
import sys, time
import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst
Gst.init(None)
key = sys.argv[1]
mon = Gst.DeviceMonitor(); mon.add_filter("Video/Source", None); mon.start()
dev = next(d for d in mon.get_devices() if key in (d.get_properties().to_string() if d.get_properties() else ""))
mon.stop()
for size in sys.argv[2:]:
    w, h = map(int, size.split("x"))
    p = Gst.Pipeline(); src = dev.create_element("src"); caps = Gst.ElementFactory.make("capsfilter")
    caps.set_property("caps", Gst.Caps.from_string(f"video/x-raw,width={w},height={h}"))
    sink = Gst.ElementFactory.make("appsink"); sink.set_property("max-buffers", 2); sink.set_property("drop", True); sink.set_property("sync", False)
    for e in (src, caps, sink): p.add(e)
    src.link(caps); caps.link(sink)
    t0 = time.time(); p.set_state(Gst.State.PLAYING); n = 0; first = None; err = None; bus = p.get_bus()
    while time.time() - t0 < 14 and (first is None or time.time() - first < 6):
        s = sink.emit("try-pull-sample", 300 * Gst.MSECOND)
        m = bus.pop_filtered(Gst.MessageType.ERROR)
        if m: err = m.parse_error()[0].message; break
        if s is None: continue
        if first is None: first = time.time(); fmt = s.get_caps().get_structure(0).get_string("format")
        n += 1
    if first and n > 1:
        dt = time.time() - first
        print(f"{key} {size}: {(n-1)/dt:.1f} fps ({fmt}), first frame after {first-t0:.1f}s")
    else:
        print(f"{key} {size}: NO FRAMES", err or "")
    p.set_state(Gst.State.NULL); time.sleep(1.5)
