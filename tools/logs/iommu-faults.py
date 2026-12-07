#!/usr/bin/env python3
"""iommu-faults.py DIR|live...: the IOMMU's "Unhandled context fault" lines, by start.

How many starts have them, how many lines each, which stream, context and address region, and when after
the kernel's start. Run as root on the phone; "live" is the live journal, a DIR one put back from an
export (see crashes.py). docs/FAULTS.md has what it found: the display controller reading the
bootloader's picture at 0x9c000000 just after its address translation is switched on.
"""
import json, subprocess, re, sys, collections
def j(d, *args):
    base = ["journalctl", "-q", "--no-pager", "-o", "json"] + (["--directory", d] if d else [])
    out = subprocess.run(base + list(args), capture_output=True, text=True).stdout
    return [json.loads(l) for l in out.splitlines() if l.startswith("{")]
for d in sys.argv[1:]:
    d = None if d == "live" else d
    boots = {e["_BOOT_ID"] for e in j(d, "_TRANSPORT=kernel", "-g", "Booting Linux on physical CPU")}
    ev = j(d, "_TRANSPORT=kernel", "-g", "Unhandled context fault")
    per = collections.Counter(e["_BOOT_ID"] for e in ev)
    print("%s: %d boots, %d with faults, %d fault lines" % (d or "live journal", len(boots), len(per), len(ev)))
    print("  faults per boot:", dict(collections.Counter(per.values())))
    sid = collections.Counter(); region = collections.Counter(); when = []
    for e in ev:
        m = e["MESSAGE"]
        s = re.search(r"cbfrsynra=(0x[0-9a-f]+)", m); i = re.search(r"iova=0x([0-9a-f]+)", m); c = re.search(r"cb=(\d+)", m); f = re.search(r"fsynr=(0x[0-9a-f]+)", m)
        sid[(s.group(1) if s else "?", "cb" + (c.group(1) if c else "?"), f.group(1) if f else "?")] += 1
        if i: region[hex(int(i.group(1), 16) >> 24) + "xxxxxx"] += 1
        when.append(float(e.get("_SOURCE_MONOTONIC_TIMESTAMP", 0)) / 1e6)
    print("  by stream, context, syndrome:", dict(sid))
    print("  by address (top byte):", dict(region))
    if when:
        when.sort(); print("  seconds after kernel start: min %.2f  median %.2f  max %.2f" % (when[0], when[len(when)//2], when[-1]))
