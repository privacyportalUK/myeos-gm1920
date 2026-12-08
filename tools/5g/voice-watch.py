#!/usr/bin/python3
"""voice-watch.py [--ask] [SECONDS]: print what the main modem says about calls.

Asks the modem's voice service, over QRTR and beside ModemManager, to send
this program its call notices, and prints every one for SECONDS (default
300): for "All Call Status" the calls it lists and where a number is, and
for every notice the fields it is made of. ModemManager, before the patch
in pmaports/temp/modemmanager, dropped an "All Call Status" notice that had
no remote party number in field 0x10, and with it the call; this shows
what such a notice has instead (docs/CALLS.md).

Digits are printed as "d", so no telephone number reaches the output or a
log. Changes nothing in the modem. Needs root (the QRTR socket).

With --ask it also asks the modem once, at the start, for its list of calls
("Get All Call Info") and prints the answer's fields the same way: for use
while a call is up. With --all it asks for every kind of notice the voice
service has, and when a notice first lists an incoming call it asks at once
for that call's own details ("Get Call Info") and for the list of calls.

  sudo python3 voice-watch.py 120
  sudo python3 voice-watch.py --ask 5
"""
import select
import socket
import struct
import sys
import time

VOICE = 9
CTRL_PORT = 0xFFFFFFFE
NEW_SERVER, NEW_LOOKUP = 4, 10
NAMES = {0x0003: "Indication Register", 0x0024: "Get Call Info", 0x002E: "All Call Status",
         0x002F: "Get All Call Info", 0x0053: "Speech Codec"}
STATES = {1: "origination", 2: "incoming", 3: "conversation", 4: "cc in progress", 5: "alerting",
          6: "hold", 7: "waiting", 8: "disconnecting", 9: "end", 10: "setup"}
TYPES = {0: "voice", 2: "voice (IP)", 3: "video (IP)", 9: "emergency", 10: "emergency (IP)"}
DIRECTIONS = {1: "outgoing", 2: "incoming"}
MODES = {0: "none", 1: "CDMA", 2: "GSM", 3: "UMTS", 4: "LTE", 5: "TD-SCDMA", 6: "unknown", 7: "Wi-Fi", 8: "5G"}


def shape(data):
    """The bytes with every digit as 'd' and what is not text as '.'."""
    return "".join("d" if 48 <= b <= 57 else chr(b) if 32 <= b < 127 else "." for b in data)


def head(data, n=4):
    """The first bytes as numbers: counts, call ids and flags, before any telephone number."""
    return " ".join("%02x" % b for b in data[:n])


def tlvs(body):
    out, i = [], 0
    while i + 3 <= len(body):
        t, n = struct.unpack_from("<BH", body, i)
        out.append((t, body[i + 3:i + 3 + n]))
        i += 3 + n
    return out


def calls(value):
    """Field 0x01 of All Call Status: one byte count, then seven bytes a call."""
    out = []
    for k in range(value[0] if value else 0):
        c = value[1 + 7 * k:8 + 7 * k]
        if len(c) < 7:
            break
        out.append("call %d: %s, %s, %s, on %s" % (
            c[0], STATES.get(c[1], "state %d" % c[1]), TYPES.get(c[2], "type %d" % c[2]),
            DIRECTIONS.get(c[3], "direction %d" % c[3]), MODES.get(c[4], "mode %d" % c[4])))
    return out


def lookup(sock, service):
    node, _port = sock.getsockname()
    sock.sendto(struct.pack("<IIIII", NEW_LOOKUP, service, 0, 0, 0), (node, CTRL_PORT))
    found = []
    while True:
        r, _, _ = select.select([sock], [], [], 3)
        if not r:
            break
        data, _addr = sock.recvfrom(4096)
        if len(data) < 20:
            continue
        cmd, svc, _inst, snode, sport = struct.unpack_from("<IIIII", data)
        if cmd != NEW_SERVER:
            continue
        if svc == 0 and snode == 0 and sport == 0:
            break
        found.append((snode, sport))
    return found


def main():
    args = [a for a in sys.argv[1:] if a not in ("--ask", "--all")]
    ask = "--ask" in sys.argv[1:]
    everything = "--all" in sys.argv[1:]
    seconds = float(args[0]) if args else 300
    sock = socket.socket(socket.AF_QIPCRTR, socket.SOCK_DGRAM)
    servers = [s for s in lookup(sock, VOICE) if s[0] == 0]
    if not servers:
        print("the main modem has no voice service on QRTR")
        return 1
    modem = servers[0]
    # call notices on (0x13), and the others that say something about a call
    wanted = range(0x10, 0x31) if everything else (0x13, 0x12, 0x14, 0x15, 0x18, 0x1B)
    fields = b"".join(struct.pack("<BHB", t, 1, 1) for t in wanted)
    sock.sendto(struct.pack("<BHHH", 0, 1, 0x0003, len(fields)) + fields, modem)
    if ask:
        sock.sendto(struct.pack("<BHHH", 0, 2, 0x002F, 0), modem)
    start = time.monotonic()
    asked = set()
    print("listening to the modem's voice service for %d s" % seconds, flush=True)
    while True:
        left = seconds - (time.monotonic() - start)
        if left <= 0:
            break
        r, _, _ = select.select([sock], [], [], left)
        if not r:
            break
        data, addr = sock.recvfrom(65536)
        if addr[1] == CTRL_PORT or len(data) < 7:
            continue
        kind, _txn, msg, _n = struct.unpack_from("<BHHH", data)
        what = {0: "request", 2: "answer", 4: "notice"}.get(kind, "kind %d" % kind)
        fl = tlvs(data[7:])
        print("%7.1f s  %s 0x%04x %s: fields %s" % (
            time.monotonic() - start, what, msg, NAMES.get(msg, ""),
            " ".join("0x%02x(%d)" % (t, len(v)) for t, v in fl)), flush=True)
        if kind == 2 and msg not in (0x002F, 0x0024):
            continue
        for t, v in fl:
            if msg in (0x002E, 0x002F) and t == (0x01 if msg == 0x002E else 0x10):
                for line in calls(v):
                    print("             " + line, flush=True)
                # an incoming call seen for the first time: ask for all the modem has on it
                for k in range(v[0] if v else 0):
                    c = v[1 + 7 * k:8 + 7 * k]
                    if everything and kind == 4 and len(c) == 7 and c[3] == 2 and c[0] not in asked:
                        asked.add(c[0])
                        sock.sendto(struct.pack("<BHHH", 0, 3, 0x0024, 4) + struct.pack("<BHB", 0x01, 1, c[0]), modem)
                        sock.sendto(struct.pack("<BHHH", 0, 4, 0x002F, 0), modem)
            else:
                print("             0x%02x: starts %s | %s" % (t, head(v), shape(v)[:120]), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
