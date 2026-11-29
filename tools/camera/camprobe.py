#!/usr/bin/python3
"""What each camera offers: properties, sizes, and the focus motor's control range."""
import fcntl, glob, os, struct, sys
import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst
Gst.init(None)
mon = Gst.DeviceMonitor(); mon.add_filter("Video/Source", None); mon.start()
for d in mon.get_devices() or []:
    props = d.get_properties(); text = props.to_string() if props else ""
    if "libcamera" not in text: continue
    print("==", d.get_display_name())
    for i in range(props.n_fields()):
        n = props.nth_field_name(i)
        if any(k in n for k in ("libcamera", "rotation", "location", "node.name", "node.description", "object.serial", "device.product")):
            print("   ", n, "=", props.get_value(n))
    caps = d.get_caps(); sizes = {}
    for i in range(caps.get_size()):
        s = caps.get_structure(i)
        key = (s.get_name(), s.get_string("format"))
        w = s.get_value("width"); h = s.get_value("height")
        sizes.setdefault(key, []).append(f"{w}x{h}" if isinstance(w, int) else s.to_string()[:120])
    for k, v in sizes.items(): print("   ", k, sorted(set(v), key=lambda x: (len(x), x))[:40])
mon.stop()

print("== sub-devices")
VIDIOC_QUERYCTRL = 0xC0445624; VIDIOC_G_CTRL = 0xC008561B; FOCUS = 0x009A090A
for d in sorted(glob.glob("/sys/class/video4linux/v4l-subdev*"), key=lambda p: int(p.rsplit("subdev", 1)[1])):
    name = open(d + "/name").read().strip()
    if not any(k in name for k in ("ak73", "lc898", "imx", "s5k", "dw97", "vcm")): continue
    dev = "/dev/" + os.path.basename(d); line = f"   {dev}: {name}"
    if any(k in name for k in ("ak73", "lc898", "dw97", "vcm")):
        try:
            fd = os.open(dev, os.O_RDWR)
            q = bytearray(struct.pack("II32siiiiI8x", FOCUS, 0, b"", 0, 0, 0, 0, 0))
            fcntl.ioctl(fd, VIDIOC_QUERYCTRL, q)
            _id, _type, cname, mn, mx, step, dflt, flags = struct.unpack("II32siiiiI8x", q)
            g = bytearray(struct.pack("Ii", FOCUS, 0)); fcntl.ioctl(fd, VIDIOC_G_CTRL, g)
            line += f"  focus range {mn}..{mx} step {step} default {dflt}, now {struct.unpack('Ii', g)[1]}"
            os.close(fd)
        except OSError as e:
            line += f"  (open/query failed: {e})"
    print(line)
