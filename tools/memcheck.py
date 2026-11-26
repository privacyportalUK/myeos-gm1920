#!/usr/bin/env python3
"""Report downstream reserved (no-map / static) memory that a mainline DTB
leaves usable by Linux.

usage: memcheck.py <downstream.dtb> <mainline.dtb>
"""
import sys

import libfdt


def ranges(path):
    fdt = libfdt.Fdt(open(path, "rb").read())
    off = fdt.path_offset("/reserved-memory")
    out = []
    node = fdt.first_subnode(off, [libfdt.FDT_ERR_NOTFOUND])
    while node >= 0:
        name = fdt.get_name(node)
        reg = fdt.getprop(node, "reg", [libfdt.FDT_ERR_NOTFOUND])
        status = fdt.getprop(node, "status", [libfdt.FDT_ERR_NOTFOUND])
        disabled = not isinstance(status, int) and bytes(status).rstrip(b"\0") == b"disabled"
        if not isinstance(reg, int) and not disabled:
            raw = bytes(reg)
            for i in range(0, len(raw), 16):
                base = int.from_bytes(raw[i:i + 8], "big")
                size = int.from_bytes(raw[i + 8:i + 16], "big")
                if size:
                    out.append((base, base + size, name))
        node = fdt.next_subnode(node, [libfdt.FDT_ERR_NOTFOUND])
    return sorted(out)


down = ranges(sys.argv[1])
main = ranges(sys.argv[2])

def covered(a, b):
    """Return the parts of [a, b) not covered by mainline reservations."""
    holes = [(a, b)]
    for (s, e, _) in main:
        nxt = []
        for (x, y) in holes:
            if e <= x or s >= y:
                nxt.append((x, y))
                continue
            if x < s:
                nxt.append((x, s))
            if e < y:
                nxt.append((e, y))
        holes = nxt
    return holes

bad = 0
for (s, e, name) in down:
    for (x, y) in covered(s, e):
        bad += 1
        print(f"NOT RESERVED: {x:#011x}-{y:#011x} ({(y - x) // 1024} KiB) from downstream {name}")
print(f"{bad} gap(s); mainline has {len(main)} reservations")
