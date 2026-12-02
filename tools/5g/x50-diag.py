#!/usr/bin/python3
"""Read the 5G modem's own diagnostic log from its MHI DIAG channel.

  x50-diag.py SECONDS OUT.bin [SSID ...]

The 5G modem's diag port (/dev/mhi0_DIAG, the DIAG channel bound to
myeos_mhi_bridge) speaks diag as a serial port does: HDLC framed, no
control channel. This asks the modem for its version, switches on all of
its logs of equipment 0xB (LTE/NR: its NR layer 1 and RRC logs) and every
level of debug message for the subsystems given (default: those of its NR
measurement and search code, docs/5G.md), records everything for SECONDS
and switches it all off again.

OUT.bin has one record per diag packet: code (0xffff for anything but a
log, else the log code), length, payload (for logs) or packet. Decode the
debug messages with f3-decode.py and the 5G modem's own string database
(image/sdx50m/qdsp6m.qdb on the modem partition, Qualcomm's file: it stays
out of this repository). OUT.bin can hold identities from the network:
keep it on the phone.

Reads only. Run as root on the phone, with the 5G modem up (myeos-5g).
"""
import os
import select
import struct
import sys
import time

DEV = "/dev/mhi0_DIAG"
DEFAULT_SSIDS = [0, 1, 2, 3, 9500, 4601]


def crc16(data):
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8408 if crc & 1 else crc >> 1
    return crc ^ 0xFFFF


def hdlc(payload):
    raw = payload + struct.pack("<H", crc16(payload))
    out = bytearray()
    for b in raw:
        out += bytes([0x7D, b ^ 0x20]) if b in (0x7D, 0x7E) else bytes([b])
    return bytes(out) + b"\x7e"


class Frames:
    def __init__(self):
        self.buf = bytearray()

    def feed(self, data):
        self.buf += data
        while True:
            i = self.buf.find(b"\x7e")
            if i < 0:
                return
            frame, self.buf = bytes(self.buf[:i]), self.buf[i + 1:]
            out, esc = bytearray(), False
            for b in frame:
                if esc:
                    out.append(b ^ 0x20)
                    esc = False
                elif b == 0x7D:
                    esc = True
                else:
                    out.append(b)
            if len(out) > 2 and crc16(bytes(out[:-2])) == struct.unpack("<H", out[-2:])[0]:
                yield bytes(out[:-2])


def main():
    secs = float(sys.argv[1])
    out = open(sys.argv[2], "wb")
    ssids = [int(x) for x in sys.argv[3:]] or DEFAULT_SSIDS
    fd = os.open(DEV, os.O_RDWR)
    fr = Frames()
    pending = []

    def ask(payload, want, timeout=2.0):
        """send a command; return the first answer starting with byte want"""
        os.write(fd, hdlc(payload))
        end = time.time() + timeout
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], max(0.05, end - time.time()))
            if not r:
                continue
            for pkt in fr.feed(os.read(fd, 65536)):
                if pkt[:1] == bytes([want]):
                    return pkt
                pending.append(pkt)
        return None

    v = ask(b"\x00", 0x00)
    print("version:", v[1:40].split(b"\0")[0].decode("ascii", "replace") if v else "no answer")
    if not v:
        return 1
    r = ask(struct.pack("<B3xI", 0x73, 1), 0x73)
    last = struct.unpack("<16I", r[12:76]) if r and len(r) >= 76 else None
    if last:
        n = last[0xB] + 1
        ask(struct.pack("<B3xIII", 0x73, 3, 0xB, n) + b"\xff" * ((n + 7) // 8), 0x73)
        print("logs of equipment 0xB on (%d items)" % n)
    r = ask(bytes([0x7D, 1]), 0x7D)
    ranges = []
    if r and len(r) >= 8:
        cnt = struct.unpack("<I", r[4:8])[0]
        ranges = [struct.unpack("<HH", r[8 + 4 * i:12 + 4 * i]) for i in range(cnt)]
    on = []
    for first, last_ in ranges:
        masks = [0x1F if s in ssids else 0 for s in range(first, last_ + 1)]
        if any(masks):
            ask(struct.pack("<BBHHH", 0x7D, 4, first, last_, 0) + struct.pack("<%dI" % len(masks), *masks), 0x7D)
            on += [s for s in ssids if first <= s <= last_]
    print("debug messages on for subsystems", on, "of", len(ranges), "ranges")

    t0 = time.time()
    counts = {}
    try:
        for pkt in pending:
            pass
        while time.time() - t0 < secs:
            r, _, _ = select.select([fd], [], [], 0.5)
            if not r:
                continue
            for pkt in fr.feed(os.read(fd, 65536)):
                if pkt[:1] == b"\x98" and len(pkt) > 8:
                    pkt = pkt[8:]
                if pkt[:1] == b"\x10" and len(pkt) >= 16:
                    ln, code = struct.unpack("<HH", pkt[4:8])
                    payload = pkt[16:4 + ln]
                    out.write(struct.pack("<HH", code, len(payload)) + payload)
                    counts["log 0x%04x" % code] = counts.get("log 0x%04x" % code, 0) + 1
                else:
                    out.write(struct.pack("<HH", 0xFFFF, len(pkt)) + pkt)
                    counts["cmd 0x%02x" % pkt[0]] = counts.get("cmd 0x%02x" % pkt[0], 0) + 1
                out.flush()
    except KeyboardInterrupt:
        pass
    finally:
        if last:
            n = last[0xB] + 1
            os.write(fd, hdlc(struct.pack("<B3xIII", 0x73, 3, 0xB, n) + bytes((n + 7) // 8)))
        os.write(fd, hdlc(struct.pack("<BBHI", 0x7D, 5, 0, 0)))     # every debug message off
        out.close()
    for k in sorted(counts, key=counts.get, reverse=True)[:25]:
        print("%6d  %s" % (counts[k], k))
    return 0


if __name__ == "__main__":
    sys.exit(main())
