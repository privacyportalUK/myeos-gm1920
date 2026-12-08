#!/usr/bin/python3
"""Read the main modem's diagnostic log over QRTR, doing the phone's side of
Qualcomm's diag protocol itself.

  diag-direct.py SECONDS [OUT.bin] [--port N] [--logs CODE,CODE]

With this modem diag-router (qcom-diag) never gets past the hello, so no log
comes through it. This takes the phone's part as Android's diag driver does
(OnePlus's kernel for this phone, drivers/char/diag; docs/5G.md, fifteenth
step):

  - serves the diag control, data and DCI channels for the modem (QRTR
    service 4097, instances 0, 2 and 4);
  - answers the modem's feature mask with Android's (diag-id support
    included), gives each process the modem names a diag id, and once its
    "root" process (msm/modem/root_pd) has one, sends a log mask and
    real-time mode. The modem then reports its command ranges, log and
    message ranges and build masks, and from then on sends what is switched
    on: logs, and debug messages if diag-send.py switches them on;
  - prints the logs it knows (LTE RRC and NAS) as they come and writes every
    packet to OUT.bin: log code, length, payload for logs; 0xffff, length,
    the packet for anything else (debug messages, events). Data packets come
    framed (0x7e, version 1, length, packet, 0x7e) and wrapped in a
    multi-radio header (0x98, 3 spare bytes, subscription) that is taken off.
    OUT.bin holds identities of the SIM, the phone and the cells as the
    network sent them: keep it on the phone.

The modem holds on to the control server it met first, so this has to run
when the modem starts: as a service before rmtfs, for one boot
(diag-direct-boot.service), with diag-router not started. --port N sends the
first feature mask to a known control port at once instead of waiting.

--logs CODE,CODE asks for more logs than the LTE and NR ones, of any
equipment id (the top four bits of a code): 0x156E is the IMS log of every
SIP message, the call signalling with the network (sip-log-boot.service,
sip-log.py, docs/CALLS.md). Of a SIP message only its first line is printed,
digits as "d".

Every packet from the modem is also printed raw (data ones only the first
few). For experiments, a datagram written to /run/diag-direct.sock is sent
to the modem's control channel as it is (diag-send.py). Sends never block: a
modem that stops taking control messages is reported, not waited for. Stop
it with SIGTERM or SIGINT; the masks are cleared and the files closed.
Reads only. Run as root on the phone.
"""
import importlib.util
import os
import re
import select
import socket
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("diagcap", os.path.join(HERE, "diag-capture.py"))
diagcap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(diagcap)

AF_QIPCRTR = 42
QRTR_PORT_CTRL = 0xFFFFFFFE
NEW_SERVER, DEL_SERVER = 4, 5
DIAG_SERVICE = 4097
MODEM_NODE = 0

# Control messages (Qualcomm's diag: diagfwd_cntl.h)
REGISTER, DIAG_MODE, FEATURE_MASK, LOG_MASK, BUFFERING = 1, 3, 8, 9, 17
CNTL_NAMES = {1: "register commands", 3: "diag mode", 8: "feature mask", 9: "log mask",
              10: "event mask", 11: "message mask", 12: "number of presets", 17: "buffering mode",
              23: "log range report", 24: "message range report", 27: "deregister",
              29: "DCI handshake", 30: "PD status", 31: "time sync", 33: "diag id"}
DIAG_ID = 33
# The mask Android's diag driver sends (diagfwd_cntl.c): FEATURE_MASK_SUPPORT
# (0), LOG_ON_DEMAND_APPS (2), REQ_RSP (4), APPS_HDLC_ENCODE (6), STM (9),
# MASK_CENTRALIZATION (11), SOCKETS (13), DCI_EXTENDED_HEADER (14), DIAGID (15)
AP_FEATURES = 0x0000EA55
LOG_LAST_ITEM = 0xA00          # enough for NR's 0xB8xx codes; the modem truncates


def publish(sock, version, instance=0):
    node, port = sock.getsockname()
    pkt = struct.pack("<5I", NEW_SERVER, DIAG_SERVICE, instance << 8 | version, node, port)
    sock.sendto(pkt, (node, QRTR_PORT_CTRL))


def cntl_packets(data):
    """Split a datagram into control messages: (id, payload)"""
    p = 0
    while p + 8 <= len(data):
        cmd, ln = struct.unpack("<II", data[p:p + 8])
        yield cmd, data[p + 8:p + 8 + ln]
        p += 8 + ln


def data_packets(data):
    """Diag packets from the data channel: framed 0x7e, version 1, length,
    payload, 0x7e when the phone does the HDLC work; HDLC otherwise"""
    p = 0
    if data[:1] == b"\x7e" and data[1:2] == b"\x01":
        while p + 4 <= len(data) and data[p] == 0x7E:
            ln = struct.unpack("<H", data[p + 2:p + 4])[0]
            yield data[p + 4:p + 4 + ln]
            p += 5 + ln
        return
    # HDLC: 0x7d escapes, 0x7e ends, two bytes of CRC before it
    frame, esc = bytearray(), False
    for b in data:
        if esc:
            frame.append(b ^ 0x20)
            esc = False
        elif b == 0x7D:
            esc = True
        elif b == 0x7E:
            if len(frame) > 2:
                yield bytes(frame[:-2])
            frame = bytearray()
        else:
            frame.append(b)


def log_mask_msgs(codes, enable):
    """One control message for each equipment id among the codes: the id is a
    code's top four bits (0xB LTE and NR, 0x1 the common ones, IMS among them)"""
    msgs = []
    for equip in sorted({c >> 12 for c in codes}):
        n = LOG_LAST_ITEM + 1
        mask = bytearray((n + 7) // 8)
        if enable:
            for c in codes:
                if c >> 12 == equip and (c & 0xFFF) < n:
                    mask[(c & 0xFFF) // 8] |= 1 << ((c & 0xFFF) % 8)
        status = 3 if enable else 1             # mask valid / all disabled
        body = struct.pack("<BBBII", 1, status, equip, LOG_LAST_ITEM, len(mask)) + bytes(mask)
        msgs.append(struct.pack("<II", LOG_MASK, len(body)) + body)
    return msgs


SIP_START = re.compile(rb"((?:INVITE|ACK|BYE|CANCEL|OPTIONS|REGISTER|PRACK|SUBSCRIBE|NOTIFY|PUBLISH|INFO|REFER|"
                       rb"MESSAGE|UPDATE) [^\r\n]{0,120}SIP/2\.0|SIP/2\.0 [0-9]{3}[^\r\n]{0,40})")


def describe(code, payload):
    """One line for a log: a SIP message's first line with its digits hidden,
    anything else as diag-capture.py names it"""
    if code == 0x156E:
        m = SIP_START.search(payload)
        if not m:
            return "0x156e IMS SIP message, %d bytes" % len(payload)
        line = m.group(1).decode("ascii", "replace")
        if line.startswith("SIP/2.0 "):
            return "0x156e SIP " + line[8:]
        return "0x156e SIP " + re.sub(r"[0-9]", "d", line)
    return diagcap.describe(code, payload)


def diag_mode_msg(real_time):
    body = struct.pack("<9I", 1, 1 if real_time else 0, 1 if real_time else 0, 0, 0, 0, 0, 0, 0)
    return struct.pack("<II", DIAG_MODE, len(body)) + body


def buffering_msg():
    body = struct.pack("<IBB", 1, 1, 0)     # version 1, stream 1, streaming
    return struct.pack("<II", BUFFERING, len(body)) + body


def feature_msg():
    mask = struct.pack("<I", AP_FEATURES)
    body = struct.pack("<I", len(mask)) + mask
    return struct.pack("<II", FEATURE_MASK, len(body)) + body


def send_cntl_factory(sock):
    def send(data, addr):
        try:
            sock.sendto(data, socket.MSG_DONTWAIT, addr)
        except BlockingIOError:
            print("  (the modem is not taking control messages: QRTR flow control)", flush=True)
    return send


def main():
    args = [a for a in sys.argv[1:]]
    port = None
    if "--port" in args:
        i = args.index("--port")
        port = int(args[i + 1])
        del args[i:i + 2]
    codes = list(diagcap.LOG_CODES)
    if "--logs" in args:
        i = args.index("--logs")
        codes += [int(c, 0) for c in args[i + 1].split(",")]
        del args[i:i + 2]
    secs = float(args[0]) if args else 60
    out = open(args[1], "wb") if len(args) > 1 else None

    if os.system("pidof diag-router >/dev/null 2>&1") == 0:
        print("diag-router is running: systemctl stop diag-router first")
        return 1

    cntl = socket.socket(AF_QIPCRTR, socket.SOCK_DGRAM)
    data = socket.socket(AF_QIPCRTR, socket.SOCK_DGRAM)
    for sock in (cntl, data):
        sock.bind((1, 0))                  # the phone's node, any free port
    global send_cntl
    send_cntl = send_cntl_factory(cntl)
    # Experiments: a datagram written to this socket is sent to the modem's
    # control channel as it is, from the control server's port
    ctl_path = "/run/diag-direct.sock"
    try:
        os.unlink(ctl_path)
    except FileNotFoundError:
        pass
    ctl = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    ctl.bind(ctl_path)
    # Android's driver also serves DCI (instance 4); the modem may look for it
    dci = socket.socket(AF_QIPCRTR, socket.SOCK_DGRAM)
    dci.bind((1, 0))
    publish(cntl, 0)
    publish(data, 2)
    publish(dci, 4)
    print("control server at port %d, data server at port %d" % (cntl.getsockname()[1], data.getsockname()[1]))

    peer = (MODEM_NODE, port) if port else None
    handshake_done = False
    t0 = time.time()
    end = t0 + secs
    if peer:
        send_cntl(feature_msg(), peer)
        print("feature mask sent to %d:%d" % peer)
    nlogs = 0
    nother = 0
    ndata = 0
    waiting_noted = False
    diag_ids = {}
    try:
        while time.time() < end:
            r, _, _ = select.select([cntl, data, ctl, dci], [], [], max(0.05, min(1.0, end - time.time())))
            if peer is None and not waiting_noted and time.time() - t0 > 5:
                print("waiting for the modem to write to the control server (or give --port)")
                waiting_noted = True
            for sock in r:
                buf, addr = sock.recvfrom(65536)
                if sock is ctl:
                    if peer:
                        send_cntl(buf, peer)
                        print("%7.2fs  sent to the modem: %s" % (time.time() - t0, buf[:48].hex()), flush=True)
                    continue
                if sock is data:
                    ndata += 1
                if sock is not ctl and not (addr[0] == 1 and addr[1] == QRTR_PORT_CTRL) and (sock is not data or ndata <= 3):
                    print("%7.2fs  raw %s from %d:%d, %d bytes: %s" % (time.time() - t0,
                          "control" if sock is cntl else "data", addr[0], addr[1], len(buf), buf[:40].hex()), flush=True)
                if sock is dci:
                    pass
                if sock is cntl:
                    if addr[0] == 1 and addr[1] == QRTR_PORT_CTRL:
                        continue                     # name service notices
                    if peer is None and addr[0] == MODEM_NODE:
                        peer = addr
                        print("the modem's control channel: %d:%d" % peer)
                        send_cntl(feature_msg(), peer)
                    for cmd, body in cntl_packets(buf):
                        name = CNTL_NAMES.get(cmd, "message %d" % cmd)
                        if cmd == FEATURE_MASK and len(body) >= 4:
                            ml = struct.unpack("<I", body[:4])[0]
                            print("%7.2fs  modem: feature mask %s" % (time.time() - t0, body[4:4 + ml].hex()))
                        elif cmd == DIAG_ID and len(body) > 8:
                            # The modem names a process; Android gives it an id
                            # and, once the "root" one has its id, sends the
                            # masks and the diag mode (diag_send_updates_peripheral)
                            name = body[8:].split(b"\0")[0].decode("ascii", "replace")
                            if name not in diag_ids:
                                diag_ids[name] = len(diag_ids) + 2      # 1 is the phone's
                            reply = struct.pack("<II", 1, diag_ids[name]) + name.encode() + b"\0"
                            send_cntl(struct.pack("<II", DIAG_ID, len(reply)) + reply, peer)
                            print("%7.2fs  modem: diag id asked for %r: given %d" % (time.time() - t0, name, diag_ids[name]))
                            if "root" in name and not handshake_done:
                                for m in log_mask_msgs(codes, True):
                                    send_cntl(m, peer)
                                send_cntl(diag_mode_msg(True), peer)
                                handshake_done = True
                                print("%7.2fs  log mask and real-time mode sent" % (time.time() - t0))
                        elif cmd == REGISTER:
                            print("%7.2fs  modem: %s (%d bytes)" % (time.time() - t0, name, len(body)))
                        else:
                            print("%7.2fs  modem: %s, %d bytes %s" % (time.time() - t0, name, len(body), body[:24].hex()))
                else:
                    if addr[0] == 1 and addr[1] == QRTR_PORT_CTRL:
                        continue
                    for pkt in data_packets(buf):
                        # Multi-radio wrapper (0x98): command, 3 spare bytes,
                        # subscription; the diag packet follows
                        if pkt[:1] == b"\x98" and len(pkt) > 8:
                            pkt = pkt[8:]
                        if len(pkt) < 16 or pkt[0] != 0x10:
                            # Anything else (debug messages, events): kept raw
                            # under code 0xffff for reading later
                            if out and pkt:
                                out.write(struct.pack("<HH", 0xFFFF, len(pkt)) + pkt)
                                out.flush()
                            nother += 1
                            continue
                        ln, code = struct.unpack("<HH", pkt[4:8])
                        payload = pkt[16:4 + ln]
                        nlogs += 1
                        if out:
                            out.write(struct.pack("<HH", code, len(payload)) + payload)
                            out.flush()
                        print("%7.2fs  %s" % (time.time() - t0, describe(code, payload)), flush=True)
        if not handshake_done:
            print("the modem's root process never asked for its diag id")
        print("%d logs, %d other packets" % (nlogs, nother))
    finally:
        if peer:
            for m in log_mask_msgs(codes, False):
                send_cntl(m, peer)
            send_cntl(diag_mode_msg(False), peer)
        if out:
            out.close()
        cntl.close()
        data.close()
        dci.close()
        ctl.close()
        os.unlink(ctl_path)
    return 0


if __name__ == "__main__":
    import signal
    # a service stop ends it cleanly: masks cleared, files closed
    signal.signal(signal.SIGTERM, lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
