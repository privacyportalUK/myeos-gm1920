#!/usr/bin/python3
"""Decode a modem's debug (F3) messages from a diag-direct.py or x50-diag.py
capture.

  f3-decode.py CAPTURE.bin DATABASE.txt [REGEX]

DATABASE.txt is the modem's QShrink 4 string database unpacked: the .qdb
files on the modem partition (image/qdsp6m.qdb for the main modem,
image/sdx50m/qdsp6m.qdb for the 5G modem) are a 64-byte header and zlib
data; unpack with
    python3 -c "import sys,zlib; d=open(sys.argv[1],'rb').read(); open(sys.argv[2],'wb').write(zlib.decompress(d[64:]))" X.qdb X.txt
They are Qualcomm's files: keep them and what comes of them out of this
repository. Each line printed is: time, source file:line, the message with
its arguments filled in. REGEX keeps only matching lines.
"""
import struct, sys, re, collections
cap, dbf = sys.argv[1], sys.argv[2]
pat = re.compile(sys.argv[3], re.I) if len(sys.argv) > 3 else None
db = {}
for l in open(dbf, encoding="latin1"):
    f = l.rstrip("\n").split(":", 5)
    if len(f) == 6 and f[0].isdigit():
        db[int(f[0])] = (int(f[2]) if f[2].isdigit() else -1, f[3], f[4], f[5])
d = open(cap, "rb").read(); p = 0; pkts = []
while p + 4 <= len(d):
    code, ln = struct.unpack("<HH", d[p:p+4]); pkts.append((code, d[p+4:p+4+ln])); p += 4 + ln
cmds = collections.Counter(pl[0] for c, pl in pkts if c == 0xFFFF and pl)
print("other packets by command:", {hex(k): v for k, v in cmds.items()}, file=sys.stderr)

def fmt(s, args):
    out, i = [], 0
    def rep(m):
        nonlocal i
        spec = m.group(0)
        if spec == "%%": return "%"
        v = args[i] if i < len(args) else 0; i += 1
        try:
            if spec[-1] in "dixXuoc": return spec % (v - (1 << 32) if spec[-1] in "di" and v >= 1 << 31 else v)
            if spec[-1] == "p": return hex(v)
            if spec[-1] == "s": return "<str>"
            return spec % v
        except Exception: return str(v)
    return re.sub(r"%[-+ #0]*\d*(?:\.\d+)?(?:hh|h|ll|l|z)?[diouxXcsp%]", rep, s)

n = 0
for c, pl in pkts:
    if c != 0xFFFF or not pl: continue
    cmd = pl[0]
    if cmd == 0x99 and len(pl) >= 18:
        # QShrink 4 terse message: cmd, ts type, args (count in the low nibble,
        # bytes each in the high one), drops, timestamp (8), hash (4), 2 bytes,
        # then the arguments
        nargs, asz = pl[2] & 0x0F, (pl[2] >> 4) or 4
        ts = struct.unpack("<Q", pl[4:12])[0]
        h = struct.unpack("<I", pl[12:16])[0]
        raw = pl[18:18 + nargs * asz]
        args = [int.from_bytes(raw[i:i + asz], "little") for i in range(0, len(raw) - asz + 1, asz)]
        if h in db:
            ssid, line, fil, s_ = db[h]
            text = "%s:%s %s" % (fil, line, fmt(s_, args))
        else:
            text = "? hash %d args %s" % (h, args)
        if not pat or pat.search(text):
            print("%.3f %s" % ((ts >> 16) * 1.25 / 1000, text)); n += 1
    elif cmd == 0x79:
        nargs = pl[2]; args = list(struct.unpack("<%dI" % nargs, pl[20:20+4*nargs]))
        rest = pl[20+4*nargs:].split(b"\0"); s = rest[0].decode("latin1"); fil = rest[1].decode("latin1") if len(rest) > 1 else ""
        text = "%s %s" % (fil, fmt(s, args))
        if not pat or pat.search(text): print("ext", text); n += 1
print(n, "messages", file=sys.stderr)
