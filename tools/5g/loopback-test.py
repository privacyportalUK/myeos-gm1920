#!/usr/bin/python3
"""Send data to the running 5G modem on its MHI loopback channel and check
that the same data comes back. Needs the bridge module from mhi-bridge/ and a
modem that has finished starting (sahara-boot.sh on). Run as root on the
phone:

  loopback-test.py [/dev/mhi0_LOOPBACK]
"""
import os
import select
import sys
import time

dev = sys.argv[1] if len(sys.argv) > 1 else "/dev/mhi0_LOOPBACK"
fd = os.open(dev, os.O_RDWR)
poller = select.poll()
poller.register(fd, select.POLLIN)
failed = 0
for size in (4, 64, 1500, 4096, 16384, 32768):
    data = os.urandom(size)
    t0 = time.monotonic()
    os.write(fd, data)
    back = b""
    while len(back) < size and poller.poll(3000):
        piece = os.read(fd, 0x10000)
        if not piece:
            break
        back += piece
    ms = (time.monotonic() - t0) * 1000
    ok = back == data
    failed += not ok
    print("%6d bytes: %s in %.1f ms%s" % (
        size, "came back intact" if ok else "FAILED", ms,
        "" if ok else " (got %d bytes back)" % len(back)))
os.close(fd)
sys.exit(1 if failed else 0)
