#!/usr/bin/python3
"""Decode the main modem's LTE RRC and NAS messages from a diag-direct.py
capture: one line per message, in order, with what bears on 5G (the radio
types a capability enquiry asks for and the answer gives, NR measurement
objects and reports in a reconfiguration, NR items in system information).
Prints no identities.

  rrc-decode.py CAPTURE.bin [-v]        -v: paging messages too

Needs pycrate (P1 Security's 3GPP ASN.1 decoder; pip install pycrate). LTE
RRC logs (0xB0C0) of version 26, as this modem writes them: version, RRC
release and version, NR RRC release and version, radio bearer, cell (2),
EARFCN (4), frame (2), PDU number, SIB mask (4), length (2), message. PDU
numbers: 3 BCCH-DL-SCH, 7 PCCH, 8 DL-CCCH, 9 DL-DCCH, 10 UL-CCCH, 11 UL-DCCH.
"""
import struct, sys, json
from pycrate_asn1dir import RRCLTE
R = RRCLTE.EUTRA_RRC_Definitions
CH = {3: ("BCCH-DL-SCH", R.BCCH_DL_SCH_Message), 7: ("PCCH", R.PCCH_Message), 8: ("DL-CCCH", R.DL_CCCH_Message),
      9: ("DL-DCCH", R.DL_DCCH_Message), 10: ("UL-CCCH", R.UL_CCCH_Message), 11: ("UL-DCCH", R.UL_DCCH_Message)}
d = open(sys.argv[1], "rb").read(); p = 0; recs = []
while p + 4 <= len(d):
    code, ln = struct.unpack("<HH", d[p:p+4]); recs.append((code, d[p+4:p+4+ln])); p += 4 + ln
verbose = "-v" in sys.argv

def find(obj, key, path=""):
    """yield (path, value) for dict keys containing key"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if key in k: yield path + "/" + k, v
            yield from find(v, key, path + "/" + k)
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            yield from find(v, key, path + "[%d]" % i)

def msgname(v):
    # v like ('c1', ('rrcConnectionReconfiguration', {...}))
    names = []
    while isinstance(v, tuple) and len(v) == 2 and isinstance(v[0], str):
        names.append(v[0]); v = v[1]
        if isinstance(v, dict) and "criticalExtensions" in v: break
        if isinstance(v, dict) and "message" in v: v = v["message"]
    return names[-1] if names else "?", v

for i, (c, pl) in enumerate(recs):
    if c in (0xB0EC, 0xB0ED):
        print("%3d NAS %s %s" % (i, "UL" if c == 0xB0ED else "DL", pl[4:6].hex()))
        continue
    if c != 0xB0C0: continue
    pdu = pl[14]; msg = pl[21:]
    if pdu not in CH: print("%3d RRC pdu %d" % (i, pdu)); continue
    chn, t = CH[pdu]
    try:
        t.from_uper(msg); v = t.get_val()
    except Exception as e:
        print("%3d RRC %s (not decoded)" % (i, chn)); continue
    name, body = msgname(v["message"])
    if chn in ("PCCH",) and not verbose: continue
    line = "%3d RRC %-11s %s" % (i, chn, name)
    extra = []
    if name == "ueCapabilityEnquiry":
        for pth, val in find(body, "ue-CapabilityRequest"): extra.append("asks for %s" % val)
        for pth, val in find(body, "NR"): extra.append("%s" % pth.split("/")[-1])
    if name == "ueCapabilityInformation":
        for pth, val in find(body, "ue-CapabilityRAT-ContainerList"):
            extra.append("gives " + ", ".join("%s (%d bytes)" % (x["rat-Type"], len(x["ueCapabilityRAT-Container"])) for x in val))
    if name in ("rrcConnectionReconfiguration",):
        s = json.dumps(body, default=str)
        for k in ("measObjectNR-r15", "b1-r15", "nr-Config-r15", "nr-RadioBearerConfig1-r15", "endc-ReleaseAndAdd-r15",
                  "measObjectEUTRA", "reportConfigInterRAT", "measGapConfig", "sCellToAddModList-r10"):
            if k in s: extra.append(k)
    if name == "systemInformation" or name == "systemInformationBlockType1":
        s = json.dumps(body, default=str)
        for k in ("upperLayerIndication-r15", "sib24", "SIB24", "nr-", "NR-"):
            if k in s: extra.append(k)
    if name == "measurementReport":
        s = json.dumps(body, default=str)
        extra.append("NR results" if "NR" in s or "nr" in s else "LTE results")
    print(line + ("  | " + "; ".join(extra) if extra else ""))
