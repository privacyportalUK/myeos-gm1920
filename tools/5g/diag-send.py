#!/usr/bin/python3
"""Send the main modem's diag control channel one message, through a running
diag-direct.py (its /run/diag-direct.sock). For experiments.

  diag-send.py all-on | all-off       every log on / off
  diag-send.py events-on | events-off every event on / off
  diag-send.py f3-on | f3-off         every debug (F3) message on / off
  diag-send.py f3-ssids 4600-4616:4601 9500-9521:9501 [off]
                                      debug messages for some subsystems,
                                      within the modem's reported ranges
  diag-send.py rt                     real-time mode
  diag-send.py drain                  ask the modem to send what it buffered
  diag-send.py raw HEX                a control message as it is

Run as root on the phone.
"""
import socket, struct, sys, time
def msg(cmd, body): return struct.pack("<II", cmd, len(body)) + body
s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
def send(m): s.sendto(m, "/run/diag-direct.sock")
what = sys.argv[1]
if what == "all-on":    # log mask: all enabled (status 2)
    send(msg(9, struct.pack("<BBBII", 1, 2, 0, 0, 0)))
elif what == "all-off":
    send(msg(9, struct.pack("<BBBII", 1, 1, 0, 0, 0)))
elif what == "events-on":
    send(msg(10, struct.pack("<BBBI", 1, 2, 1, 0)))
elif what == "events-off":
    send(msg(10, struct.pack("<BBBI", 1, 1, 0, 0)))
elif what == "f3-on":     # debug (F3) messages: all on
    send(msg(11, struct.pack("<BBBHHI", 1, 2, 0, 0, 0, 0)))
elif what == "f3-off":
    send(msg(11, struct.pack("<BBBHHI", 1, 1, 0, 0, 0, 0)))
elif what == "f3-ssids":   # debug messages for some subsystems: f3-ssids FIRST-LAST:SSID,SSID ... [off]
    # one message per range of the modem's message range report; the
    # listed subsystems get every level (low, medium, high, error, fatal)
    on = sys.argv[-1] != "off"
    for spec in [a for a in sys.argv[2:] if a != "off"]:
        rng, ids = spec.split(":")
        first, last = (int(x) for x in rng.split("-"))
        want = {int(x) for x in ids.split(",")} if ids != "all" else set(range(first, last + 1))
        masks = [0x1F if (on and ssid in want) else 0 for ssid in range(first, last + 1)]
        body = struct.pack("<BBBHHI", 1, 3, 0, first, last, len(masks)) + struct.pack("<%dI" % len(masks), *masks)
        send(msg(11, body))
elif what == "rt":
    send(msg(3, struct.pack("<9I", 1, 1, 1, 0, 0, 0, 0, 0, 0)))
elif what == "drain":
    send(msg(18, struct.pack("<IB", 1, 1)))
elif what == "raw":
    send(bytes.fromhex(sys.argv[2]))
