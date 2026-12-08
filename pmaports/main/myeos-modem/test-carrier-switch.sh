#!/bin/sh
# Checks carrier-config's switch to the carrier file that allows 5G, with stand-ins for mmcli, qmicli,
# nmcli, journalctl, sleep and date: no modem is touched, and time is made up (a "sleep 30" takes no time
# and moves the made-up clock on 30 s).
#   sh test-carrier-switch.sh [path to carrier-config]
#
# The made-up modem behaves as the phone's did on 8 December 2026: it picks H3G_UK_Commercial by the SIM;
# while it is locked (the SIM waits for its PIN) an activation only leaves the wanted file pending;
# unlocked, an activation takes effect at once.
src=$(cd "$(dirname "${1:-$0}")" && pwd)/$(basename "${1:-carrier-config}")
[ -n "${1:-}" ] || src=$(cd "$(dirname "$0")" && pwd)/carrier-config
fails=0
t=$(mktemp -d)
trap 'rm -rf "$t"' EXIT
mkdir "$t/bin"
cat > "$t/bin/date" <<'F'
#!/bin/sh
echo $((1000000 + $(cat "$T/tick")))
F
cat > "$t/bin/sleep" <<'F'
#!/bin/sh
n=$(($(cat "$T/tick") + ${1%.*}))
echo "$n" > "$T/tick"
# a run that would never end (a SIM whose PIN never comes) is ended here
[ "$n" -lt "$(cat "$T/limit")" ] || kill "$PPID"
F
cat > "$t/bin/mmcli" <<'F'
#!/bin/sh
if [ "$(cat "$T/tick")" -lt "$(cat "$T/locked_until")" ]; then s=locked; else s=connected; fi
echo "modem.generic.state                             : $s"
echo "modem.generic.current-modes                     : allowed: 2g, 3g, 4g, 5g; preferred: 4g"
F
cat > "$t/bin/qmicli" <<'F'
#!/bin/sh
tick=$(cat "$T/tick")
if [ "$tick" -lt "$(cat "$T/locked_until")" ]; then locked=1; else locked=0; fi
# a modem that goes back to the file it picked by the SIM, some seconds after every switch
if [ -s "$T/back_after" ] && [ -s "$T/switched_at" ] && [ $((tick - $(cat "$T/switched_at"))) -ge "$(cat "$T/back_after")" ]; then
	echo H3G_UK_Commercial > "$T/active"; : > "$T/switched_at"
fi
case "$*" in
*--pdc-list-configs=software*)
	for c in ROW_Commercial H3G_UK_Commercial Telefonica_UK_Commercial; do
		if [ "$c" = "$(cat "$T/active")" ]; then st=Active
		elif [ "$c" = "$(cat "$T/pending")" ]; then st=Pending
		else st=Inactive; fi
		printf 'Configuration:\n\tDescription: %s\n\tType: software\n\tStatus: %s\n\tID: id-of-%s\n' "$c" "$st" "$c"
	done ;;
*--pdc-activate-config=software,id-of-*)
	a="$*"; c=${a##*id-of-}
	echo "$tick $locked $c" >> "$T/activations"
	if [ "$locked" = 1 ]; then echo "$c" > "$T/pending"
	else echo "$c" > "$T/active"; : > "$T/pending"; echo "$tick" > "$T/switched_at"; fi ;;
*) echo "unexpected qmicli $*" >&2 ;;
esac
F
cat > "$t/bin/nmcli" <<'F'
#!/bin/sh
case "$*" in "radio wwan") echo enabled ;; *"DEVICE,TYPE,STATE device") echo "qrtr0:gsm:connected" ;; esac
F
printf '#!/bin/sh\n' > "$t/bin/journalctl"
chmod +x "$t/bin/"*

run() { # locked until (s), goes back after (s, or empty), limit of the made-up clock
	echo 0 > "$t/tick"; echo "$1" > "$t/locked_until"; printf '%s' "$2" > "$t/back_after"; echo "$3" > "$t/limit"
	echo H3G_UK_Commercial > "$t/active"; : > "$t/pending"; : > "$t/activations"; : > "$t/switched_at"
	# the shell's own word about a run that was ended ("Terminated") goes nowhere
	{ T=$t PATH=$t/bin:$PATH sh "$src" > "$t/out" 2>&1; } 2> /dev/null
	while_locked=$(awk '$2 == 1' "$t/activations" | wc -l | tr -d ' ')
	unlocked=$(awk '$2 == 0' "$t/activations" | wc -l | tr -d ' ')
	first=$(awk '$2 == 0 { print $1; exit }' "$t/activations")
}
check() { # name, got, expected
	if [ "$2" = "$3" ]; then echo "ok:   $1"; else echo "FAIL: $1: got '$2', expected '$3'"; fails=$((fails + 1)); fi
}

run 0 "" 100000
check "no PIN: switched once, at once" "$while_locked/$unlocked/$first/$(cat "$t/active")" "0/1/0/ROW_Commercial"
check "no PIN: nothing said about waiting" "$(grep -c "waits for its PIN" "$t/out")" 0
check "no PIN: the watch ends after its ten minutes" "$(cat "$t/tick")" 600

run 1380 "" 100000
check "PIN after 23 minutes: nothing switched while locked" "$while_locked" 0
check "PIN after 23 minutes: switched once it is in, and it holds" "$unlocked/$(cat "$t/active")/$(cat "$t/pending")" "1/ROW_Commercial/"
check "PIN after 23 minutes: switched within 10 s of the PIN" "$([ "${first:-99999}" -ge 1380 ] && [ "${first:-99999}" -le 1390 ] && echo yes || echo "no: $first")" yes
check "PIN after 23 minutes: says it waits, once, and that it is unlocked" "$(grep -c "waits for its PIN" "$t/out")/$(grep -c "is unlocked" "$t/out")" "1/1"
check "PIN after 23 minutes: the ten minutes begin at the PIN" "$([ "$(cat "$t/tick")" -ge 1980 ] && [ "$(cat "$t/tick")" -le 2000 ] && echo yes || echo "no: $(cat "$t/tick")")" yes

run 100 20 100000
check "a modem that goes back each time: three switches, then left alone" "$while_locked/$unlocked/$(grep -c "three times; leaving it" "$t/out")" "0/3/1"

run 1000000000 "" 900
check "a PIN that never comes: nothing switched in fifteen minutes" "$while_locked/$unlocked/$(cat "$t/active")" "0/0/H3G_UK_Commercial"
check "a PIN that never comes: still waiting, said once" "$(grep -c "waits for its PIN" "$t/out")" 1

echo; [ $fails -eq 0 ] && echo "all passed" || echo "$fails failed"; exit $fails
