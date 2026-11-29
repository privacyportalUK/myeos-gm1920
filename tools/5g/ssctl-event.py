#!/usr/bin/python3
"""Tell one processor that another has started or stopped.

  ssctl-event.py list
  ssctl-event.py NODE NAME EVENT

Every processor in a Qualcomm phone has a "subsystem control" service
(SSCTL). The kernel uses it to tell each running processor when another one
starts or stops; mainline does so for the processors it starts itself
(qcom_sysmon). It does not know the 5G modem, so nothing tells the main
modem that the 5G modem is up, or the 5G modem that the main modem is.
Android's kernel sends both. This sends such a notice by hand.

NODE is the QRTR node to tell (0 is the main modem, 2 the 5G modem's first
node), NAME the processor the notice is about as Android names it ("esoc0"
for the 5G modem, "modem" for the main one), EVENT one of before-powerup,
after-powerup, before-shutdown, after-shutdown. Run as root on the phone.
"""
import socket
import struct
import sys

CTRL_PORT = 0xFFFFFFFE
NEW_SERVER, NEW_LOOKUP = 4, 10
SSCTL = 43
SUBSYS_EVENT = 0x23
EVENTS = {"before-powerup": 0, "after-powerup": 1, "before-shutdown": 2, "after-shutdown": 3}


def services():
    s = socket.socket(socket.AF_QIPCRTR, socket.SOCK_DGRAM)
    s.settimeout(3)
    node, _ = s.getsockname()
    s.sendto(struct.pack("<5I", NEW_LOOKUP, SSCTL, 0, 0, 0), (node, CTRL_PORT))
    found = []
    while True:
        data, _ = s.recvfrom(4096)
        if len(data) < 20:
            continue
        cmd, service, instance, n, port = struct.unpack_from("<5I", data)
        if cmd != NEW_SERVER:
            continue
        if not (service or instance or n or port):
            break
        if service == SSCTL:
            found.append((n, instance >> 8, instance & 0xFF, port))
    s.close()
    return sorted(found)


def main():
    found = services()
    if len(sys.argv) == 2 and sys.argv[1] == "list":
        for n, instance, version, port in found:
            print("node %d: SSCTL instance %d, version %d, port %d" % (n, instance, version, port))
        return
    if len(sys.argv) != 4 or sys.argv[3] not in EVENTS:
        print(__doc__)
        sys.exit(2)
    node, name, event = int(sys.argv[1]), sys.argv[2].encode(), EVENTS[sys.argv[3]]
    ports = [p for n, _i, _v, p in found if n == node]
    if not ports:
        print("node %d has no SSCTL service" % node)
        sys.exit(1)
    # subsystem name, event, and "forced" as the kernel sends it
    body = struct.pack("<BHB", 0x01, 1 + len(name), len(name)) + name
    body += struct.pack("<BHI", 0x02, 4, event)
    body += struct.pack("<BHI", 0x10, 4, 0)
    msg = struct.pack("<BHHH", 0, 1, SUBSYS_EVENT, len(body)) + body
    s = socket.socket(socket.AF_QIPCRTR, socket.SOCK_DGRAM)
    s.settimeout(5)
    s.sendto(msg, (node, ports[0]))
    try:
        while True:
            data, _ = s.recvfrom(4096)
            kind, _txn, mid, _ln = struct.unpack_from("<BHHH", data)
            if kind == 2 and mid == SUBSYS_EVENT:
                break
    except socket.timeout:
        print("node %d did not answer" % node)
        sys.exit(1)
    result = error = None
    pos = 7
    while pos + 3 <= len(data):
        t, ln = struct.unpack_from("<BH", data, pos)
        if t == 0x02 and ln == 4:
            result, error = struct.unpack_from("<HH", data, pos + 3)
        pos += 3 + ln
    print("node %d told that %s is %s: %s" % (node, sys.argv[2], sys.argv[3],
          "accepted" if result == 0 else "refused, result %s error %s" % (result, error)))


if __name__ == "__main__":
    main()
