#!/usr/bin/python3
"""endc.py: read the main modem's EN-DC settings (NAS Get ENDC Config).
Changes nothing."""
import gi
gi.require_version("Qmi", "1.0")
gi.require_version("Qrtr", "1.0")
from gi.repository import GLib, Qmi, Qrtr
loop = GLib.MainLoop()

def on_bus(src, res):
    Qrtr.Bus.new_finish(res).wait_for_node(0, 5000, None, on_node)

def on_node(bus, res):
    Qmi.Device.new_from_node(bus.wait_for_node_finish(res), None, on_dev)

def on_dev(src, res):
    d = Qmi.Device.new_from_node_finish(res)
    d.open(Qmi.DeviceOpenFlags.NONE, 15, None, lambda d, r: (d.open_finish(r), d.allocate_client(Qmi.Service.NAS, Qmi.CID_NONE, 10, None, on_client)))

def on_client(d, res):
    c = d.allocate_client_finish(res)
    print("nas methods with endc:", [m for m in dir(c) if "endc" in m.lower()])
    c.get_endc_config(None, 10, None, on_reply)

def on_reply(c, res):
    try:
        out = c.get_endc_config_finish(res)
        out.get_result()
        for n in [m for m in dir(out) if m.startswith("get_") and m != "get_result"]:
            try:
                print("  %s: %r" % (n[4:], getattr(out, n)()))
            except GLib.Error as e:
                print("  %s: not given" % n[4:])
    except GLib.Error as e:
        print("get endc config:", e.message)
    loop.quit()

Qrtr.Bus.new(1000, None, on_bus)
GLib.timeout_add_seconds(20, lambda: loop.quit() or False)
loop.run()
