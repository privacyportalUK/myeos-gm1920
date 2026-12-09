#!/usr/bin/python3
"""ssc-watch.py [--types a,b] [--secs N] [--poll] [--stream HZ] [--selftest]: what the
sensor hub's proximity sensors are and what they read, raw value included.

Why: iio-sensor-proxy and ssccli only say "near" or "far". The sensor hub's
proximity event also carries the raw reading the decision was made from, and
that is what tells a sensor that sees nothing (its light has no power, the
reading never moves) from one that sees something below its thresholds.

The sensor hub's client service (QMI service 400) is spoken to straight over
QRTR, beside iio-sensor-proxy: every sensor of each data type is looked up,
its attributes are printed (name, vendor, type, whether it reports on change),
then each is asked for its events for --secs seconds. A sensor that reports
on change says its reading once and then only when near turns to far or back;
--poll switches the sensor off and asks again every second, which makes it
say its reading afresh, so the raw reading is seen as it moves (a line is
printed when it moves by more than 2 or near/far changes). --stream
asks for samples at HZ as well, for a driver that takes that.

Run as root. --selftest checks the message handling against made-up messages.
"""
import select
import socket
import struct
import sys
import time

SERVICE = 400
CTRL_PORT = 0xFFFFFFFE
REQUEST, REPORT_SMALL, REPORT_JUMBO = 0x20, 0x21, 0x22

LOOKUP = (0xABABABABABABABAB, 0xABABABABABABABAB)
SUID_REQ, SUID_EVENT = 512, 768
ATTR_REQ, ATTR_EVENT, ERROR_EVENT = 1, 128, 130
SENSOR_CONFIG, ON_CHANGE_CONFIG = 513, 514
DISABLE = 10
PHYSICAL_CONFIG = 768        # from a sensor; from the lookup it is the list of sensors
PROXIMITY_EVENT, PROXIMITY_RECURRENT = 769, 1031

ATTRS = {0: "name", 1: "vendor", 2: "type", 3: "available", 4: "version", 6: "rates",
         13: "interrupt driven", 16: "stream type", 18: "hardware id", 21: "physical"}
STREAM = {0: "streaming", 1: "on change", 2: "single output"}


def varint(n):
    out = b""
    while True:
        low, n = n & 0x7F, n >> 7
        out += bytes([low | (0x80 if n else 0)])
        if not n:
            return out


def key(field, wire):
    return varint(field << 3 | wire)


def f_bytes(field, data):
    return key(field, 2) + varint(len(data)) + data


def f_varint(field, n):
    return key(field, 0) + varint(n)


def f_fixed32(field, n):
    return key(field, 5) + struct.pack("<I", n)


def f_fixed64(field, n):
    return key(field, 1) + struct.pack("<Q", n)


def read_varint(data, i):
    n = shift = 0
    while True:
        b = data[i]
        i += 1
        n |= (b & 0x7F) << shift
        shift += 7
        if not b & 0x80:
            return n, i


def fields(data):
    """A protobuf message as [(field, wire type, value)]"""
    out, i = [], 0
    while i < len(data):
        k, i = read_varint(data, i)
        field, wire = k >> 3, k & 7
        if wire == 0:
            value, i = read_varint(data, i)
        elif wire == 1:
            value, i = data[i:i + 8], i + 8
        elif wire == 2:
            n, i = read_varint(data, i)
            value, i = data[i:i + n], i + n
        elif wire == 5:
            value, i = data[i:i + 4], i + 4
        else:
            raise ValueError("wire type %d" % wire)
        out.append((field, wire, value))
    return out


def first(msg, field, default=None):
    for f, _w, v in msg:
        if f == field:
            return v
    return default


def suid_bytes(suid):
    return f_fixed64(1, suid[0]) + f_fixed64(2, suid[1])


def suid_of(data):
    msg = fields(data)
    return (struct.unpack("<Q", first(msg, 1))[0], struct.unpack("<Q", first(msg, 2))[0])


def request(suid, msg_id, payload=None):
    """A request to one sensor, as the QMI message's body"""
    std = f_bytes(2, payload) if payload is not None else b""
    proto = (f_bytes(1, suid_bytes(suid)) + f_fixed32(2, msg_id)
             + f_bytes(3, f_varint(1, 1) + f_varint(2, 0))      # for the main processor, waking it
             + f_bytes(4, std))
    return struct.pack("<BHH", 0x01, len(proto) + 2, len(proto)) + proto + struct.pack("<BHB", 0x10, 1, 1)


def tlvs(data):
    out, i = {}, 0
    while i + 3 <= len(data):
        t, n = struct.unpack_from("<BH", data, i)
        out[t] = data[i + 3:i + 3 + n]
        i += 3 + n
    return out


def events(body):
    """A report's sensor and its events: (suid, [(msg id, timestamp, payload)])"""
    got = tlvs(body)
    raw = got.get(0x02, b"")
    if len(raw) < 2:
        return None, []
    n = struct.unpack_from("<H", raw)[0]
    msg = fields(raw[2:2 + n])
    suid = suid_of(first(msg, 1))
    out = []
    for f, _w, v in msg:
        if f == 2:
            e = fields(v)
            out.append((struct.unpack("<I", first(e, 1))[0], struct.unpack("<Q", first(e, 2))[0], first(e, 3, b"")))
    return suid, out


def attr_value(data):
    """An attribute's value as a short text"""
    out = []
    for f, _w, v in fields(data):
        if f != 1:
            continue
        for g, _w2, x in fields(v):
            if g == 1:
                out.append("[" + attr_value(x) + "]")
            elif g == 2:
                out.append(x.decode("utf-8", "replace"))
            elif g == 3:
                out.append("%g" % struct.unpack("<f", x)[0])
            elif g == 4:
                out.append("%d" % struct.unpack("<q", x)[0])
            elif g == 5:
                out.append("yes" if x else "no")
    return " ".join(out)


def attributes(payload):
    out = {}
    for f, _w, v in fields(payload):
        if f == 1:
            a = fields(v)
            out[first(a, 1)] = attr_value(first(a, 2, b""))
    return out


def proximity(payload):
    msg = fields(payload)
    return first(msg, 1, 0), first(msg, 2, 0), first(msg, 3, 0)


class Hub:
    def __init__(self):
        self.sock = socket.socket(socket.AF_QIPCRTR, socket.SOCK_DGRAM)
        self.addr = self._lookup()
        self.txn = 0
        if self.addr is None:
            raise OSError("no sensor hub client service")

    def _lookup(self):
        node, _port = self.sock.getsockname()
        self.sock.sendto(struct.pack("<IIIII", 10, SERVICE, 0, 0, 0), (node, CTRL_PORT))
        while True:
            r, _, _ = select.select([self.sock], [], [], 3)
            if not r:
                return None
            data, _addr = self.sock.recvfrom(4096)
            if len(data) < 20:
                continue
            cmd, svc, _inst, snode, sport = struct.unpack_from("<IIIII", data)
            if cmd != 4:
                continue
            if svc == SERVICE:
                return (snode, sport)
            if svc == 0 and snode == 0 and sport == 0:
                return None

    def send(self, suid, msg_id, payload=None):
        body = request(suid, msg_id, payload)
        self.txn = self.txn % 0xFFFF + 1
        self.sock.sendto(struct.pack("<BHHH", 0, self.txn, REQUEST, len(body)) + body, self.addr)

    def reports(self, secs):
        """Every report for secs seconds: (suid, msg id, timestamp, payload)"""
        end = time.time() + secs
        while True:
            left = end - time.time()
            if left <= 0:
                return
            r, _, _ = select.select([self.sock], [], [], left)
            if not r:
                return
            data, _addr = self.sock.recvfrom(65536)
            if len(data) < 7:
                continue
            kind, _txn, msg, _n = struct.unpack_from("<BHHH", data)
            if kind == 2:
                got = tlvs(data[7:])
                res = struct.unpack("<HH", got[2]) if len(got.get(2, b"")) == 4 else (0, 0)
                if res != (0, 0):
                    print("the sensor hub refused a request: result %d error %d" % res, flush=True)
                continue
            if kind != 4 or msg not in (REPORT_SMALL, REPORT_JUMBO):
                continue
            suid, evs = events(data[7:])
            for msg_id, ts, payload in evs:
                yield suid, msg_id, ts, payload


def stamp():
    return time.strftime("%H:%M:%S")


def main(argv):
    types, secs, stream, poll = ["proximity"], 20, 0, False
    i = 0
    while i < len(argv):
        if argv[i] == "--types":
            types = argv[i + 1].split(",")
            i += 2
        elif argv[i] == "--secs":
            secs = int(argv[i + 1])
            i += 2
        elif argv[i] == "--poll":
            poll = True
            i += 1
        elif argv[i] == "--stream":
            stream = float(argv[i + 1])
            i += 2
        else:
            print(__doc__)
            return 2
    hub = Hub()
    for t in types:
        hub.send(LOOKUP, SUID_REQ, f_bytes(1, t.encode()) + f_varint(2, 0) + f_varint(3, 0))
    names, found = {}, []
    types_left, attrs_left = set(types), set()
    for suid, msg_id, _ts, payload in hub.reports(3):
        if msg_id == SUID_EVENT:
            msg = fields(payload)
            t = first(msg, 1, b"").decode()
            ids = [suid_of(v) for f, _w, v in msg if f == 2]
            types_left.discard(t)
            if not poll or not ids:
                print("%s: %d sensor%s" % (t, len(ids), "" if len(ids) == 1 else "s"), flush=True)
            for s in ids:
                if s not in names:
                    names[s] = "%s #%d" % (t, len([n for n in names.values() if n.startswith(t + " #")]) + 1)
                    found.append(s)
                    if not poll:
                        attrs_left.add(s)
                        hub.send(s, ATTR_REQ, b"")
        elif msg_id == ATTR_EVENT and suid in attrs_left:
            attrs_left.discard(suid)
            a = attributes(payload)
            text = ", ".join("%s: %s" % (ATTRS[k], STREAM.get(int(v), v) if k == 16 and v.lstrip("-").isdigit() else v)
                             for k, v in sorted(a.items()) if k in ATTRS)
            print("%s  %s" % (names[suid], text), flush=True)
        if not types_left and not attrs_left:
            break
    if not found:
        print("no sensor of these types")
        return 1
    for s in found:
        hub.send(s, ON_CHANGE_CONFIG)
        if stream:
            hub.send(s, SENSOR_CONFIG, key(1, 5) + struct.pack("<f", stream))
    print("%s watching for %d s" % (stamp(), secs), flush=True)
    last, shown = {}, {}
    end = time.time() + secs
    while time.time() < end:
        for suid, msg_id, _ts, payload in hub.reports(min(1, max(0.05, end - time.time())) if poll else secs):
            name = names.get(suid, "another sensor")
            if msg_id in (PROXIMITY_EVENT, PROXIMITY_RECURRENT):
                near, raw, status = proximity(payload)
                line = "%s raw %d" % ("NEAR" if near else "far", raw)
                if poll:
                    was = shown.get(suid)
                    if was is not None and was[0] == near and abs(was[1] - raw) <= 2:
                        continue
                    shown[suid] = (near, raw)
                elif msg_id == PROXIMITY_RECURRENT and last.get(suid) == line:
                    continue
                last[suid] = line
                print("%s %s: %s%s" % (stamp(), name, line, " (sample)" if msg_id == PROXIMITY_RECURRENT else ""), flush=True)
            elif msg_id == ERROR_EVENT:
                print("%s %s: error %d" % (stamp(), name, first(fields(payload), 1, 0)), flush=True)
            elif msg_id not in (ATTR_EVENT, PHYSICAL_CONFIG):
                print("%s %s: message %d, %s" % (stamp(), name, msg_id, payload[:24].hex()), flush=True)
        if not poll:
            break
        for s in found:
            hub.send(s, DISABLE)
        time.sleep(0.15)
        for s in found:
            hub.send(s, ON_CHANGE_CONFIG)
    print("%s end" % stamp(), flush=True)
    return 0


def selftest():
    checks = []

    def check(what, ok):
        checks.append(ok)
        print("%s %s" % ("ok  " if ok else "FAIL", what))

    check("a varint over one byte", varint(300) == b"\xac\x02" and read_varint(b"\xac\x02", 0) == (300, 2))
    suid = (0x1122334455667788, 0x99AABBCCDDEEFF00)
    body = request(suid, ON_CHANGE_CONFIG)
    got = tlvs(body)
    n = struct.unpack_from("<H", got[1])[0]
    msg = fields(got[1][2:2 + n])
    check("a request names its sensor", suid_of(first(msg, 1)) == suid)
    check("a request carries its message number", struct.unpack("<I", first(msg, 2))[0] == ON_CHANGE_CONFIG)
    check("a request asks for large reports", got[0x10] == b"\x01")
    check("a request's length field fits its body", n == len(got[1]) - 2)
    look = fields(first(fields(tlvs(request(LOOKUP, SUID_REQ, f_bytes(1, b"proximity")))[1][2:]), 4))
    check("a lookup carries the data type", first(fields(first(look, 2)), 1) == b"proximity")
    event = f_fixed32(1, PROXIMITY_EVENT) + f_fixed64(2, 5) + f_bytes(3, f_varint(1, 1) + f_varint(2, 731) + f_varint(3, 3))
    proto = f_bytes(1, suid_bytes(suid)) + f_bytes(2, event)
    report = struct.pack("<BHQ", 1, 8, 7) + struct.pack("<BHH", 2, len(proto) + 2, len(proto)) + proto
    s, evs = events(report)
    check("a report names its sensor", s == suid)
    check("a report's event is read", len(evs) == 1 and evs[0][0] == PROXIMITY_EVENT and evs[0][1] == 5)
    check("near, raw value and status are read", proximity(evs[0][2]) == (1, 731, 3))
    check("a far event without fields reads as far, 0", proximity(b"") == (0, 0, 0))
    value = f_bytes(1, f_bytes(2, b"stk_stk2232"))
    attrs = f_bytes(1, f_varint(1, 0) + f_bytes(2, value)) + f_bytes(1, f_varint(1, 16) + f_bytes(2, f_bytes(1, key(4, 1) + struct.pack("<q", 1))))
    a = attributes(attrs)
    check("a text attribute is read", a.get(0) == "stk_stk2232")
    check("a number attribute is read", a.get(16) == "1")
    check("an empty report has no events", events(b"") == (None, []))
    print("%d of %d checks passed" % (sum(checks), len(checks)))
    return 0 if all(checks) else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        sys.exit(selftest())
    sys.exit(main(sys.argv[1:]))
