#!/usr/bin/python3
"""Sample the 5G modem's BHI and MHI registers for N seconds and print each
change, with the time. Run as root on the phone, alongside whatever is driving
the modem: bhi-watch.py 25"""
import mmap, os, struct, sys, time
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
r = lambda off: struct.unpack("<I", m[off:off + 4])[0]
EE = {0: "PBL", 1: "SBL", 2: "AMSS", 3: "RDDM", 4: "WFW", 5: "PTHRU", 6: "EDL", 7: "FP"}
ST = {0: "RESET", 1: "READY", 2: "M0", 3: "M1", 4: "M2", 5: "M3", 0xFF: "SYS_ERR"}
t0 = time.monotonic(); last = None
while time.monotonic() - t0 < float(sys.argv[1]):
    if r(0x0) == 0xFFFFFFFF:
        cur = ("registers read as all ones: the modem is not answering",)
        if cur != last:
            print("%7.3fs  %s" % (time.monotonic() - t0, cur[0]), flush=True)
            last = cur
        time.sleep(0.02)
        continue
    b = r(0x28) or 0x100
    status = r(0x48)
    cur = (EE.get(r(b + 0x28), hex(r(b + 0x28))), "bhi status %#x" % r(b + 0x2C), "bhi error %#x" % r(b + 0x30),
           "image size %#x" % r(b + 0x10), "mhi %s" % ST.get((status >> 8) & 0xFF, hex((status >> 8) & 0xFF)),
           "ready %d" % (status & 1), "syserr %d" % ((status >> 2) & 1), "mhictrl %#x" % r(0x38))
    if cur != last:
        print("%7.3fs  %s" % (time.monotonic() - t0, "  ".join(cur)), flush=True)
        last = cur
    time.sleep(0.02)
