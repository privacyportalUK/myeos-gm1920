#!/usr/bin/env python3
"""Query a downstream (Android) DTB: print nodes by path, phandle or name match,
resolving phandle references to node paths so supplies/GPIOs are readable.

usage:
  dtq.py DTB path   /soc/i2c@890000
  dtq.py DTB phandle 0x52d
  dtq.py DTB find   'tfa98xx'          # nodes whose name or compatible matches
"""
import re
import sys

import libfdt

dtb = open(sys.argv[1], "rb").read()
fdt = libfdt.Fdt(dtb)

# phandle -> path
ph2path = {}
def walk(off=0, depth=0):
    while off >= 0:
        try:
            ph = fdt.get_phandle(off)
            if ph:
                ph2path[ph] = fdt.get_path(off)
        except libfdt.FdtException:
            pass
        child = fdt.first_subnode(off, [libfdt.FDT_ERR_NOTFOUND])
        if child >= 0:
            walk(child, depth + 1)
        if depth == 0:
            return
        off = fdt.next_subnode(off, [libfdt.FDT_ERR_NOTFOUND])
walk(0)

def fmt(name, val):
    raw = bytes(val)
    # printable string list?
    if (raw and raw[-1] == 0 and raw[0] != 0
            and all(32 <= b < 127 or b == 0 for b in raw)
            and b"\0\0" not in raw):
        return " / ".join(s.decode() for s in raw[:-1].split(b"\0"))
    if len(raw) % 4 == 0 and raw:
        cells = [int.from_bytes(raw[i:i+4], "big") for i in range(0, len(raw), 4)]
        if (name.endswith("gpio") or name.endswith("gpios")) and len(cells) % 3 == 0:
            out = []
            for i in range(0, len(cells), 3):
                ctl = ph2path.get(cells[i], hex(cells[i])).rsplit("/", 1)[-1]
                out.append(f"<{ctl} gpio{cells[i+1]} flags={hex(cells[i+2])}>")
            return " ".join(out)
        if name.endswith(("-supply", "-gpio", "-gpios", "gpios", "-parent", "pinctrl-0", "pinctrl-1", "interrupt-parent", "clocks")) or name.startswith("pinctrl-") or name.endswith("-supply-entries"):
            out = []
            for c in cells:
                out.append(f"<{ph2path[c]}>" if c in ph2path else hex(c))
            return " ".join(out)
        return " ".join(hex(c) for c in cells)
    return raw.hex()

def dump(off, indent=0, recurse=True):
    pad = "  " * indent
    print(f"{pad}{fdt.get_name(off) or '/'} {{   // {fdt.get_path(off)}")
    poff = fdt.first_property_offset(off, [libfdt.FDT_ERR_NOTFOUND])
    while poff >= 0:
        p = fdt.get_property_by_offset(poff)
        print(f"{pad}  {p.name} = {fmt(p.name, p)}")
        poff = fdt.next_property_offset(poff, [libfdt.FDT_ERR_NOTFOUND])
    if recurse:
        c = fdt.first_subnode(off, [libfdt.FDT_ERR_NOTFOUND])
        while c >= 0:
            dump(c, indent + 1)
            c = fdt.next_subnode(c, [libfdt.FDT_ERR_NOTFOUND])
    print(f"{pad}}}")

mode, arg = sys.argv[2], sys.argv[3]
recurse = "--flat" not in sys.argv
if mode == "path":
    dump(fdt.path_offset(arg), recurse=recurse)
elif mode == "phandle":
    dump(fdt.path_offset(ph2path[int(arg, 0)]), recurse=recurse)
elif mode == "find":
    rx = re.compile(arg)
    for path in sorted(set(ph2path.values()) | set()):
        pass
    def search(off):
        while off >= 0:
            name = fdt.get_name(off)
            compat = fdt.getprop(off, "compatible", [libfdt.FDT_ERR_NOTFOUND])
            cs = bytes(compat).decode(errors="ignore") if not isinstance(compat, int) else ""
            if rx.search(name) or rx.search(cs):
                dump(off, recurse=recurse)
            c = fdt.first_subnode(off, [libfdt.FDT_ERR_NOTFOUND])
            if c >= 0:
                search(c)
            off = fdt.next_subnode(off, [libfdt.FDT_ERR_NOTFOUND])
    search(fdt.first_subnode(0))
