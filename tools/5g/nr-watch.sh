#!/bin/sh
# Keep a little traffic going on mobile data (DNS questions to the operator's
# own server, ~60 bytes each) for SECS seconds and watch for a 5G leg:
# ModemManager's 5G signal, the modem's RF bands, and QRTR between the main
# modem (node 0) and the 5G modem (nodes 2, 3). Run as root on the phone,
# from tools/5g (it uses qrtr-trace.sh):  nr-watch.sh [SECS]   default 40
set -u
SECS=${1:-40}
HERE=$(cd "$(dirname "$0")" && pwd)
DEV=$(nmcli -g GENERAL.IP-IFACE device show qrtr0 2>/dev/null)
[ -n "$DEV" ] || { echo "no mobile data"; exit 1; }
M=$(mmcli -L | grep -o "Modem/[0-9]*" | cut -d/ -f2)
B=
for b in $(mmcli -m "$M" | grep -oE "Bearer/[0-9]+" | grep -oE "[0-9]+"); do
	mmcli -b "$b" | grep -q "interface: $DEV" && B=$b
done
DNS=$(mmcli -b "$B" | sed 's/\x1b\[[0-9;]*m//g' | sed -n 's/^.*| *dns: *//p' | cut -d, -f1)
echo "data on $DEV, operator DNS ${DNS:-none}"
mmcli -m "$M" --signal-setup=2 >/dev/null
sh $HERE/qrtr-trace.sh start >/dev/null
python3 - "$DEV" "$DNS" "$SECS" <<'PY' &
import socket, struct, sys, time, random
dev, server, secs = sys.argv[1], sys.argv[2], float(sys.argv[3])
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, dev.encode())
s.settimeout(0.3)
end = time.time() + secs; sent = got = 0
while time.time() < end:
    q = struct.pack(">HHHHHH", random.randint(0, 65535), 0x0100, 1, 0, 0, 0)
    q += b"".join(bytes([len(p)]) + p.encode() for p in "example.com".split(".")) + b"\0\0\1\0\1"
    s.sendto(q, (server, 53)); sent += 1
    try:
        s.recv(512); got += 1
    except socket.timeout:
        pass
    time.sleep(0.2)
print(f"DNS: {got} of {sent} answered")
PY
t=0
while [ $t -lt "$SECS" ]; do
	sig=$(mmcli -m "$M" --signal-get | sed 's/\x1b\[[0-9;]*m//g' | awk '/^ *5G/{f=1} f&&/rsrp/{print $(NF-1); exit}')
	bands=$(qmicli -p -d qrtr://0 --nas-get-rf-band-info 2>/dev/null | grep -E "Radio Interface|Active Band" | sed "s/^ *//" | paste -sd' ' -)
	echo "${t}s: 5G RSRP ${sig:-n/a} | $bands"
	sleep 4; t=$((t + 4))
done
wait
sh $HERE/qrtr-trace.sh show 2>/dev/null | sed -n '1,/^in order:/p' | head -40
sh $HERE/qrtr-trace.sh stop >/dev/null
