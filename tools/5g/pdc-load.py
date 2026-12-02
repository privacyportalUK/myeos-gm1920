#!/usr/bin/python3
"""pdc-load.py MBN [--dry]: load a carrier settings file (MBN) into the main
modem over QMI PDC, as "qmicli --pdc-load-config" does (it crashes before
sending anything on the phone): the file in 1 KiB chunks, its SHA-1 as its
id, each chunk sent once the modem's indication asks for the next.

--dry only opens a PDC client and asks for the config limits."""
import hashlib
import sys

import gi
gi.require_version("Qmi", "1.0")
gi.require_version("Qrtr", "1.0")
from gi.repository import GLib, Gio, Qmi, Qrtr

CHUNK = 0x400
path = sys.argv[1]
dry = "--dry" in sys.argv
data = open(path, "rb").read()
cid = hashlib.sha1(data).digest()
loop = GLib.MainLoop()
st = {"offset": 0, "ok": False}


def done(msg, ok=False):
    print(msg)
    st["ok"] = ok
    loop.quit()


def on_bus(src, res):
    try:
        st["bus"] = Qrtr.Bus.new_finish(res)
        st["bus"].wait_for_node(0, 5000, None, on_node)
    except GLib.Error as e:
        done("qrtr bus: " + e.message)


def on_node(bus, res):
    try:
        node = bus.wait_for_node_finish(res)
        Qmi.Device.new_from_node(node, None, on_device)
    except GLib.Error as e:
        done("qrtr node 0: " + e.message)


def on_device(src, res):
    try:
        st["dev"] = Qmi.Device.new_from_node_finish(res)
        st["dev"].open(Qmi.DeviceOpenFlags.NONE, 15, None, on_open)
    except GLib.Error as e:
        done("device: " + e.message)


def on_open(dev, res):
    try:
        dev.open_finish(res)
        dev.allocate_client(Qmi.Service.PDC, Qmi.CID_NONE, 10, None, on_client)
    except GLib.Error as e:
        done("open: " + e.message)


def on_client(dev, res):
    try:
        st["client"] = dev.allocate_client_finish(res)
    except GLib.Error as e:
        done("client: " + e.message)
        return
    c = st["client"]
    print("pdc client ok")
    if dry:
        c.get_config_limits(None, 10, None, on_limits)
        return
    c.connect("load-config", on_indication)
    reg = Qmi.MessagePdcRegisterInput.new()
    reg.set_enable_reporting(True)
    c.register(reg, 10, None, on_register)


def on_limits(c, res):
    try:
        c.get_config_limits_finish(res).get_result()
        print("config limits request answered")
    except GLib.Error as e:
        print("config limits: " + e.message)
    done("dry run done", True)


def on_register(c, res):
    try:
        c.register_finish(res).get_result()
    except GLib.Error as e:
        print("register: " + e.message + " (going on)")
    print("file %d bytes, id %s" % (len(data), cid.hex(":")))
    send()


def send():
    off = st["offset"]
    chunk = data[off:off + CHUNK]
    inp = Qmi.MessagePdcLoadConfigInput.new()
    inp.set_config_chunk(Qmi.PdcConfigurationType.SOFTWARE, list(cid), len(data), list(chunk))
    inp.set_token(off // CHUNK)
    st["offset"] = off + len(chunk)
    st["client"].load_config(inp, 10, None, on_reply)


def on_reply(c, res):
    try:
        c.load_config_finish(res).get_result()
    except GLib.Error as e:
        done("load chunk refused: " + e.message)


def field(ind, name):
    try:
        v = getattr(ind, "get_" + name)()
        return v[1] if isinstance(v, tuple) and len(v) == 2 and v[0] is True else v
    except GLib.Error as e:
        return "none (%s)" % e.message


def on_indication(c, ind):
    result = field(ind, "indication_result")
    received = field(ind, "received")
    remaining = field(ind, "remaining_size")
    reset = field(ind, "frame_reset")
    token = field(ind, "token")
    if st["offset"] <= 2 * CHUNK or not isinstance(remaining, int) or remaining == 0:
        print("  indication: result %r, received %r, remaining %r, frame reset %r, token %r"
              % (result, received, remaining, reset, token))
    if isinstance(result, int) and not isinstance(result, bool) and result != 0:
        done("modem refused the chunk: error code %d" % result)
    elif reset is True:
        done("modem asked for a frame reset")
    elif not isinstance(remaining, int):
        done("no remaining size in the indication")
    elif remaining == 0:
        done("loaded: %d bytes sent" % st["offset"], True)
    else:
        send()


Qrtr.Bus.new(1000, None, on_bus)
GLib.timeout_add_seconds(120, lambda: done("timed out") or False)
loop.run()
sys.exit(0 if st["ok"] else 1)
