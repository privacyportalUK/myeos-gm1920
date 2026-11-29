#!/usr/bin/python3
"""Watch the 5G modem's status lines and its MHI registers and print every
change with the time, plus a line every 30 s. Run as root on the phone:

  modem-watch.py SECONDS [--lines]

--lines watches the two status lines only and leaves the modem's registers
alone. Use it when the modem is expected to drop off the bus.
"""
import mmap
import os
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DEV = "/sys/bus/pci/devices/0001:01:00.0"
EE = {0: "PBL", 1: "SBL", 2: "AMSS", 3: "RDDM", 4: "WFW", 5: "PTHRU", 6: "EDL", 7: "FP"}
ST = {0: "RESET", 1: "READY", 2: "M0", 3: "M1", 4: "M2", 5: "M3", 0xFF: "SYS_ERR"}


def lines():
    out = subprocess.run([sys.executable, os.path.join(HERE, "tlmm.py"), "read", "142", "53"],
                         capture_output=True, text=True).stdout
    vals = [l.split(" in ")[1][0] for l in out.splitlines() if " in " in l]
    return "status %s  fatal %s" % tuple(vals) if len(vals) == 2 else "lines unreadable"


def registers():
    try:
        fd = os.open(DEV + "/resource0", os.O_RDONLY | os.O_SYNC)
    except OSError:
        return "not on the bus"
    try:
        m = mmap.mmap(fd, 0x1000, mmap.MAP_SHARED, mmap.PROT_READ)
        r = lambda off: struct.unpack("<I", m[off:off + 4])[0]
        if r(0) == 0xFFFFFFFF:
            return "registers all ones (link down)"
        b = r(0x28) or 0x100
        status = r(0x48)
        return "%s  mhi %s%s" % (EE.get(r(b + 0x28), hex(r(b + 0x28))), ST.get((status >> 8) & 0xFF, "?"),
                                "  SYSERR" if status & 4 else "")
    except (OSError, ValueError, struct.error) as e:
        return "registers unreadable (%s)" % e
    finally:
        os.close(fd)


t0 = time.monotonic()
last = None
beat = 0
while time.monotonic() - t0 < float(sys.argv[1]):
    now = time.monotonic() - t0
    cur = lines() if "--lines" in sys.argv else "%s  %s" % (lines(), registers())
    if cur != last or now - beat >= 30:
        print("%6.1fs  %s" % (now, cur), flush=True)
        last, beat = cur, now
    time.sleep(0.5)
