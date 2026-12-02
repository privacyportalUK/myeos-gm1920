#!/usr/bin/python3
"""Record the main modem's own log of its talk with the network, through
diag-router (package qcom-diag), and decode what bears on 5G.

  diag-capture.py SECONDS [OUT.bin]

Asks the modem for these logs and prints each one as it comes:

  0xB0C0  LTE RRC messages (radio signalling with the cell)
  0xB0EC  LTE NAS EMM messages from the network (attach accept, ...)
  0xB0ED  LTE NAS EMM messages to the network (attach request, ...)
  0xB821  NR RRC messages (only seen with a 5G leg)

For RRC it names the message; for a capability enquiry, the radio types the
network asks about; for the phone's capability answer, the radio types it
gives. For NAS it shows the attach request's "DCNR" bit (the phone saying
it can do LTE and 5G together) and the attach accept's "restriction on
DCNR". Everything recorded is written raw to OUT.bin (log code, length,
payload) for a closer look later. It holds the SIM's and the phone's
identities and the cells' as the network sent them: keep it on the phone.

Reads only: it sets which logs the modem sends and turns them off at the
end. diag-router must be running. Run as root on the phone.

State, 2 December 2026: with this modem diag-router never gets past the
hello, so no log comes through it. diag-direct.py does the phone's side
itself and gets the logs; its captures use the same decoders (describe()
here, rrc-decode.py, f3-decode.py). docs/5G.md, fifteenth step.
"""
import socket
import struct
import sys
import time

LOG_CODES = [0xB0C0, 0xB0EC, 0xB0ED, 0xB821]

# --- diag commands -------------------------------------------------------

LOG_CONFIG = 0x73
OP_DISABLE, OP_RANGES, OP_SET = 0, 1, 3


def log_ranges(sock, rx):
    sock.send((struct.pack("<B3xI", LOG_CONFIG, OP_RANGES)))
    for pkt in rx(2.0):
        if pkt[0] == LOG_CONFIG and len(pkt) >= 12 + 64:
            op, status = struct.unpack("<II", pkt[4:12])
            if op == OP_RANGES:
                return list(struct.unpack("<16I", pkt[12:12 + 64]))
    return None


def set_mask(sock, rx, equip, last_item, codes):
    n = last_item + 1
    mask = bytearray((n + 7) // 8)
    for c in codes:
        item = c & 0xFFF
        if (c >> 12) == equip and item < n:
            mask[item // 8] |= 1 << (item % 8)
    sock.send((struct.pack("<B3xIII", LOG_CONFIG, OP_SET, equip, n) + bytes(mask)))
    for pkt in rx(2.0):
        if pkt[0] == LOG_CONFIG:
            op, status = struct.unpack("<II", pkt[4:12])
            return status
    return None

# --- decoding ------------------------------------------------------------

class Bits:
    def __init__(self, data):
        self.data, self.pos = data, 0

    def get(self, n):
        v = 0
        for _ in range(n):
            byte = self.data[self.pos // 8]
            v = (v << 1) | ((byte >> (7 - self.pos % 8)) & 1)
            self.pos += 1
        return v

    def length(self):
        # PER length determinant (aligned forms are not used in RRC: UPER)
        if self.get(1) == 0:
            return self.get(7)
        if self.get(1) == 0:
            return self.get(14)
        raise ValueError("fragmented length")


RAT = ["eutra", "utra", "geran-cs", "geran-ps", "cdma2000-1XRTT", "nr", "eutra-nr", "spare"]
UL_DCCH = ["csfbParametersRequestCDMA2000", "measurementReport", "rrcConnectionReconfigurationComplete",
           "rrcConnectionReestablishmentComplete", "rrcConnectionSetupComplete", "securityModeComplete",
           "securityModeFailure", "ueCapabilityInformation", "ulHandoverPreparationTransfer",
           "ulInformationTransfer", "counterCheckResponse", "ueInformationResponse", "proximityIndication",
           "rnReconfigurationComplete", "mbmsCountingResponse", "interFreqRSTDMeasurementIndication"]
DL_DCCH = ["csfbParametersResponseCDMA2000", "dlInformationTransfer", "handoverFromEUTRAPreparationRequest",
           "mobilityFromEUTRACommand", "rrcConnectionReconfiguration", "rrcConnectionRelease",
           "securityModeCommand", "ueCapabilityEnquiry", "counterCheck", "ueInformationRequest",
           "loggedMeasurementConfiguration", "rnReconfiguration", "rrcConnectionResume", "spare3", "spare2", "spare1"]


def rat_type(b):
    if b.get(1):          # extension of the enumeration
        return "rat-ext-%d" % b.get(7)
    return RAT[b.get(3)]


def decode_dl_dcch(msg):
    b = Bits(msg)
    if b.get(1):
        return "DL-DCCH extension"
    name = DL_DCCH[b.get(4)]
    if name == "ueCapabilityEnquiry":
        try:
            b.get(2)                       # transaction id
            if b.get(1) == 0 and b.get(2) == 0:   # c1, ueCapabilityEnquiry-r8
                b.get(1)                   # nonCriticalExtension present
                n = b.get(3) + 1
                rats = [rat_type(b) for _ in range(n)]
                return "%s: asks for %s" % (name, ", ".join(rats))
        except (IndexError, ValueError):
            pass
    return name


def decode_ul_dcch(msg):
    b = Bits(msg)
    if b.get(1):
        return "UL-DCCH extension"
    name = UL_DCCH[b.get(4)]
    if name == "ueCapabilityInformation":
        try:
            b.get(2)                       # transaction id
            if b.get(1) == 0 and b.get(3) == 0:   # c1, ueCapabilityInformation-r8
                b.get(1)                   # nonCriticalExtension present
                n = b.get(3) + 1
                parts = []
                for _ in range(n):
                    rat = rat_type(b)
                    ln = b.length()
                    b.pos += 8 * ln
                    parts.append("%s (%d bytes)" % (rat, ln))
                return "%s: gives %s" % (name, ", ".join(parts))
        except (IndexError, ValueError):
            pass
    return name


def lte_rrc(payload):
    ver = payload[0]
    # Layout by log version, as QCSuper and MobileInsight read it
    if ver < 8:
        pci, = struct.unpack("<H", payload[4:6])
        earfcn, sfn, pdu, ln = struct.unpack("<HHBH", payload[6:13])
        msg = payload[13:13 + ln]
    else:
        pci, = struct.unpack("<H", payload[4:6])
        earfcn, sfn, pdu = struct.unpack("<IHB", payload[6:13])
        off = 13
        if ver >= 19 or len(payload) > 19 and struct.unpack("<H", payload[17:19])[0] == len(payload) - 19:
            off = 17               # a 4-byte SIB mask before the length
        ln, = struct.unpack("<H", payload[off:off + 2])
        msg = payload[off + 2:off + 2 + ln]
    # Channel numbers in log versions 8 and later: 1 BCCH-BCH, 2 BCCH-DL-SCH,
    # 3 MCCH, 4 PCCH, 5 DL-CCCH, 6 DL-DCCH, 7 UL-CCCH, 8 UL-DCCH (older: 0-based, +1 shift)
    chan = pdu if ver >= 8 else pdu + 1
    if ver >= 25:            # newer logs renumbered the channels
        chan = {1: 1, 2: 2, 4: 4, 5: 5, 6: 6, 7: 7, 8: 8, 9: 6, 10: 8}.get(pdu, pdu)
    try:
        if chan == 6:
            what = "DL-DCCH " + decode_dl_dcch(msg)
        elif chan == 8:
            what = "UL-DCCH " + decode_ul_dcch(msg)
        else:
            what = {1: "BCCH-BCH", 2: "BCCH-DL-SCH (system information)", 3: "MCCH", 4: "PCCH (paging)",
                    5: "DL-CCCH", 7: "UL-CCCH"}.get(chan, "channel %d" % pdu)
    except IndexError:
        what = "channel %d (short)" % pdu
    return "LTE RRC v%d EARFCN %d: %s, %d bytes" % (ver, earfcn, what, len(msg))


TV_LEN = {0x13: 6, 0x53: 2, 0x17: 2, 0x59: 2, 0x5A: 2}


def optional_ies(msg, p):
    """Walk a NAS message's optional IEs from p: {iei: value}"""
    ies = {}
    while p < len(msg):
        iei = msg[p]
        if iei >= 0x80:                      # type 1: IEI and value in one octet
            ies[iei & 0xF0] = bytes([iei & 0x0F])
            p += 1
        elif iei in TV_LEN:
            ies[iei] = msg[p + 1:p + TV_LEN[iei]]
            p += TV_LEN[iei]
        elif 0x70 <= iei <= 0x7F:            # type 6: two-octet length
            ln = struct.unpack(">H", msg[p + 1:p + 3])[0]
            ies[iei] = msg[p + 3:p + 3 + ln]
            p += 3 + ln
        else:
            ln = msg[p + 1]
            ies[iei] = msg[p + 2:p + 2 + ln]
            p += 2 + ln
    return ies


def nfs(value):
    """EPS network feature support (TS 24.301 9.9.3.12A); octet 4 bit 6 is RestrictDCNR"""
    o4 = value[1] if len(value) > 1 else 0
    return "EPS network feature support %s, restriction on DCNR %s" % (
        value.hex(), "yes" if o4 & 0x20 else "no")


def nas_ies(msg, outgoing):
    """Name an EMM message; for attach and TAU, the DCNR bits"""
    if len(msg) >= 6 and (msg[0] >> 4) in (1, 2, 3, 4) and (msg[0] & 0x0F) == 7:
        msg = msg[6:]                        # security header around the plain message
    if len(msg) < 2:
        return "short"
    pd, mtype = msg[0] & 0x0F, msg[1]
    if pd != 7:
        return "protocol %d" % pd
    names = {0x41: "attach request", 0x42: "attach accept", 0x43: "attach complete", 0x44: "attach reject",
             0x45: "detach request", 0x46: "detach accept", 0x48: "TAU request", 0x49: "TAU accept",
             0x4A: "TAU complete", 0x4B: "TAU reject", 0x4C: "service reject", 0x5D: "security mode command",
             0x5E: "security mode complete", 0x55: "identity request", 0x56: "identity response",
             0x52: "authentication request", 0x53: "authentication response", 0x61: "EMM information",
             0x60: "EMM status", 0x62: "downlink NAS transport", 0x63: "uplink NAS transport"}
    name = names.get(mtype, "EMM 0x%02x" % mtype)
    extra = ""
    try:
        if mtype in (0x41, 0x48):
            # attach request: type/KSI, EPS mobile identity (LV), UE network capability (LV)
            # TAU request: type/KSI, old GUTI (LV), then optional IEs (0x58 UE network capability)
            p = 3
            ln = msg[p]
            p += 1 + ln
            if mtype == 0x41:
                ln = msg[p]
                cap = msg[p + 1:p + 1 + ln]
            else:
                cap = optional_ies(msg, p).get(0x58, b"")
            if cap:
                # octet 9 of the IE (7th value octet), bit 5: DCNR
                extra = " | UE network capability %s, DCNR %s" % (
                    cap.hex(), ("yes" if cap[6] & 0x10 else "no") if len(cap) >= 7 else "not given")
        elif mtype == 0x42:
            # result, T3412, TAI list (LV), ESM message container (LV-E), optional IEs
            p = 4
            p += 1 + msg[p]
            p += 2 + struct.unpack(">H", msg[p:p + 2])[0]
            ies = optional_ies(msg, p)
            extra = " | " + (nfs(ies[0x64]) if 0x64 in ies else "no EPS network feature support IE")
        elif mtype == 0x49:
            ies = optional_ies(msg, 3)
            if 0x64 in ies:
                extra = " | " + nfs(ies[0x64])
    except (IndexError, struct.error):
        extra = " | (not decoded)"
    return name + extra


def lte_nas(payload, outgoing):
    # version, std major, minor, then the message
    msg = payload[4:]
    # Security-protected frames are logged here already in plain form
    return "LTE NAS %s: %s" % ("to network" if outgoing else "from network", nas_ies(msg, outgoing))


def describe(code, payload):
    """One line for a log packet"""
    try:
        if code == 0xB0C0:
            return lte_rrc(payload)
        if code in (0xB0EC, 0xB0ED):
            return lte_nas(payload, code == 0xB0ED)
        if code == 0xB821:
            return "NR RRC message, %d bytes" % len(payload)
        return "log 0x%04x, %d bytes" % (code, len(payload))
    except (IndexError, struct.error) as e:
        return "log 0x%04x, %d bytes (not decoded: %s)" % (code, len(payload), e)


def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 60
    out = open(sys.argv[2], "wb") if len(sys.argv) > 2 else None
    s = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    # diag-router binds an abstract name of 108 zero bytes (its "\0diag"
    # goes through strcpy(), which copies nothing)
    s.connect(b"\0" * 108)
    # diag-router's socket carries one raw diag packet per message, no
    # serial-port framing

    def rx(timeout):
        end = time.time() + timeout
        while time.time() < end:
            s.settimeout(max(0.05, end - time.time()))
            try:
                data = s.recv(65536)
            except socket.timeout:
                return
            if not data:
                return
            yield data

    ranges = log_ranges(s, rx)
    if not ranges:
        print("no answer to the log ranges question: is diag-router running?")
        return 1
    st = set_mask(s, rx, 0xB, ranges[0xB], LOG_CODES)
    print("LTE/NR log items: %d, mask set (status %s); recording %d s" % (ranges[0xB] + 1, st, secs))
    t0 = time.time()
    try:
        for pkt in rx(secs):
            if pkt[0] != 0x10 or len(pkt) < 16:
                continue
            ln, code = struct.unpack("<HH", pkt[4:8])
            payload = pkt[16:4 + ln]
            if out:
                out.write(struct.pack("<HH", code, len(payload)) + payload)
            print("%7.2fs  %s" % (time.time() - t0, describe(code, payload)), flush=True)
    finally:
        set_mask(s, rx, 0xB, ranges[0xB], [])
        s.send((struct.pack("<B3xI", LOG_CONFIG, OP_DISABLE)))
        if out:
            out.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
