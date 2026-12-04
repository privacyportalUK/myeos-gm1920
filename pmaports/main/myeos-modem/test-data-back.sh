#!/bin/sh
# Checks data_back in carrier-config with stand-ins for nmcli and journalctl; changes nothing.
#   sh test-data-back.sh [path to carrier-config]
src=${1:-$(dirname "$0")/carrier-config}
fails=0
t=$(mktemp -d)
trap 'rm -rf "$t"' EXIT
sed -n '/^data_tries=0/,/^}/p' "$src" > "$t/f.sh"
. "$t/f.sh"

STATE=disconnected AUTO=yes WWAN=enabled LAST="device (qrtr0): Activation: failed for connection 'Tesco Mobile'"
nmcli() {
	case "$*" in
	"radio wwan") echo "$WWAN" ;;
	"-t -f DEVICE,TYPE,STATE device") printf 'wlan0:wifi:connected\nqrtr0:gsm:%s\n' "$STATE" ;;
	"-g GENERAL.AUTOCONNECT device show qrtr0") echo "$AUTO" ;;
	--wait*) echo "$*" >> "$t/up" ;;
	*) echo "unexpected nmcli $*" >&2 ;;
	esac
}
journalctl() { printf '%s\n' "device (qrtr0): Activation: starting connection 'Tesco Mobile'" "$LAST"; }
check() { # name, expected "up" arguments or "none"
	rm -f "$t/up"; data_back > /dev/null
	got=$(cat "$t/up" 2>/dev/null || echo none)
	if [ "$got" = "$2" ]; then echo "ok:   $1"; else echo "FAIL: $1: got '$got'"; fails=$((fails + 1)); fi
}
UP="--wait 60 connection up Tesco Mobile ifname qrtr0"
STATE=connected; check "data connected: nothing" none; STATE=disconnected
AUTO=no; check "data turned off by hand (autoconnect off): nothing" none; AUTO=yes
WWAN=disabled; check "mobile data switched off: nothing" none; WWAN=enabled
LAST="device (qrtr0): Activation: successful, device activated."; check "last try worked: nothing" none
LAST="device (qrtr0): Activation: failed for connection 'Tesco Mobile'"
check "last try failed: connects that profile again" "$UP"
LAST="device (qrtr0): Activation: failed for connection 'Bob's phone data'"
check "a name with spaces and an apostrophe" "--wait 60 connection up Bob's phone data ifname qrtr0"
LAST="device (qrtr0): Activation: failed for connection 'Tesco Mobile'"
data_tries=4; check "fifth try still made" "$UP"
check "no sixth try" none
echo; [ $fails -eq 0 ] && echo "all passed" || echo "$fails failed"; exit $fails
