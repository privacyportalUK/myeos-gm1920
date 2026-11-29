#!/usr/bin/python3
"""Checks sahara-server.py against a pretend modem, with no hardware.

The pretend modem is this script on one end of a socket pair that keeps
packet boundaries, as the MHI channel does. It walks the server through the
conversations a real loader can start and checks every answer.

  python3 sahara-selftest.py        (Linux; exits 0 if every check passes)
"""
import os
import socket
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "sahara-server.py")
checks = failures = 0


def check(what, ok, detail=""):
    global checks, failures
    checks += 1
    if not ok:
        failures += 1
    print("%s  %s%s" % ("ok  " if ok else "FAIL", what, "  [%s]" % detail if detail and not ok else ""))


def cmd(code, *fields, pad=0):
    body = struct.pack("<%dI" % len(fields), *fields) + bytes(pad)
    return struct.pack("<II", code, 8 + len(body)) + body


class Modem:
    def __init__(self, files, parts, out, extra=()):
        self.mine, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.mine.settimeout(5)
        self.proc = subprocess.Popen(
            [sys.executable, SERVER, "--fd", str(theirs.fileno()), "--firmware", files, "--partitions", parts,
             "--out", out, "--idle", "3", "--after-done", "3", *extra, "test"],
            pass_fds=[theirs.fileno()], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        theirs.close()

    def send(self, data):
        self.mine.send(data)

    def recv(self):
        try:
            return self.mine.recv(1 << 20)
        except socket.timeout:
            return None

    def finish(self):
        self.mine.close()
        out, _ = self.proc.communicate(timeout=15)
        return self.proc.returncode, out


def hello(m, mode=0):
    m.send(cmd(1, 2, 1, 0x400, mode, pad=24))
    r = m.recv()
    ok = r is not None and len(r) == 0x30 and struct.unpack_from("<6I", r) == (2, 0x30, 2, 1, 0, mode)
    check("hello in mode %d is answered with the same mode, version 2, status 0" % mode, ok, r and r.hex())


def main():
    tmp = tempfile.mkdtemp(prefix="sahara-selftest-")
    files, parts, out = (os.path.join(tmp, d) for d in ("fw", "parts", "out"))
    for d in (files, parts, out):
        os.mkdir(d)
    tz = os.urandom(300000)
    efs = os.urandom(8192)
    open(os.path.join(files, "tz.mbn"), "wb").write(tz)
    open(os.path.join(files, "rpm.mbn"), "wb").write(os.urandom(1000))
    open(os.path.join(parts, "mdm1m9kefs1"), "wb").write(efs)

    print("-- two images, then finished")
    m = Modem(files, parts, out)
    hello(m)
    m.send(cmd(3, 25, 0, 52))
    check("32-bit read: the first 52 bytes of image 25", m.recv() == tz[:52])
    m.send(cmd(3, 25, 4096, 100000))
    check("a read larger than one MHI buffer comes back whole", m.recv() == tz[4096:104096])
    m.send(struct.pack("<II3Q", 18, 32, 25, 299990, 20))
    r = m.recv()
    check("64-bit read past the end is padded with zeros", r == tz[299990:] + bytes(10), r and r.hex())
    m.send(cmd(4, 25, 0))
    check("end of image with status 0 is answered with DONE", m.recv() == cmd(5))
    m.send(cmd(6, 0))
    hello(m)
    m.send(cmd(3, 16, 4096, 4096))
    check("image 16 is read from the partition", m.recv() == efs[4096:])
    m.send(cmd(4, 16, 0))
    check("second image: DONE", m.recv() == cmd(5))
    m.send(cmd(6, 1))
    code, log = m.finish()
    check("server exits 0 once the modem reports completion and the channel closes", code == 0, log[-300:])
    check("its log names both images in order", "25 (tz.mbn), 16 (mdm1m9kefs1)" in log, log[-300:])

    print("-- an image there is no file for")
    m = Modem(files, parts, out)
    hello(m)
    m.send(cmd(3, 31, 0, 52))
    check("nothing is sent for a missing image", m.recv() in (None, b""))
    code, log = m.finish()
    check("server exits 1 and says which image", code == 1 and "image 31" in log, log[-300:])

    print("-- the modem refuses an image")
    m = Modem(files, parts, out)
    hello(m)
    m.send(cmd(3, 23, 0, 52))
    m.recv()
    m.send(cmd(4, 23, 0x25))
    check("no DONE after a failed image", m.recv() in (None, b""))
    code, log = m.finish()
    check("server exits 1 and reports the reason", code == 1 and "image authentication failure" in log, log[-300:])

    print("-- command mode: the modem hands over data")
    m = Modem(files, parts, out)
    hello(m, mode=3)
    m.send(cmd(11))
    check("command ready is answered with EXECUTE 9", m.recv() == cmd(13, 9))
    blob = os.urandom(100)
    m.send(cmd(14, 9, 100))
    check("the reply length is answered with EXECUTE_DATA 9", m.recv() == cmd(15, 9))
    m.send(blob[:60])
    m.send(blob[60:])
    check("after the data, the server switches back to image transfer", m.recv() == cmd(12, 0))
    hello(m)
    m.send(cmd(3, 25, 0, 16))
    m.recv()
    m.send(cmd(4, 25, 0))
    m.recv()
    m.send(cmd(6, 1))
    code, log = m.finish()
    saved = [f for f in os.listdir(out) if f.startswith("sahara-command-9-")]
    check("the data was saved intact", len(saved) == 1 and open(os.path.join(out, saved[0]), "rb").read() == blob)
    check("server exits 0", code == 0, log[-300:])

    print("-- memory debug mode")
    m = Modem(files, parts, out)
    m.send(cmd(1, 2, 1, 0x400, 2, pad=24))
    check("a crash-dump hello is not answered", m.recv() in (None, b""))
    code, log = m.finish()
    check("server exits 1 and says the modem wants to upload a dump", code == 1 and "memory debug" in log, log[-300:])

    print("-- memory debug mode, collected")
    memory = {0x1000: None, 0x8000000: os.urandom(70000), 0x9000000: os.urandom(300)}
    table = b""
    for base, name in ((0x8000000, b"DDRCS0.BIN"), (0x9000000, b"CODERAM.BIN")):
        table += struct.pack("<3Q", 1, base, len(memory[base])) + b"region".ljust(20, b"\0") + name.ljust(20, b"\0")
    memory[0x1000] = table
    m = Modem(files, parts, out, extra=("--memory-debug", "--reset-after-dump", "--dump-chunk", "32768"))
    hello(m, mode=2)
    m.send(struct.pack("<IIQQ", 16, 24, 0x1000, len(table)))
    reads = 0
    ok = True
    while True:
        r = m.recv()
        if r is None or len(r) < 8:
            ok = False
            break
        c = struct.unpack_from("<I", r)[0]
        if c == 7:
            break
        if c != 17 or len(r) != 24:
            ok = False
            break
        addr, length = struct.unpack_from("<QQ", r, 8)
        base = max(b for b in memory if b <= addr)
        data = memory[base][addr - base:addr - base + length]
        # as the modem does: in pieces no larger than a receive buffer
        for i in range(0, len(data), 30000):
            m.send(data[i:i + 30000])
        reads += 1
    check("the table and both regions are read with 64-bit memory reads, then RESET is sent", ok and reads == 5, reads)
    m.send(cmd(8))
    code, log = m.finish()
    d = os.path.join(out, "dump")
    same = all(open(os.path.join(d, n), "rb").read() == memory[b] for b, n in ((0x8000000, "DDRCS0.BIN"), (0x9000000, "CODERAM.BIN")))
    check("the regions are saved intact under their own names", same)
    check("server exits 0 and says a dump was collected", code == 0 and "memory dump collected" in log, log[-300:])

    print("-- storage sync: two in a row on one channel")
    m = Modem(files, parts, out, extra=("--efs-sync", "--dump-chunk", "32768"))
    images = [os.urandom(5000), os.urandom(7000)]
    ok = True
    for n, image in enumerate(images):
        hello(m, mode=2)
        t = struct.pack("<3I", 1, 0x1000, len(image)) + b"efs".ljust(20, b"\0") + b"m9k1_efs1.bin".ljust(20, b"\0")
        m.send(struct.pack("<IIII", 9, 16, 0x100, len(t)))
        for want in (t, image):
            r = m.recv()
            ok = ok and r is not None and struct.unpack_from("<I", r)[0] == 10
            m.send(want)
        r = m.recv()
        ok = ok and r == cmd(7)
        m.send(cmd(8))
    check("each sync: 32-bit table and region read, then RESET", ok)
    import time as _t
    _t.sleep(0.5)
    saved = [open(os.path.join(out, "sync-%02d" % (n + 1), "m9k1_efs1.bin"), "rb").read() for n in range(2)]
    check("both syncs saved, each in its own directory", saved == images)
    code, log = m.finish()
    check("server keeps going until the channel closes, then exits 0", code == 0 and "2 storage syncs" in log, log[-300:])

    print("-- silence")
    m = Modem(files, parts, out)
    hello(m)
    code = m.proc.wait(timeout=15)
    out_text = m.proc.stdout.read()
    m.mine.close()
    check("server gives up after the idle time", code == 1 and "nothing from the modem" in out_text, out_text[-300:])

    print("\n%d checks, %d failed" % (checks, failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
