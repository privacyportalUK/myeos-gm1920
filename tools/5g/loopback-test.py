#!/usr/bin/python3
"""Send data to the running 5G modem on its MHI loopback channel and check
that the same data comes back. Needs the bridge module from mhi-bridge/ and a
modem that has finished starting (sahara-boot.sh on). Run as root on the
phone:

  loopback-test.py [ROUNDS [/dev/mhi0_LOOPBACK]]

Each round sends five sizes from 4 bytes to 16 KB. Android never sends more
than 4 KB at a time on this channel. A single 32 KB buffer was not taken by
the modem in three tries out of four, and a transfer left hanging like that
was followed by the modem restarting two minutes later.
"""
import os
import select
import sys
import time

rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 1
dev = sys.argv[2] if len(sys.argv) > 2 else "/dev/mhi0_LOOPBACK"
SIZES = (4, 64, 1500, 4096, 16384)
fd = os.open(dev, os.O_RDWR)
poller = select.poll()
poller.register(fd, select.POLLIN)
failed = sent = 0
worst = {}
started = time.monotonic()
for r in range(rounds):
    for size in SIZES:
        data = os.urandom(size)
        t0 = time.monotonic()
        try:
            os.write(fd, data)
        except OSError as e:
            print("round %d, %d bytes: sending failed: %s" % (r + 1, size, e))
            failed += 1
            continue
        back = b""
        while len(back) < size and poller.poll(3000):
            piece = os.read(fd, 0x10000)
            if not piece:
                break
            back += piece
        ms = (time.monotonic() - t0) * 1000
        sent += size
        if back != data:
            failed += 1
            print("round %d, %d bytes: FAILED, %d bytes came back" % (r + 1, size, len(back)))
        worst[size] = max(worst.get(size, 0), ms)
        if rounds == 1:
            print("%6d bytes: %s in %.1f ms" % (size, "came back intact" if back == data else "FAILED", ms))
os.close(fd)
took = time.monotonic() - started
print("%d rounds, %d transfers, %.1f MB, %d failed, %.1f s; slowest per size (ms): %s" % (
    rounds, rounds * len(SIZES), sent / 1e6, failed, took,
    ", ".join("%d: %.1f" % (s, worst.get(s, 0)) for s in SIZES)))
sys.exit(1 if failed else 0)
