#!/usr/bin/python3
"""Turn the kernel trace recorded by qrtr-trace.sh into a summary and a list.

Reads the trace on standard input. Prints who talked to whom and how often,
then every packet in order with what could be decoded: the control command
and the service it names, or for data the QMI message type and number.

  qrtr-trace.sh show             (calls this)
  qrtr-trace-decode.py -q < t    summary only
  qrtr-trace-decode.py -x < t    also print what each data packet carries,
                                 in hex, as far as it was recorded
"""
import collections
import re
import sys

TYPES = {1: "DATA", 2: "HELLO", 3: "BYE", 4: "NEW_SERVER", 5: "DEL_SERVER", 6: "DEL_CLIENT",
         7: "RESUME_TX", 8: "EXIT", 9: "PING", 10: "NEW_LOOKUP", 11: "DEL_LOOKUP", 13: "DEL_PROC"}
QMI = {0: "request", 2: "response", 4: "indication"}
CTRL = 0xFFFFFFFE
LINE = re.compile(r"\s(\d+\.\d+): (qrtr_rx|qrtr_tx): \(.*?\) (.*)$")


def port(p):
    return "ctrl" if p in (CTRL, 0xFFFF) else str(p)


def fields(text):
    out = {}
    for k, v in re.findall(r"(\w+)=(\S+)", text):
        try:
            out[k] = int(v, 0)
        except ValueError:
            out[k] = None      # the kernel could not read that far
    return out


def rx(f):
    """Take a received packet's header apart, either layout. Returns
    (type, source node, source port, destination node, destination port,
    size, payload words) or None."""
    h = [f["h%d" % n] for n in range(128) if "h%d" % n in f]
    if not h or h[0] is None:
        return None
    ver = h[0] & 0xFF
    if ver == 1 and None not in h[:8]:
        return h[1], h[2], h[3], h[6], h[7], h[5], h[8:]
    if ver == 3 and None not in h[:4]:
        optlen = h[0] >> 24
        words = h[4 + optlen // 4:] if optlen % 4 == 0 else []
        sport, dport = h[2] >> 16, h[3] >> 16
        return ((h[0] >> 8) & 0xFF, h[2] & 0xFFFF, CTRL if sport == 0xFFFE else sport,
                0xFFFFFFFF if h[3] & 0xFFFF == 0xFFFF else h[3] & 0xFFFF, CTRL if dport == 0xFFFE else dport,
                h[1], words)
    return None


def main():
    quiet = "-q" in sys.argv
    rows = []
    for line in sys.stdin:
        m = LINE.search(line)
        if not m:
            continue
        rows.append((float(m.group(1)), m.group(2), fields(m.group(3))))
    if not rows:
        print("nothing recorded")
        return
    t0 = rows[0][0]
    pairs = collections.Counter()
    strays = collections.Counter()
    talk = collections.Counter()
    out = []
    for t, ev, f in rows:
        note = ""
        if ev == "qrtr_rx":
            way = "in "
            d = rx(f)
            if d is None:
                out.append("%9.3fs  in   not decoded: %s" % (t - t0, f))
                continue
            typ_n, snode, sport, dnode, dport, size, w = d
            w = [x for x in w if x is not None]
            if typ_n == 1 and len(w) >= 2:
                kind = w[0] & 0xFF
                msg = ((w[0] >> 24) & 0xFF) | ((w[1] & 0xFF) << 8)
                note = "QMI %s, message %#06x, %d bytes" % (QMI.get(kind, "type %d" % kind), msg, size)
                talk[(snode, sport, dnode, dport)] += 1
                if "-x" in sys.argv:
                    raw = b"".join(x.to_bytes(4, "little") for x in w)[:size]
                    note += "\n" + "\n".join("%14s%04x  %s" % ("", i, raw[i:i + 16].hex(" ")) for i in range(0, len(raw), 16))
            elif typ_n in (4, 5) and len(w) >= 5:
                note = "service %d, version %d, instance %d, on %d:%d" % (w[1], w[2] & 0xFF, w[2] >> 8, w[3], w[4])
            elif typ_n in (6, 7) and len(w) >= 3:
                note = "client %d:%d" % (w[1], w[2])
            if dnode not in (1, 0xFFFFFFFF):
                strays[(snode, dnode, TYPES.get(typ_n, typ_n))] += 1
                note += "   <- NOT FOR THE PHONE"
        else:
            way = "out"
            typ_n, snode, sport, dnode, dport = (f.get(k) for k in ("type", "snode", "sport", "dnode", "dport"))
            if typ_n == 1:
                talk[(snode, sport, dnode, dport)] += 1
        typ = TYPES.get(typ_n, "type %s" % typ_n)
        pairs[(way, snode, dnode, typ)] += 1
        out.append("%9.3fs  %s  %-11s %-10s -> %-10s %s" % (
            t - t0, way, typ, "%s:%s" % (snode, port(sport)),
            "%s:%s" % ("all" if dnode == 0xFFFFFFFF else dnode, port(dport)), note))

    print("%d packets over %.1f s" % (len(rows), rows[-1][0] - t0))
    print("\nby direction, source node, destination node and type:")
    for (way, s, d, typ), n in sorted(pairs.items(), key=lambda kv: (kv[0][0], str(kv[0][1]), str(kv[0][2]), kv[0][3])):
        print("  %s  node %-4s -> node %-5s %-11s %5d" % (way, s, "all" if d == 0xFFFFFFFF else d, typ, n))
    print("\ndata conversations (source -> destination, packets):")
    for (sn, sp, dn, dp), n in sorted(talk.items(), key=str):
        print("  %s:%s -> %s:%s  %d" % (sn, port(sp), dn, port(dp), n))
    print("\narrived for a node other than the phone: %d" % sum(strays.values()))
    for (s, d, typ), n in sorted(strays.items(), key=str):
        print("  node %s -> node %s  %-11s %5d" % (s, d, typ, n))
    if not quiet:
        print("\nin order:")
        print("\n".join(out))


if __name__ == "__main__":
    main()
