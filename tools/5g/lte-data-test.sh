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
#   - the operator's own DNS server answering, alone and in one long
#     conversation and over TCP, while nothing outside the operator's network
#     does, is the network keeping this SIM off the internet.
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
# With Wi-Fi up, Wi-Fi holds the default route and the mobile one is in a
# table of its own. Every test below is tied to the mobile interface, so
# they run the same either way.
[ -n "$DEV" ] || DEV=$(nmcli -g GENERAL.IP-IFACE device show qrtr0 2>/dev/null)
[ -n "$DEV" ] || { echo "no mobile data interface"; exit 1; }
ip -4 route show default | grep -q "dev $DEV" || echo "(Wi-Fi is the default route; the tests are tied to $DEV)"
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

def question(ident):
    return ident + struct.pack(">HHHHH", 0x0100, 1, 0, 0, 0) + b"\x07example\x03com\x00" + struct.pack(">HH", 1, 1)

def sock(kind):
    s = socket.socket(socket.AF_INET, kind)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, dev.encode())
    s.settimeout(2)
    return s

def ask(s, to):
    ident = os.urandom(2)
    try:
        s.sendto(question(ident), (to, 53))
        return s.recv(2048)[:2] == ident
    except OSError:
        return False

# each question a conversation of its own: one packet out, one back
ok = 0
for i in range(count):
    s = sock(socket.SOCK_DGRAM)
    ok += ask(s, server)
    s.close()
print("DNS questions answered:   %d of %d" % (ok, count))

# all in one conversation: the same addresses and ports every time
s = sock(socket.SOCK_DGRAM)
print("  in one conversation:    %d of %d" % (sum(ask(s, server) for i in range(count)), count))
s.close()

# a TCP connection to the same server: several packets each way
t = sock(socket.SOCK_STREAM)
t.settimeout(5)
try:
    t.connect((server, 53))
    ident = os.urandom(2)
    m = question(ident)
    t.sendall(struct.pack(">H", len(m)) + m)
    back = b""
    while len(back) < 4:
        piece = t.recv(4096)
        if not piece:
            break
        back += piece
    print("  over TCP:               %s" % ("answered" if back[2:4] == ident else "no answer"))
except OSError as e:
    print("  over TCP:               failed (%s)" % e)
t.close()

# the same question to a server that is not the operator's
s = sock(socket.SOCK_DGRAM)
print("DNS questions to 1.1.1.1: %d of %d answered" % (sum(ask(s, "1.1.1.1") for i in range(5)), 5))
PYEOF
fi
got=$(ping -c "$N" -i 0.3 -W 2 -I "$DEV" 1.1.1.1 2>&1 | sed -n 's/.* \([0-9]*\) packets received.*/\1/p')
echo "pings to 1.1.1.1 answered: ${got:-0} of $N"
# A web page over plain HTTP and a TLS handshake, both from 1.1.1.1. A connection that opens proves
# nothing: an operator that keeps a SIM off the internet (no credit or data allowance, data barred)
# may still accept it, answer plain HTTP with a redirect to its own site and let TLS hang. That is
# what Tesco Mobile did on 7 December 2026 (a 302 to tescomobile.com; the TLS handshake timed out).
python3 - "$DEV" <<'PYEOF'
import re, socket, ssl, sys
def sock():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, sys.argv[1].encode())
    s.settimeout(8)
    return s
s = sock()
try:
    s.connect(("1.1.1.1", 80))
    s.sendall(b"GET / HTTP/1.1\r\nHost: one.one.one.one\r\nConnection: close\r\n\r\n")
    head = s.recv(4096).decode("latin1")
    status = head.split("\r\n")[0] or "no answer"
    # only the host: the rest of an operator's redirect may carry the line's identity
    loc = re.search(r"(?im)^location:\s*https?://([^/?:\s]+)", head)
    where = loc.group(1) if loc else None
    if where and not where.endswith("one.one.one.one"):
        status += ", sent to " + where + ": the operator's redirect, not the page"
    elif where:
        status += " (to the HTTPS page, as it should be)"
except OSError as e:
    status = "failed (%s)" % e
s.close()
print("web page over HTTP:       %s" % status)
s = sock()
try:
    s.connect(("1.1.1.1", 443))
    t = ssl.create_default_context().wrap_socket(s, server_hostname="one.one.one.one")
    print("HTTPS (TLS handshake):    yes, %s" % t.version())
    t.close()
except (OSError, ssl.SSLError) as e:
    print("HTTPS (TLS handshake):    no (%s)" % e)
    s.close()
PYEOF

sleep 40
mr1=$(modem_rx); mt1=$(modem_tx); pr1=$(phone rx); pt1=$(phone tx)
echo "sent:     the phone handed the modem $((pt1 - pt0)) bytes, the modem sent $((mt1 - mt0))"
echo "received: the modem took in $((mr1 - mr0)) bytes, the phone got $((pr1 - pr0)) from it"
