#!/bin/sh
# Does mobile data carry traffic, and if not, where does it stop?
#
#   lte-data-test.sh [count]      default 20
#
# Waits for the connection, then asks the operator's DNS server a question
# "count" times, pings an internet address "count" times and fetches a web
# page. Before and after, it reads two sets of counters: the modem's own
# (what it took in from the network and sent to it, as ModemManager reports
# them) and the phone's (what reached the data interface from the modem).
#
# Reading the result:
#   - replies missing from the modem's count never reached the phone at all:
#     the network did not deliver them (plan, roaming, access point);
#   - replies the modem counted that the phone did not get were lost between
#     the two, which is the IPA and its driver.
#
# The modem's counters are refreshed every 30 seconds, so this waits 40
# before the second reading. Run as root on the phone. Used on its own and
# after ipa-test.sh (docs/5G.md, stage 5).
set -u
N=${1:-20}

n=0
until nmcli -t -f DEVICE,STATE dev 2>/dev/null | grep -q "^qrtr0:connected"; do
	n=$((n + 1))
	[ $n -gt 150 ] && { echo "no mobile data connection after 300 s"; exit 1; }
	sleep 2
done
DEV=$(ip -4 route show default | awk '$5 ~ /qmapmux/ {print $5; exit}')
[ -n "$DEV" ] || { echo "no default route over mobile data"; exit 1; }
BEARER=
for b in $(mmcli -m any 2>/dev/null | grep -oE "Bearer/[0-9]+" | grep -oE "[0-9]+"); do
	mmcli -b "$b" 2>/dev/null | grep -q "interface: $DEV" && BEARER=$b
done
[ -n "$BEARER" ] || { echo "no bearer found for $DEV"; exit 1; }
info() { mmcli -b "$BEARER" 2>/dev/null | sed 's/\x1b\[[0-9;]*m//g' | sed -n "s/^.*| *$1: *//p" | head -1; }
DNS=$(info dns | cut -d, -f1)
echo "connected $(cut -d' ' -f1 /proc/uptime) s after start-up: $DEV $(ip -4 -o addr show "$DEV" | awk '{print $4}'), access point $(info apn), DNS ${DNS:-none}"

modem_rx() { info "bytes rx"; }
modem_tx() { info "bytes tx"; }
phone() { cat "/sys/class/net/$DEV/statistics/$1_bytes"; }
sleep 32	# let the modem's counters catch up with what came before
mr0=$(modem_rx); mt0=$(modem_tx); pr0=$(phone rx); pt0=$(phone tx)

if [ -n "$DNS" ]; then
	python3 - "$DEV" "$DNS" "$N" <<'PYEOF'
import os, socket, struct, sys
dev, server, count = sys.argv[1], sys.argv[2], int(sys.argv[3])
ok = 0
for i in range(count):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, dev.encode())
    s.settimeout(2)
    ident = os.urandom(2)
    q = ident + struct.pack(">HHHHH", 0x0100, 1, 0, 0, 0) + b"\x07example\x03com\x00" + struct.pack(">HH", 1, 1)
    try:
        s.sendto(q, (server, 53))
        if s.recv(2048)[:2] == ident:
            ok += 1
    except OSError:
        pass
    s.close()
print("DNS questions answered:   %d of %d" % (ok, count))
PYEOF
fi
got=$(ping -c "$N" -i 0.3 -W 2 -I "$DEV" 1.1.1.1 2>&1 | sed -n 's/.* \([0-9]*\) packets received.*/\1/p')
echo "pings to 1.1.1.1 answered: ${got:-0} of $N"
if wget -q -T 8 -O /dev/null http://1.1.1.1/ 2>/dev/null; then echo "web page fetched:         yes"; else echo "web page fetched:         no"; fi

sleep 40
mr1=$(modem_rx); mt1=$(modem_tx); pr1=$(phone rx); pt1=$(phone tx)
echo "sent:     the phone handed the modem $((pt1 - pt0)) bytes, the modem sent $((mt1 - mt0))"
echo "received: the modem took in $((mr1 - mr0)) bytes, the phone got $((pr1 - pr0)) from it"
