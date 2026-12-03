#!/usr/bin/env python3
"""The OnePlus LOGO partition (the bootloader's pictures): list, extract, replace one picture.

    oneplus-logo.py list LOGO.img
    oneplus-logo.py extract LOGO.img NAME OUT.png
    oneplus-logo.py replace [--move] LOGO.img NAME PICTURE.bgr OUT.img

The partition (16 MB on the OnePlus 7 Pro 5G) holds 51 pictures, one per 4 KB-aligned slot, each with a
4 KB header: "SPLASH!!", then at 0x20 width, height, data length and 1, the file name at 0x15c and a short
name at 0x19c. The data are (byte, count) pairs, count 1 to 255, running over the picture's BGR bytes from
the top left (runs cross row ends). The first header also holds, from 0x34 to 0x15c, a table of 74 slot
offsets: the other 50 pictures in order, then 24 header-only stubs for screen sizes the phone does not have.
The phone's screen (1440 x 3120) uses the wqhd_plus_ pictures; the boot logo is wqhd_plus_oneplus.

replace codes PICTURE.bgr (width x height x 3 bytes, blue green red, as `convert IN.png -depth 8 bgr:OUT`
writes) into NAME's slot. It refuses a picture too big for the slot unless --move is given: then everything
after the slot moves along (4 KB steps) and the table with it; nothing before it changes. Moving relies on
the bootloader (XBL's logo code, which has not been looked at) finding pictures through the table. The result is decoded again and checked against the input picture by picture
before it is written. Standard library only; it never touches a device.
"""
import struct
import sys
import zlib

MAGIC = b"SPLASH!!"
HDR = 0x1000
TABLE, TABLE_END = 0x34, 0x15c


def align(n):
    return (n + 0xfff) & ~0xfff


def pictures(d):
    """[(offset, name, width, height, length)], from the table."""
    if d[:8] != MAGIC:
        sys.exit("not a OnePlus LOGO image (no SPLASH!! at the start)")
    offs = [0] + [struct.unpack_from("<I", d, k)[0] for k in range(TABLE, TABLE_END, 4)]
    out = []
    for o in offs:
        if d[o:o + 8] != MAGIC:
            continue                                  # a header-only stub
        w, h, l, one = struct.unpack_from("<IIII", d, o + 0x20)
        name = d[o + 0x15c:o + 0x19c].split(b"\0")[0].decode()
        out.append((o, name, w, h, l))
    return out


def decode(data, w, h):
    out = bytearray()
    for k in range(0, len(data) - 1, 2):
        out += bytes((data[k],)) * data[k + 1]
    if len(out) != w * h * 3:
        sys.exit("picture decodes to %d bytes, not %d" % (len(out), w * h * 3))
    return bytes(out)


def encode(bgr):
    out = bytearray()
    i, n = 0, len(bgr)
    while i < n:
        v = bgr[i]
        j = i + 1
        while j < n and j - i < 255 and bgr[j] == v:
            j += 1
        out += bytes((v, j - i))
        i = j
    return bytes(out)


def png(path, w, h, bgr):
    rgb = bytearray(len(bgr))
    rgb[0::3], rgb[1::3], rgb[2::3] = bgr[2::3], bgr[1::3], bgr[0::3]
    raw = b"".join(b"\0" + bytes(rgb[y * w * 3:(y + 1) * w * 3]) for y in range(h))

    def chunk(t, b):
        return struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b) & 0xffffffff)
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def find(d, name):
    for p in pictures(d):
        if p[1] in (name, name + "_result.raw") or p[1].startswith(name + "_"):
            return p
    sys.exit("no picture named " + name)


def replace(d, name, bgr, move=False):
    o, full, w, h, l = find(d, name)
    if len(bgr) != w * h * 3:
        sys.exit("%s is %dx%d: the picture must be %d bytes, not %d" % (full, w, h, w * h * 3, len(bgr)))
    data = encode(bgr)
    old_slot, new_slot = align(HDR + l), align(HDR + len(data))
    delta = new_slot - old_slot
    if delta > 0 and not move:
        sys.exit("%s needs %d bytes, its slot holds %d: refusing to move the pictures after it (--move)"
                 % (full, len(data), old_slot - HDR))
    used = align(len(d.rstrip(b"\0")))                         # the end of the last stub
    if used + delta > len(d):
        sys.exit("no room: %d bytes past the end" % (used + delta - len(d)))
    hdr = bytearray(d[o:o + HDR])
    struct.pack_into("<I", hdr, 0x28, len(data))
    slot = bytes(hdr) + data + bytes(new_slot - HDR - len(data))
    out = bytearray(d[:o] + slot + d[o + old_slot:used] + bytes(len(d) - used - delta))
    assert len(out) == len(d)
    for k in range(TABLE, TABLE_END, 4):                          # the table, in the first header
        v = struct.unpack_from("<I", out, k)[0]
        if v > o:
            struct.pack_into("<I", out, k, v + delta)
    return bytes(out), full, delta


def stubs(d):
    offs = [struct.unpack_from("<I", d, k)[0] for k in range(TABLE, TABLE_END, 4)]
    return [d[o:o + HDR] for o in offs if d[o:o + 8] != MAGIC]


def check(before, after, full, bgr, delta):
    a, b = pictures(before), pictures(after)
    o = next(p[0] for p in a if p[1] == full)
    ta = [struct.unpack_from("<I", before, k)[0] for k in range(TABLE, TABLE_END, 4)]
    tb = [struct.unpack_from("<I", after, k)[0] for k in range(TABLE, TABLE_END, 4)]
    if tb != [v + delta if v > o else v for v in ta]:
        sys.exit("CHECK: the table is not the old one moved by %d after %#x" % (delta, o))

    def header(d, x):                                  # a header, without the table in the first one
        h = bytearray(d[x:x + HDR])
        if x == 0:
            h[TABLE:TABLE_END] = bytes(TABLE_END - TABLE)
        return bytes(h)
    if [p[1:4] for p in a] != [p[1:4] for p in b]:
        sys.exit("CHECK: the pictures' names or sizes changed")
    for (oa, na, w, h, la), (ob, nb, _, _, lb) in zip(a, b):
        pa = decode(before[oa + HDR:oa + HDR + la], w, h)
        pb = decode(after[ob + HDR:ob + HDR + lb], w, h)
        if nb == full:
            if pb != bgr:
                sys.exit("CHECK: %s does not decode to the new picture" % nb)
        elif pa != pb or header(before, oa) != header(after, ob):
            sys.exit("CHECK: %s changed" % nb)
    if stubs(before) != stubs(after) or len(stubs(after)) != 24:
        sys.exit("CHECK: the stubs changed")
    return len(b)


def main():
    move = "--move" in sys.argv
    args = [a for a in sys.argv if a != "--move"]
    if len(args) < 3:
        sys.exit(__doc__)
    cmd, d = args[1], open(args[2], "rb").read()
    if cmd == "list":
        for o, name, w, h, l in pictures(d):
            print("%#9x %5d x %-5d %7d  %s" % (o, w, h, l, name))
    elif cmd == "extract" and len(args) == 5:
        o, full, w, h, l = find(d, args[3])
        png(args[4], w, h, decode(d[o + HDR:o + HDR + l], w, h))
        print("wrote", args[4], "(%s, %dx%d)" % (full, w, h))
    elif cmd == "replace" and len(args) == 6:
        bgr = open(args[4], "rb").read()
        out, full, delta = replace(d, args[3], bgr, move)
        n = check(d, out, full, bgr, delta)
        open(args[5], "wb").write(out)
        print("replaced %s; the slots after it moved %+d bytes; all %d pictures and the stubs check" % (full, delta, n))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
