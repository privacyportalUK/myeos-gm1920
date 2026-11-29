#!/usr/bin/python3
"""List the services the kernel's QRTR name service knows about, by node.

QRTR is the message router between the processors in a Qualcomm phone. Each
processor is a node and announces the services it offers. On this phone node
0 is the SM8150's own modem; the phone itself is node 1. A 5G modem that has
joined shows up as one more node.

  qrtr-lookup.py            every service
  qrtr-lookup.py --nodes    one line per node

Only asks the name service; sends nothing to any modem.
"""
import socket
import struct
import sys

CTRL_PORT = 0xFFFFFFFE
NEW_SERVER, NEW_LOOKUP = 4, 10
# Service numbers as used by Qualcomm's QMI; not exhaustive.
NAMES = {0: "CTL", 1: "WDS (data)", 2: "DMS (device)", 3: "NAS (network)", 4: "QOS", 5: "WMS (SMS)",
         6: "PDS", 7: "AUTH", 8: "AT", 9: "VOICE", 10: "CAT2", 11: "UIM (SIM)", 12: "PBM", 14: "RMTFS",
         15: "test", 16: "LOC", 17: "SAR", 18: "IMSS", 19: "ADC", 20: "CSD", 21: "MFS", 22: "TIME", 23: "TS",
         24: "TMD (thermal)", 26: "WDA", 29: "CSVT", 31: "IMSP", 32: "IMSVT", 33: "IMSA", 34: "COEX",
         36: "PDC", 41: "RFRPE", 42: "DSD", 43: "SSCTL", 48: "DFS", 49: "IPA", 64: "SERVREG locator",
         66: "SERVREG notifier", 69: "WLFW (Wi-Fi)", 224: "CAT", 225: "RMS", 226: "OMA", 4096: "TFTP"}


def lookup():
    s = socket.socket(socket.AF_QIPCRTR, socket.SOCK_DGRAM)
    s.settimeout(3)
    node, _ = s.getsockname()
    s.sendto(struct.pack("<5I", NEW_LOOKUP, 0, 0, 0, 0), (node, CTRL_PORT))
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
        found.append((n, service, instance & 0xFF, instance >> 8, port))
    return node, sorted(found)


def main():
    local, found = lookup()
    nodes = {}
    for n, service, version, instance, port in found:
        nodes.setdefault(n, []).append((service, version, instance, port))
    if "--nodes" in sys.argv:
        for n in sorted(nodes):
            print("node %d%s: %d services" % (n, " (this phone)" if n == local else "", len(nodes[n])))
        return
    for n in sorted(nodes):
        print("node %d%s: %d services" % (n, " (this phone)" if n == local else "", len(nodes[n])))
        for service, version, instance, port in nodes[n]:
            print("  service %5d  version %3d  instance %3d  port %5d  %s" % (
                service, version, instance, port, NAMES.get(service, "")))


if __name__ == "__main__":
    main()
