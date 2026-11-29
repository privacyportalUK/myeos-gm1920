#!/usr/bin/python3
"""Read-only look at the MHI and BHI registers of the 5G modem (BAR 0 of
0001:01:00.0), to see what its boot ROM is doing. Run as root on the phone."""
import mmap
import os
import struct

dev = "/sys/bus/pci/devices/0001:01:00.0"
try:
    efd = os.open(dev + "/enable", os.O_WRONLY)
    try:
        os.write(efd, b"1")
    finally:
        os.close(efd)
except OSError:
    pass  # already enabled by a driver
fd = os.open(dev + "/resource0", os.O_RDONLY | os.O_SYNC)
m = mmap.mmap(fd, 0x1000, mmap.MAP_SHARED, mmap.PROT_READ)


def r(off):
    return struct.unpack("<I", m[off:off + 4])[0]


if r(0x0) == 0xFFFFFFFF:
    raise SystemExit("the modem's registers read as all ones: it is not answering (no power, or the link is down)")
print("MHI: register length %#x, config %#x, channel doorbells at %#x, event doorbells at %#x, BHI at %#x"
      % (r(0x0), r(0x10), r(0x18), r(0x20), r(0x28)))
status = r(0x48)
states = {0: "RESET", 1: "READY", 2: "M0", 3: "M1", 4: "M2", 5: "M3", 0xFF: "SYS_ERR"}
print("MHI: state %s, ready %d, system error %d"
      % (states.get((status >> 8) & 0xFF, hex((status >> 8) & 0xFF)), status & 1, (status >> 2) & 1))
b = r(0x28)
ee = r(b + 0x28)
names = {0: "PBL (boot ROM)", 1: "SBL", 2: "AMSS (running)", 3: "RDDM (crash dump)", 6: "EDL"}
print("BHI: version %d.%d, execution environment %d = %s, status %#x, error %#x"
      % (r(b + 0x4), r(b + 0x0), ee, names.get(ee, "?"), r(b + 0x2C), r(b + 0x30)))
