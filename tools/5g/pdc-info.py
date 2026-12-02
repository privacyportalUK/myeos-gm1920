#!/usr/bin/python3
"""pdc-info.py ID-OR-MBN...: ask the modem about software configs by id
(hex, colons allowed) or by an MBN file's SHA-1. Changes nothing."""
import hashlib, os, sys
import gi
gi.require_version("Qmi", "1.0")
gi.require_version("Qrtr", "1.0")
from gi.repository import GLib, Qmi, Qrtr

ids = []
for a in sys.argv[1:]:
    if os.path.exists(a):
        ids.append((a, hashlib.sha1(open(a, "rb").read()).digest()))
    else:
        ids.append((a, bytes.fromhex(a.replace(":", ""))))
loop = GLib.MainLoop()
st = {"i": 0}

def on_bus(src, res):
    Qrtr.Bus.new_finish(res).wait_for_node(0, 5000, None, on_node)

def on_node(bus, res):
    Qmi.Device.new_from_node(bus.wait_for_node_finish(res), None, on_dev)

def on_dev(src, res):
    d = Qmi.Device.new_from_node_finish(res)
    st["d"] = d
    d.open(Qmi.DeviceOpenFlags.NONE, 15, None, on_open)

def on_open(d, res):
    d.open_finish(res)
    d.allocate_client(Qmi.Service.PDC, Qmi.CID_NONE, 10, None, on_client)

def on_client(d, res):
    c = d.allocate_client_finish(res)
    st["c"] = c
    c.connect("get-config-info", on_ind)
    reg = Qmi.MessagePdcRegisterInput.new()
    reg.set_enable_reporting(True)
    c.register(reg, 10, None, lambda c, r: (c.register_finish(r), ask()))

def ask():
    if st["i"] >= len(ids):
        loop.quit()
        return
    name, cid = ids[st["i"]]
    i = Qmi.MessagePdcGetConfigInfoInput.new()
    i.set_type_with_id_v2(Qmi.PdcConfigurationType.SOFTWARE, list(cid))
    i.set_token(st["i"])
    st["c"].get_config_info(i, 10, None, on_reply)

def on_reply(c, res):
    try:
        c.get_config_info_finish(res).get_result()
    except GLib.Error as e:
        print("%s: request refused: %s" % (ids[st["i"]][0], e.message))
        st["i"] += 1
        ask()

def on_ind(c, ind):
    name = ids[st["i"]][0]
    out = []
    for n in ("indication_result", "description", "total_size", "version"):
        try:
            out.append("%s=%r" % (n, getattr(ind, "get_" + n)()))
        except Exception as e:
            out.append("%s=none" % n)
    print("%s: %s" % (os.path.basename(os.path.dirname(name)) or name, ", ".join(out)))
    st["i"] += 1
    ask()

Qrtr.Bus.new(1000, None, on_bus)
GLib.timeout_add_seconds(30, lambda: loop.quit() or False)
loop.run()
