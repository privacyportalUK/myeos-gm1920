#!/usr/bin/python3
"""sip-log.py CAPTURE.bin [--all]: the SIP messages in a capture of the main
modem's log, one block a message.

Calls and texts on 4G go as SIP messages between the modem and the
network. The modem writes each one to its log (code 0x156E) when
diag-direct.py asks for that code (--logs 0x156E; sip-log-boot.service
does it for one boot). This prints, for every message in such a capture,
its first line and the lines that say who is calling and how the number is
to be shown: From, To, P-Asserted-Identity, P-Preferred-Identity, Privacy,
Remote-Party-ID, P-Called-Party-ID, Diversion, History-Info. With --all it
adds what the two ends say they are and can do: User-Agent, Server,
Supported, Require, Allow, Accept-Contact, P-Early-Media.

Every digit is printed as "d" and every tag as "...", so a line shows
where a number is and what shape it has, not the number. Lines that
could hold a cell, an address or a key are never printed. The capture
itself holds all of it: keep it on the phone.

  sudo python3 sip-log.py /var/lib/myeos-5g/sip-boot.bin
  python3 sip-log.py --selftest
"""
import re
import struct
import sys

SIP_LOG = 0x156E
START = re.compile(rb"((?:INVITE|ACK|BYE|CANCEL|OPTIONS|REGISTER|PRACK|SUBSCRIBE|NOTIFY|PUBLISH|INFO|REFER|"
                   rb"MESSAGE|UPDATE) [^\r\n]{0,200}SIP/2\.0|SIP/2\.0 [0-9]{3}[^\r\n]{0,60})\r?\n")
SHORT = {"f": "from", "t": "to", "k": "supported"}
IDENTITY = ["from", "to", "p-asserted-identity", "p-preferred-identity", "privacy", "remote-party-id",
            "p-called-party-id", "diversion", "history-info"]
MORE = ["user-agent", "server", "supported", "require", "allow", "accept-contact", "p-early-media"]


def records(data):
    """(code, payload) for each record diag-direct.py wrote: code, length, payload"""
    p = 0
    while p + 4 <= len(data):
        code, n = struct.unpack_from("<HH", data, p)
        yield code, data[p + 4:p + 4 + n]
        p += 4 + n


def hide(text):
    """Digits as d, a tag's or a branch's value as dots"""
    text = re.sub(r"(tag|branch|icid-value|epid)=[^;>,\s]+", r"\1=...", text)
    return re.sub(r"[0-9]", "d", text)


def message(payload):
    """(first line, {header: [values]}) of the SIP message in a log's payload, or None"""
    m = START.search(payload)
    if not m:
        return None
    text = payload[m.start():].split(b"\r\n\r\n")[0].split(b"\n\n")[0].decode("utf-8", "replace")
    lines = text.replace("\r\n", "\n").split("\n")
    headers, last = {}, None
    for line in lines[1:]:
        if line[:1] in (" ", "\t") and last:            # a header carried on
            headers[last][-1] += " " + line.strip()
            continue
        name, sep, value = line.partition(":")
        if not sep:
            continue
        last = SHORT.get(name.strip().lower(), name.strip().lower())
        headers.setdefault(last, []).append(value.strip())
    return lines[0].strip(), headers


def first_line(line):
    if line.startswith("SIP/2.0 "):
        return line[8:]
    method, _, rest = line.partition(" ")
    return method + " " + hide(rest.rsplit(" ", 1)[0])


def show(data, more=False, out=print):
    n = 0
    for code, payload in records(data):
        if code != SIP_LOG:
            continue
        got = message(payload)
        if not got:
            out("-- a SIP log without a message in it, %d bytes" % len(payload))
            continue
        n += 1
        line, headers = got
        # the log's own first bytes say which way the message went; shown raw
        out("-- %d: %s   [log starts %s]" % (n, first_line(line), payload[:4].hex()))
        for name in IDENTITY + (MORE if more else []):
            for value in headers.get(name, []):
                out("     %s: %s" % (name, hide(value)))
    return n


def selftest():
    def rec(code, payload):
        return struct.pack("<HH", code, len(payload)) + payload
    invite = (b"\x01\x00\x01\x20" + b"x" * 30 +
              b"INVITE sip:+447700900123@10.20.30.40:5060 SIP/2.0\r\n"
              b"Via: SIP/2.0/UDP 10.9.8.7;branch=z9hG4bKabc123\r\n"
              b"From: <sip:+447700900456@ims.mnc020.mcc234.3gppnetwork.org;user=phone>;tag=5f3a9\r\n"
              b"t: <tel:+447700900123>\r\n"
              b"P-Asserted-Identity: <tel:+447700900456>,\r\n <sip:+447700900456@example.net>\r\n"
              b"P-Access-Network-Info: 3GPP-E-UTRAN-FDD; utran-cell-id-3gpp=23420abcd1234567\r\n"
              b"Privacy: none\r\nUser-Agent: Test 1.0\r\n\r\nv=0\r\no=- 1 1 IN IP4 10.9.8.7\r\n")
    data = rec(0xB0C0, b"\x00" * 20) + rec(SIP_LOG, invite) + rec(SIP_LOG, b"\x01\x00SIP/2.0 180 Ringing\r\nTo: <tel:+441>;tag=9\r\n\r\n") \
        + rec(SIP_LOG, b"\x01\x00nothing")
    lines = []
    n = show(data, more=True, out=lines.append)
    text = "\n".join(lines)
    checks = [
        ("two messages found", n == 2),
        ("first line without digits", "INVITE sip:+dddddddddddd@dd.dd.dd.dd:dddd" in text),
        ("From shown, digits and tag hidden", "from: <sip:+dddddddddddd@ims.mncddd.mccddd.dgppnetwork.org;user=phone>;tag=..." in text),
        ("short name t read as To", "to: <tel:+dddddddddddd>" in text),
        ("a carried-on header joined", "p-asserted-identity: <tel:+dddddddddddd>, <sip:+dddddddddddd@example.net>" in text),
        ("Privacy shown", "privacy: none" in text),
        ("no digit left", not re.search(r"[0-9]", re.sub(r"-- \d+:|\[log starts [0-9a-f]+\]|180 Ringing|, \d+ bytes", "", text))),
        ("cell line never printed", "cell" not in text and "Access" not in text),
        ("Via never printed", "branch" not in text),
        ("the body never printed", "IN IP" not in text),
        ("a status line kept", "180 Ringing" in text),
        ("a log without a message reported", "without a message" in text),
    ]
    bad = [name for name, ok in checks if not ok]
    for name in bad:
        print("FAIL: " + name)
    print("sip-log selftest: %d of %d passed" % (len(checks) - len(bad), len(checks)))
    return 1 if bad else 0


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--selftest" in sys.argv[1:]:
        return selftest()
    if not args:
        print(__doc__.strip())
        return 2
    with open(args[0], "rb") as f:
        n = show(f.read(), more="--all" in sys.argv[1:])
    print("%d SIP message(s)" % n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
