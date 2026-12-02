#!/usr/bin/python3
"""Read one or more TLMM pins, or set the output level of one, straight from
the pin controller's registers (/dev/mem). Run as root on the phone.

    tlmm.py read 102 103 142
    tlmm.py set 102 1

For looking at pins a driver owns, and for moving PERST by hand in stage 1 of
docs/5G.md. GPIOs 0-5, 83-84 and 126-129 belong to TrustZone on this phone and
touching them resets it: they are refused.
"""
import mmap
import os
import struct
import sys

TILES = {"west": 0x03100000, "east": 0x03500000, "north": 0x03900000, "south": 0x03D00000}
FORBIDDEN = set(range(0, 6)) | {83, 84} | set(range(126, 130))


def main():
    gpios = [int(a) for a in (sys.argv[2:] if sys.argv[1] == "read" else sys.argv[2:3])]
    bad = [g for g in gpios if g in FORBIDDEN or not 0 <= g <= 174]
    if bad:
        sys.exit("refusing GPIO %s: owned by TrustZone or out of range" % bad)
    fd = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
    maps = {n: mmap.mmap(fd, 0x300000, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=b)
            for n, b in TILES.items()}

    def rd(m, off):
        return struct.unpack("<I", m[off:off + 4])[0]

    def find(g):
        hits = [(n, rd(m, 0x1000 * g), rd(m, 0x1000 * g + 4)) for n, m in maps.items()]
        return [h for h in hits if h[1] != 0], hits

    if sys.argv[1] == "read":
        for g in gpios:
            live, hits = find(g)
            for n, ctl, io in (live or hits):
                print("gpio%d %s: ctl=%#x (func %d, output %d, pull %d) in %d, out %d"
                      % (g, n, ctl, (ctl >> 2) & 0xF, (ctl >> 9) & 1, ctl & 3, io & 1, (io >> 1) & 1))
    else:
        g, v = gpios[0], int(sys.argv[3])
        live, _ = find(g)
        if len(live) != 1:
            sys.exit("cannot tell which tile gpio%d is in: %s" % (g, live))
        m = maps[live[0][0]]
        m[0x1000 * g + 4:0x1000 * g + 8] = struct.pack("<I", 2 if v else 0)
        print("gpio%d: output set to %d, reads back in %d" % (g, v, rd(m, 0x1000 * g + 4) & 1))


if __name__ == "__main__":
    main()
