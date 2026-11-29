#!/usr/bin/python3
"""Record QRTR packets from the first moment of a boot.

Some exchanges happen once, seconds after the phone starts, before anyone
can log in: the main modem introducing itself to the phone's IPA service is
one. This puts a probe on the kernel command line of a boot image, so the
kernel records every QRTR packet it receives from the start, and decodes
the result.

  qrtr-boot-trace.py image IN.img OUT.img    add the probe to a boot image
                                             (start OUT.img with fastboot boot)
  qrtr-boot-trace.py save FILE               after that boot, as root: save
                                             the recording and remove the probe
  qrtr-boot-trace.py show FILE [PORT]        the QMI messages in it, all or
                                             those sent to one port

The probe records, for each packet: source node and port, destination port
and the first 20 bytes it carries. The bootloader only passes on the first
512 bytes of options, which is why it is no more.
"""
import os
import re
import struct
import sys

T = "/sys/kernel/tracing"
FIELDS = (("s", 8), ("q", 12), ("p", 28), ("a", 32), ("b", 36), ("c", 40), ("d", 44), ("e", 48))
# x1 is the second argument of qrtr_endpoint_post(): the packet. A probe on
# a module that is not loaded yet cannot use argument names.
PROBE = "kprobe_event=p:q,qrtr:qrtr_endpoint_post," + ",".join("%s=+%d(%%x1):x32" % f for f in FIELDS)
# Naming any event makes the kernel give the trace buffer its full size at
# boot; with the probe alone it stays at one page per processor.
EXTRA = " " + PROBE + " trace_event=power:suspend_resume"
KINDS = {0: "request", 2: "response", 4: "indication"}


def image(src, dst):
    img = bytearray(open(src, "rb").read())
    assert img[:8] == b"ANDROID!", "not an Android boot image"
    cmdline = bytes(img[64:576]).rstrip(b"\0").decode()
    if "kprobe_event=" in cmdline:
        sys.exit("that image already has a probe")
    new = (cmdline + EXTRA).encode()
    if len(new) >= 512:
        sys.exit("no room: the options would be %d bytes" % len(new))
    img[64:576] = new + b"\0" * (512 - len(new))
    open(dst, "wb").write(img)
    print("wrote %s: kernel options now %d bytes" % (dst, len(new)))


def save(path):
    open(path, "w").write(open(T + "/trace").read())
    for f, v in (("events/kprobes/q/enable", "0"), ("events/power/suspend_resume/enable", "0"), ("trace", "")):
        try:
            open("%s/%s" % (T, f), "w").write(v + "\n")
        except OSError:
            pass
    try:
        # not open(..., "a"): Python seeks to the end first, which tracefs refuses
        fd = os.open(T + "/kprobe_events", os.O_WRONLY | os.O_APPEND)
        os.write(fd, b"-:q\n")
        os.close(fd)
        print("saved to %s, probe removed" % path)
    except OSError as e:
        print("saved to %s, but the probe is still there: %s" % (path, e))


def show(path, port=None):
    n = shown = 0
    first = last = None
    for line in open(path):
        m = re.search(r"\s(\d+\.\d+): q: \(.*?\) (.*)$", line)
        if not m:
            continue
        n += 1
        t = float(m.group(1))
        first = t if first is None else first
        last = t
        f = dict((k, int(v, 16)) for k, v in re.findall(r"(\w)=0x([0-9a-f]+)", m.group(2)))
        if len(f) < len(FIELDS) or f["p"] in (0xFFFFFFFE, 0xFFFF):
            continue
        if port is not None and f["p"] != port:
            continue
        raw = struct.pack("<5I", f["a"], f["b"], f["c"], f["d"], f["e"])
        kind, msg, length = raw[0], raw[3] | raw[4] << 8, raw[5] | raw[6] << 8
        if kind not in KINDS:
            continue
        tlvs = []
        i = 7
        while i + 3 <= min(len(raw), 7 + length):
            tlen = raw[i + 1] | raw[i + 2] << 8
            val = raw[i + 3:i + 3 + tlen]
            tlvs.append("%#04x=%s%s" % (raw[i], val.hex(), "" if len(val) == tlen else "..."))
            i += 3 + tlen
        shown += 1
        print("%8.2f s  %u:%u -> port %u  %-10s message %#06x, %4d bytes: %s" % (
            t, f["s"], f["q"], f["p"], KINDS[kind], msg, length, "  ".join(tlvs)))
    if n:
        print("%d packets recorded from %.2f s to %.2f s; %d shown" % (n, first, last, shown))
    else:
        print("no packets in %s" % path)


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 3 and a[0] == "image":
        image(a[1], a[2])
    elif len(a) == 2 and a[0] == "save":
        save(a[1])
    elif len(a) in (2, 3) and a[0] == "show":
        show(a[1], int(a[2]) if len(a) == 3 else None)
    else:
        sys.exit(__doc__)
