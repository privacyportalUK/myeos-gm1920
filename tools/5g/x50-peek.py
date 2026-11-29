#!/usr/bin/python3
"""Have the 5G modem read memory of the phone's and send it back.

  x50-peek.py ADDRESS [BYTES]        address in hex, 64 bytes by default

Uses the modem's loopback channel and the peek_addr parameter of the MHI
driver from mhi-sdx50m: the next buffer sent to the modem is taken from the
bus address given, so what comes back on the channel is what the modem read
there. With nothing translating for the modem (sahara-boot.sh with
UNTRANSLATED=1) the bus address is the memory's real address.

This is for looking at memory the phone's own processor may not read, such
as the main modem's rings (docs/5G.md, stage 5). If the modem may not read
it either, expect the phone to reset. Run as root on the phone.
"""
import os
import select
import struct
import sys

addr = int(sys.argv[1], 16)
size = int(sys.argv[2], 0) if len(sys.argv) > 2 else 64
dev = "/dev/mhi0_LOOPBACK"
PARAM = "/sys/module/mhi_pci_generic/parameters/peek_addr"

fd = os.open(dev, os.O_RDWR)
with open(PARAM, "w") as f:
    f.write("%#x" % addr)
os.write(fd, b"\x5a" * size)
poller = select.poll()
poller.register(fd, select.POLLIN)
back = b""
while len(back) < size and poller.poll(3000):
    back += os.read(fd, 0x10000)
if len(back) < size:
    print("only %d of %d bytes came back" % (len(back), size))
if back == b"\x5a" * len(back) and back:
    print("what came back is what was sent: the modem did not read from %#x" % addr)
for off in range(0, len(back) - len(back) % 4, 16):
    words = struct.unpack("<%dI" % (min(16, len(back) - off) // 4), back[off:off + 16][:min(16, len(back) - off) // 4 * 4])
    print("%08x: %s" % (addr + off, " ".join("%08x" % w for w in words)))
