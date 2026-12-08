#!/bin/sh
# Checks carrier-config's switch to the carrier file that allows 5G, with stand-ins for mmcli, qmicli,
# nmcli, journalctl, sleep and date: no modem is touched, and time is made up (a "sleep 30" takes no time
# and moves the made-up clock on 30 s).
#   sh test-carrier-switch.sh [path to carrier-config]
#
# The made-up modem behaves as the phone's did on 8 December 2026: it picks H3G_UK_Commercial by the SIM;
# while it is locked (the SIM waits for its PIN) an activation only leaves the wanted file pending;
# unlocked, an activation takes effect at once. And once its network modes are written it does no 5G
# until a carrier file is activated. As on the start of 8 December with the PIN: ModemManager shows the
# modem only some way into a start (until then mmcli has nothing to say, and the modem itself gives the
# SIM's PIN state), and after the PIN the modem is "initializing" for a while, in which an activation
# is left pending as it is while locked.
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
tick=$(cat "$T/tick")
if [ "$tick" -lt "$(cat "$T/locked_until")" ]; then s=locked
elif [ "$tick" -lt $(($(cat "$T/locked_until") + $(cat "$T/init_for"))) ]; then s=initializing
else s=connected; fi
# ModemManager does not show the modem yet
[ "$tick" -ge "$(cat "$T/mm_from")" ] || exit 0
case "$*" in
*--set-allowed-modes=*)
	a="$*"; m=${a##*--set-allowed-modes=}; m=${m%% *}; p=${a##*--set-preferred-mode=}; p=${p%% *}
	echo "allowed: $(echo "$m" | sed 's/|/, /g'); preferred: $p" > "$T/modes"
	echo off > "$T/nr"; echo "$(cat "$T/tick")" >> "$T/modewrites" ;;
*)
	echo "modem.generic.state                             : $s"
	echo "modem.generic.current-modes                     : $(cat "$T/modes")" ;;
esac
F
cat > "$t/bin/qmicli" <<'F'
#!/bin/sh
tick=$(cat "$T/tick")
# "locked" here: locked, or setting itself up after the PIN; an activation is then only left pending
if [ "$tick" -lt $(($(cat "$T/locked_until") + $(cat "$T/init_for"))) ]; then locked=1; else locked=0; fi
# a modem that goes back to the file it picked by the SIM, some seconds after every switch
if [ -s "$T/back_after" ] && [ -s "$T/switched_at" ] && [ $((tick - $(cat "$T/switched_at"))) -ge "$(cat "$T/back_after")" ]; then
	echo H3G_UK_Commercial > "$T/active"; : > "$T/switched_at"
fi
case "$*" in
*--pdc-list-configs=software*)
	for c in ROW_Commercial H3G_UK_Commercial Telefonica_UK_Commercial EE_Commercial; do
		if [ "$c" = "$(cat "$T/active")" ]; then st=Active
		elif [ "$c" = "$(cat "$T/pending")" ]; then st=Pending
		else st=Inactive; fi
		printf 'Configuration:\n\tDescription: %s\n\tType: software\n\tStatus: %s\n\tID: id-of-%s\n' "$c" "$st" "$c"
	done ;;
*--pdc-activate-config=software,id-of-*)
	a="$*"; c=${a##*id-of-}
	echo "$tick $locked $c" >> "$T/activations"
	if [ "$locked" = 1 ]; then echo "$c" > "$T/pending"
	else echo "$c" > "$T/active"; : > "$T/pending"; echo "$tick" > "$T/switched_at"; echo on > "$T/nr"; fi ;;
*--uim-get-card-status*)
	if [ "$tick" -lt "$(cat "$T/locked_until")" ]; then echo "	PIN1 state: 'enabled-not-verified'"
	elif [ "$(cat "$T/locked_until")" -gt 0 ]; then echo "	PIN1 state: 'enabled-verified'"
	else echo "	PIN1 state: 'disabled'"; fi ;;
*) echo "unexpected qmicli $*" >&2 ;;
esac
F
cat > "$t/bin/nmcli" <<'F'
#!/bin/sh
case "$*" in "radio wwan") echo enabled ;; *"DEVICE,TYPE,STATE device") echo "qrtr0:gsm:connected" ;; esac
F
printf '#!/bin/sh\n' > "$t/bin/journalctl"
chmod +x "$t/bin/"*

run() { # locked until (s), goes back after (s, or empty), limit of the made-up clock, [modes], [active file],
	# [ModemManager shows the modem from (s)], [the modem sets itself up for (s) after the PIN]
	echo "${6:-0}" > "$t/mm_from"; echo "${7:-0}" > "$t/init_for"
	echo 0 > "$t/tick"; echo "$1" > "$t/locked_until"; printf '%s' "$2" > "$t/back_after"; echo "$3" > "$t/limit"
	echo "${5:-H3G_UK_Commercial}" > "$t/active"; : > "$t/pending"; : > "$t/activations"; : > "$t/switched_at"
	echo "${4:-allowed: 2g, 3g, 4g, 5g; preferred: 4g}" > "$t/modes"; echo on > "$t/nr"; : > "$t/modewrites"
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

run 0 "" 100000 "allowed: 2g, 3g, 4g; preferred: 4g"
check "modes without 5G, the SIM's own file: modes written once, then the switch, and 5G is on" "$(wc -l < "$t/modewrites" | tr -d ' ')/$unlocked/$(cat "$t/active")/$(cat "$t/nr")" "1/1/ROW_Commercial/on"

run 0 "" 100000 "allowed: 2g, 3g, 4g; preferred: 4g" ROW_Commercial
check "modes without 5G, already on the wanted file: modes written once, the file activated again, and 5G is on" "$(wc -l < "$t/modewrites" | tr -d ' ')/$unlocked/$(cat "$t/modes")/$(cat "$t/nr")" "1/1/allowed: 2g, 3g, 4g, 5g; preferred: 4g/on"
check "modes without 5G, already on the wanted file: says why" "$(grep -c "activating ROW_Commercial again" "$t/out")" 1

run 0 "" 100000 "allowed: 2g, 3g, 4g; preferred: 4g" EE_Commercial
check "modes without 5G, a file that is not replaced: modes written once, that file activated again" "$(wc -l < "$t/modewrites" | tr -d ' ')/$unlocked/$(cat "$t/active")/$(cat "$t/nr")" "1/1/EE_Commercial/on"

run 0 "" 100000 "" ROW_Commercial
check "modes right, already on the wanted file: nothing written, nothing activated" "$(wc -l < "$t/modewrites" | tr -d ' ')/$unlocked/$(cat "$t/nr")" "0/0/on"

run 320 "" 100000 "" "" 30 25
check "PIN at 320 s, the modem shown from 30 s and 25 s setting itself up: one switch, none wasted" "$while_locked/$unlocked/$(cat "$t/active")/$(cat "$t/pending")" "0/1/ROW_Commercial/"
check "PIN at 320 s: switched once the modem is set up, within 10 s of that" "$([ "${first:-0}" -ge 345 ] && [ "${first:-0}" -le 355 ] && echo yes || echo "no: $first")" yes
check "PIN at 320 s: says it waits for the PIN, then for the modem, then that it is unlocked" "$(grep -c "waits for its PIN" "$t/out")/$(grep -c "waiting for the modem to set itself up" "$t/out")/$(grep -c "is unlocked" "$t/out")" "1/1/1"

run 0 "" 100000 "" "" 30
check "no PIN, the modem shown from 30 s: switched at once all the same" "$while_locked/$unlocked/$first/$(cat "$t/active")" "0/1/0/ROW_Commercial"

run 100 "" 100000 "" "" 0 100000
check "a modem that never sets itself up after the PIN: tried after two minutes all the same" "$([ "$(wc -l < "$t/activations" | tr -d ' ')" -ge 1 ] && awk 'NR == 1 { print ($1 >= 220 && $1 <= 235) ? "yes" : "no: " $1 }' "$t/activations")" yes

echo; [ $fails -eq 0 ] && echo "all passed" || echo "$fails failed"; exit $fails
