#!/usr/bin/python3
"""Show the raw frames on the modem data link while some traffic is made.

  rmnet-sniff.py [seconds]        default 8

Listens on rmnet_ipa0, below the data interfaces, so it sees what the IPA
hands over before the phone takes the frames apart: each frame's direction,
length, its 4-byte header (padding, channel number, length of what follows)
and the start of its contents. While listening it sends three pings, one
DNS question and one web request, so that all three kinds of reply are due.

"marker 7" and "marker 8" are the modem's own notes around a burst of
packets, not traffic. A frame of 12 bytes whose header says "0 bytes
follow" turns up about 1.4 seconds after traffic went out. It is not a
reply that lost its contents: lte-data-test.sh, which reads the modem's
own counters, shows whether replies arrived at all. Run as root on the
phone.
"""
import select
import socket
import subprocess
import sys
import time

secs = float(sys.argv[1]) if len(sys.argv) > 1 else 8
s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3))
s.bind(("rmnet_ipa0", 0))
quiet = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
jobs = [subprocess.Popen(["ping", "-c", "3", "-i", "0.5", "-W", "1", "1.1.1.1"], **quiet),
        subprocess.Popen(["nslookup", "example.com"], **quiet),
        subprocess.Popen(["wget", "-q", "-T", "4", "-O", "/dev/null", "http://1.1.1.1/"], **quiet)]
PROTO = {1: "ping", 6: "tcp", 17: "udp"}
end = time.time() + secs
seen = {"in": {}, "out": {}}
while time.time() < end:
    r, _, _ = select.select([s], [], [], 0.3)
    if not r:
        continue
    data, addr = s.recvfrom(65535)
    way = "out" if addr[2] == 4 else "in"
    pos, parts = 0, []
    while pos + 4 <= len(data):
        cmd, mux, ln = data[pos] & 0x80, data[pos + 1], int.from_bytes(data[pos + 2:pos + 4], "big")
        # Going out, a 4-byte checksum request sits between the header and
        # the packet and is not counted in the length. Coming in, an 8-byte
        # checksum result follows the packet and is not counted either.
        start = pos + (8 if way == "out" else 4)
        body = data[start:start + ln]
        if cmd:
            kind = "marker %d" % body[0] if body else "marker"
        elif ln == 0:
            kind = "empty"
        elif len(body) > 9 and body[0] >> 4 == 4:
            kind = PROTO.get(body[9], "protocol %d" % body[9])
        else:
            kind = "other"
        seen[way][kind] = seen[way].get(kind, 0) + 1
        parts.append("ch%d %d bytes %s" % (mux, ln, kind))
        pos = start + ln + (8 if way == "in" else 0)
    print("%s %4d  %-34s %s" % (way, len(data), "; ".join(parts), data[:24].hex(" ")))
for j in jobs:
    j.kill()
print("\nsent:     %s" % ", ".join("%d %s" % (n, k) for k, n in sorted(seen["out"].items())))
print("received: %s" % ", ".join("%d %s" % (n, k) for k, n in sorted(seen["in"].items())))
