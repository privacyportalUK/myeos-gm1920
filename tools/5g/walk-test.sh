#!/bin/sh
# Walk test for 5G: carry the phone about, unplugged, and see where the
# network adds the 5G leg.
#
#   walk-test.sh [SECS]          default 900; run it detached, e.g.
#   sudo systemd-run --unit=walk-test sh /home/user/kbuild/5g/walk-test.sh 900
#
# For SECS seconds it keeps a mobile connection up with DNS questions to the
# operator's own server (about 60 bytes each, five a second: a few hundred
# KB in all, answered even when the SIM's data has run out), records the 5G
# modem's own log (x50-diag.py: its n78 measurements) and, every 4 seconds,
# LTE RSRP, the 5G RSRP ModemManager reports and the radio bands in use. At
# the end it lists the n78 levels the 5G modem measured, in order, and
# whether a 5G leg was seen.
#
# The network adds the 5G leg once the 5G modem reports an n78 cell above
# its threshold (O2 here: -117 dBm with 2 dB hysteresis, docs/5G.md,
# fifteenth step). Results in /var/lib/myeos-5g/walk-DATE.txt. Run as root
# on the phone with the 5G modem up and its DIAG channel bound.
set -u
SECS=${1:-900}
HERE=$(cd "$(dirname "$0")" && pwd)
STAMP=$(date +%Y%m%d-%H%M)
OUT=/var/lib/myeos-5g/walk-$STAMP.txt
BIN=/var/lib/myeos-5g/walk-$STAMP-x50.bin
exec > "$OUT" 2>&1

[ -e /dev/mhi0_DIAG ] || echo mhi0_DIAG > /sys/bus/mhi/drivers/myeos_mhi_bridge/bind 2>/dev/null
sleep 1
python3 -u "$HERE/x50-diag.py" "$SECS" "$BIN" &
XPID=$!

DEV=$(nmcli -g GENERAL.IP-IFACE device show qrtr0 2>/dev/null)
M=$(mmcli -L | grep -o "Modem/[0-9]*" | cut -d/ -f2)
DNS=
for b in $(mmcli -m "$M" | grep -oE "Bearer/[0-9]+" | grep -oE "[0-9]+"); do
	mmcli -b "$b" | grep -q "interface: $DEV" && DNS=$(mmcli -b "$b" | sed 's/\x1b\[[0-9;]*m//g' | sed -n 's/^.*| *dns: *//p' | cut -d, -f1)
done
echo "walk test $STAMP for $SECS s, data on ${DEV:-none}, operator DNS ${DNS:-none}"
mmcli -m "$M" --signal-setup=2 >/dev/null 2>&1

if [ -n "$DEV" ] && [ -n "$DNS" ]; then
	python3 - "$DEV" "$DNS" "$SECS" <<'PY' &
import socket, struct, sys, time, random
dev, server, secs = sys.argv[1], sys.argv[2], float(sys.argv[3])
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, dev.encode())
s.settimeout(0.3)
end = time.time() + secs
while time.time() < end:
    q = struct.pack(">HHHHHH", random.randint(0, 65535), 0x0100, 1, 0, 0, 0) + b"\x07example\x03com\x00\x00\x01\x00\x01"
    try:
        s.sendto(q, (server, 53)); s.recv(512)
    except OSError:
        pass
    time.sleep(0.2)
PY
fi

t=0
while [ $t -lt "$SECS" ]; do
	sig=$(mmcli -m "$M" --signal-get 2>/dev/null | sed 's/\x1b\[[0-9;]*m//g')
	lte=$(echo "$sig" | awk '/^ *LTE/{f=1} f&&/rsrp/{print $(NF-1); exit}')
	nr=$(echo "$sig" | awk '/^ *5G/{f=1} f&&/rsrp/{print $(NF-1); exit}')
	case "$nr" in -32768*) nr= ;; esac         # ModemManager's "none"
	bands=$(qmicli -d qrtr://0 --nas-get-rf-band-info 2>/dev/null | sed -n "s/.*Active Band Class: '\(.*\)'/\1/p" | sort -u | paste -sd, -)
	echo "$(date +%H:%M:%S) ${t}s LTE ${lte:-?} dBm | 5G ${nr:-n/a} | bands ${bands:-?}"
	sleep 4; t=$((t + 4))
done
wait $XPID 2>/dev/null

echo
echo "5G modem's n78 measurements in order (dBm; the leg needs about -115):"
python3 - "$BIN" <<'PY'
import struct, sys, collections
d = open(sys.argv[1], "rb").read(); p = 0; seen = collections.OrderedDict()
while p + 4 <= len(d):
    code, ln = struct.unpack("<HH", d[p:p+4]); pl = d[p+4:p+4+ln]; p += 4 + ln
    if code == 0xB97F and len(pl) >= 48:
        arfcn = struct.unpack("<I", pl[8:12])[0]
        seen.setdefault(arfcn, []).append(struct.unpack("<i", pl[44:48])[0] / 128.0)
for arfcn, vals in seen.items():
    print("  NR-ARFCN %d: %d measurements, best %.1f" % (arfcn, len(vals), max(vals)))
    print("   ", " ".join("%.0f" % v for v in vals))
if not seen:
    print("  none")
PY
echo
if grep -q "| 5G -[0-9]" "$OUT"; then echo "5G LEG SEEN: the lines with a 5G RSRP above"; else echo "no 5G leg seen"; fi
