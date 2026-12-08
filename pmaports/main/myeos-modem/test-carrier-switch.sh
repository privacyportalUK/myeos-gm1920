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
#
# The operator's settings for calls: a stand-in for ims-settings notes each "save" and "apply" with the
# made-up time and the file then active, and the made-up modem remembers whose settings for calls it has:
# an activation puts the activated file's own in place, an "apply" the kept ones, and a "diff" says 25
# differ when the modem's are not the kept ones. IMS_LATE=N makes the modem put the active file's own
# back once more N s after an activation, as a modem that was not done would. The real ims-settings and
# the real carrier.conf are never used here.
#
# After its ten minutes the script listens to ModemManager with "gdbus monitor". The stand-in for gdbus
# plays out the changes of mode a run was given, each some made-up seconds after the last (a change
# switches 5G off in the made-up modem, as a write does), and then ends the run.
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
[ "$n" -lt "$(cat "$T/limit")" ] || kill "$(cat "$T/pid")"
F
cat > "$t/bin/gdbus" <<'F'
#!/bin/sh
[ -s "$T/watch_from" ] || cat "$T/tick" > "$T/watch_from"
while IFS='|' read -r after modes; do
	[ -n "$after" ] || continue
	echo $(($(cat "$T/tick") + after)) > "$T/tick"
	echo "$modes" > "$T/modes"; echo off > "$T/nr"
	echo "/org/freedesktop/ModemManager1/Modem/0: org.freedesktop.DBus.Properties.PropertiesChanged ('org.freedesktop.ModemManager1.Modem.Signal', {'Lte': <{'rsrp': <-100.0>}>}, @as [])"
	echo "/org/freedesktop/ModemManager1/Modem/0: org.freedesktop.DBus.Properties.PropertiesChanged ('org.freedesktop.ModemManager1.Modem', {'CurrentModes': <(uint32 30, uint32 8)>}, @as [])"
	# real time for the script to deal with it
	/bin/sleep 1
done < "$T/events"
: > "$T/events"
kill "$(cat "$T/pid")"
/bin/sleep 0.3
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
	echo H3G_UK_Commercial > "$T/active"; : > "$T/switched_at"; echo H3G_UK_Commercial > "$T/ims_on"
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
	else echo "$c" > "$T/active"; : > "$T/pending"; echo "$tick" > "$T/switched_at"; echo on > "$T/nr"; echo "$c" > "$T/ims_on"
		[ ! -s "$T/ims_late" ] || echo $((tick + $(cat "$T/ims_late"))) > "$T/ims_late_at"; fi ;;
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
cat > "$t/bin/ims-settings" <<'F'
#!/bin/sh
echo "$(cat "$T/tick") $1 $(basename "$2") $(cat "$T/active")" >> "$T/ims"
# a modem that was not done: it puts the active file's own settings back once more
if [ -s "$T/ims_late_at" ] && [ "$(cat "$T/tick")" -ge "$(cat "$T/ims_late_at")" ]; then
	cat "$T/active" > "$T/ims_on"; : > "$T/ims_late_at"
fi
case "$1" in
diff)
	if [ "$(cat "$T/ims_on")" = "$(cat "$2" 2> /dev/null)" ]; then n=0; else n=25; fi
	echo "ims-settings: $n setting(s) differ from the saved ones" ;;
save)
	if [ -s "$T/ims_nosave" ]; then echo "ims-settings: the modem has no IMS settings service"; exit 2; fi
	mkdir -p "$(dirname "$2")"; cat "$T/ims_on" > "$2"
	echo "ims-settings: saved 14 groups, 115 settings" ;;
apply)
	n=$(cat "$T/ims_fail")
	if [ "$n" -gt 0 ]; then
		echo $((n - 1)) > "$T/ims_fail"
		echo "ims-settings: wrote 25 settings in 8 groups; 3 still differ"; exit 1
	fi
	cat "$2" > "$T/ims_on"
	echo "ims-settings: wrote 25 settings in 8 groups; all read back as saved" ;;
esac
F
chmod +x "$t/bin/"*

run() { # locked until (s), goes back after (s, or empty), limit of the made-up clock, [modes], [active file],
	# [ModemManager shows the modem from (s)], [the modem sets itself up for (s) after the PIN],
	# [changes of mode once the script listens: lines of "seconds after the last|modes"]
	echo "${6:-0}" > "$t/mm_from"; echo "${7:-0}" > "$t/init_for"
	printf '%s\n' "${8:-}" > "$t/events"; : > "$t/watch_from"
	echo 0 > "$t/tick"; echo "$1" > "$t/locked_until"; printf '%s' "$2" > "$t/back_after"; echo "$3" > "$t/limit"
	echo "${5:-H3G_UK_Commercial}" > "$t/active"; : > "$t/pending"; : > "$t/activations"; : > "$t/switched_at"
	echo "${4:-allowed: 2g, 3g, 4g, 5g; preferred: 4g}" > "$t/modes"; echo on > "$t/nr"; : > "$t/modewrites"
	# settings for calls: the modem starts with those of its active file. Set before a run: IMS_FAIL (so many
	# "apply" fail first), IMS_NOSAVE (a "save" fails), IMS_KEPT (a set kept at an earlier start), CONF (lines
	# for carrier.conf)
	: > "$t/ims"; cat "$t/active" > "$t/ims_on"; echo "${IMS_FAIL:-0}" > "$t/ims_fail"; printf '%s' "${IMS_NOSAVE:-}" > "$t/ims_nosave"
	printf '%s' "${IMS_LATE:-}" > "$t/ims_late"; : > "$t/ims_late_at"
	rm -rf "$t/keep"; [ -z "${IMS_KEPT:-}" ] || { mkdir "$t/keep"; echo "$IMS_KEPT" > "$t/keep/ims-$IMS_KEPT.json"; }
	printf '%s\n' "${CONF:-}" > "$t/carrier.conf"
	# the shell's own word about a run that was ended ("Terminated") goes nowhere
	{ T=$t PATH=$t/bin:$PATH MYEOS_IMS_SETTINGS=$t/bin/ims-settings MYEOS_IMS_KEEP=$t/keep MYEOS_CARRIER_CONF=$t/carrier.conf \
		sh "$src" > "$t/out" 2>&1 & echo $! > "$t/pid"; wait; } 2> /dev/null
	saves=$(grep -c " save " "$t/ims"); applies=$(grep -c " apply " "$t/ims")
	# a shell may keep what was set in front of "run": the next run starts plain
	IMS_FAIL=; IMS_NOSAVE=; IMS_KEPT=; CONF=; IMS_LATE=
	later=$(awk -v w="$(cat "$t/watch_from")" 'w != "" && $1 >= w && $1 > 0' "$t/activations" | wc -l | tr -d ' ')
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
check "no PIN: the SIM's file's settings for calls kept before the switch, written 6 s after it (two looks), looked at once a round later" "$(awk '{ printf "%s %s %s;", $1, $2, $4 }' "$t/ims")" "0 save H3G_UK_Commercial;3 diff ROW_Commercial;6 diff ROW_Commercial;6 apply ROW_Commercial;36 diff ROW_Commercial;"
check "no PIN: the modem ends on the wanted file with the SIM's file's settings for calls" "$(cat "$t/active")/$(cat "$t/ims_on")" "ROW_Commercial/H3G_UK_Commercial"
check "no PIN: both said" "$(grep -c "kept H3G_UK_Commercial's settings for calls (saved 14 groups, 115 settings)" "$t/out")/$(grep -c "H3G_UK_Commercial's settings for calls are on ROW_Commercial" "$t/out")" "1/1"
# (606, not 600: the two looks before the settings for calls are written took 6 s of the first round)
check "no PIN: after its ten minutes it listens for changes of mode, and says so" "$(cat "$t/watch_from")/$(grep -c "watching for changes of the network modes" "$t/out")" "606/1"

run 1380 "" 100000
check "PIN after 23 minutes: nothing switched while locked" "$while_locked" 0
check "PIN after 23 minutes: switched once it is in, and it holds" "$unlocked/$(cat "$t/active")/$(cat "$t/pending")" "1/ROW_Commercial/"
check "PIN after 23 minutes: no settings for calls read or written while locked, then kept and written once" "$(awk '$1 < 1380' "$t/ims" | wc -l | tr -d ' ')/$saves/$applies/$(cat "$t/ims_on")" "0/1/1/H3G_UK_Commercial"
check "PIN after 23 minutes: switched within 10 s of the PIN" "$([ "${first:-99999}" -ge 1380 ] && [ "${first:-99999}" -le 1390 ] && echo yes || echo "no: $first")" yes
check "PIN after 23 minutes: says it waits, once, and that it is unlocked" "$(grep -c "waits for its PIN" "$t/out")/$(grep -c "is unlocked" "$t/out")" "1/1"
check "PIN after 23 minutes: the ten minutes begin at the PIN" "$([ "$(cat "$t/watch_from")" -ge 1980 ] && [ "$(cat "$t/watch_from")" -le 2000 ] && echo yes || echo "no: $(cat "$t/watch_from")")" yes

run 100 20 100000
check "a modem that goes back each time: three switches, then left alone" "$while_locked/$unlocked/$(grep -c "three times; leaving it" "$t/out")" "0/3/1"
check "a modem that goes back each time: its settings kept at each switch, never written on a file that is not the wanted one" "$saves/$(awk '$2 == "apply" && $4 != "ROW_Commercial"' "$t/ims" | wc -l | tr -d ' ')" "3/0"
check "a modem that goes back each time: it listens for changes of mode all the same" "$(grep -c "watching for changes" "$t/out")" 1

run 1000000000 "" 900
check "a PIN that never comes: nothing switched in fifteen minutes" "$while_locked/$unlocked/$(cat "$t/active")" "0/0/H3G_UK_Commercial"
check "a PIN that never comes: still waiting, said once" "$(grep -c "waits for its PIN" "$t/out")" 1

run 0 "" 100000 "allowed: 2g, 3g, 4g; preferred: 4g"
check "modes without 5G, the SIM's own file: modes written once, then the switch, and 5G is on" "$(wc -l < "$t/modewrites" | tr -d ' ')/$unlocked/$(cat "$t/active")/$(cat "$t/nr")" "1/1/ROW_Commercial/on"

run 0 "" 100000 "allowed: 2g, 3g, 4g; preferred: 4g" ROW_Commercial
check "modes without 5G, already on the wanted file: modes written once, the file activated again, and 5G is on" "$(wc -l < "$t/modewrites" | tr -d ' ')/$unlocked/$(cat "$t/modes")/$(cat "$t/nr")" "1/1/allowed: 2g, 3g, 4g, 5g; preferred: 4g/on"
check "modes without 5G, already on the wanted file: no settings for calls kept or written (none are known for this SIM)" "$saves/$applies" "0/0"
check "modes without 5G, already on the wanted file: says why" "$(grep -c "activating ROW_Commercial again" "$t/out")" 1

run 0 "" 100000 "allowed: 2g, 3g, 4g; preferred: 4g" EE_Commercial
check "modes without 5G, a file that is not replaced: modes written once, that file activated again" "$(wc -l < "$t/modewrites" | tr -d ' ')/$unlocked/$(cat "$t/active")/$(cat "$t/nr")" "1/1/EE_Commercial/on"
check "a file that is not replaced: its settings for calls are its own, nothing kept or written" "$saves/$applies/$(cat "$t/ims_on")" "0/0/EE_Commercial"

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

run 0 "" 100000 "" "" 0 0 "50|allowed: 3g, 4g, 5g; preferred: 4g"
check "later, a mode chosen that keeps 5G: the active file activated again, 5G on, the choice kept" "$later/$(cat "$t/active")/$(cat "$t/nr")/$(cat "$t/modes")" "1/ROW_Commercial/on/allowed: 3g, 4g, 5g; preferred: 4g"
check "later, a mode chosen that keeps 5G: the activation took the settings for calls away, and they are written again 6 s after it" "$applies/$(awk '$2 == "apply" { l = $1 "/" $2 "/" $4 } END { print l }' "$t/ims")/$(cat "$t/ims_on")" "2/665/apply/ROW_Commercial/H3G_UK_Commercial"
check "later, a mode chosen that keeps 5G: three seconds after the change, and said" "$(awk 'END { print $1 }' "$t/activations")/$(grep -c "activating ROW_Commercial again" "$t/out")" "659/1"

run 0 "" 100000 "" "" 0 0 "50|allowed: 2g, 3g, 4g; preferred: 4g
100|allowed: 2g, 3g, 4g, 5g; preferred: 4g"
check "later, 5G taken out and put back: nothing done without 5G, activated once it is back" "$later/$(grep -c "no 5G in them" "$t/out")/$(cat "$t/nr")/$(awk 'END { print $1 }' "$t/activations")" "1/1/on/762"

run 0 "" 100000 "" "" 0 0 "50|allowed: 2g, 3g, 4g, 5g; preferred: 4g"
check "later, a signal with the modes as they were: nothing done" "$later/$(grep -c "the modes are now" "$t/out")" "0/0"

run 0 "" 100000 "allowed: 2g, 3g, 4g; preferred: 4g"
check "modes written and the SIM's own file: settings for calls written once, after the switch" "$saves/$applies/$(cat "$t/active")/$(cat "$t/ims_on")" "1/1/ROW_Commercial/H3G_UK_Commercial"

IMS_FAIL=2 run 0 "" 100000
check "settings for calls that do not take twice: tried again each round, third time right" "$applies/$(grep -c "did not all take" "$t/out")/$(awk '$2 == "apply" { printf "%s ", $1 }' "$t/ims")/$(cat "$t/ims_on")" "3/2/6 36 66 /H3G_UK_Commercial"

IMS_FAIL=99 run 0 "" 100000
check "settings for calls that never take: five tries, said, and left" "$applies/$(grep -c "five tries" "$t/out")/$(cat "$t/active")/$(cat "$t/ims_on")" "5/1/ROW_Commercial/ROW_Commercial"

IMS_LATE=10 run 0 "" 100000
check "a modem that puts the wanted file's settings back 10 s after the switch: seen a round later and written again" "$(awk '$2 == "apply" { printf "%s ", $1 }' "$t/ims")/$(grep -c "settings for calls back after they were written; writing them again" "$t/out")/$(cat "$t/ims_on")" "6 36 /1/H3G_UK_Commercial"

IMS_LATE=4 run 0 "" 100000
check "a modem that is still putting settings in place at the first looks: written once they hold" "$(awk '$2 == "apply" { printf "%s ", $1 }' "$t/ims")/$(cat "$t/ims_on")" "6 /H3G_UK_Commercial"

IMS_NOSAVE=1 run 0 "" 100000
check "settings for calls that cannot be read, none kept before: the switch is made all the same, nothing written, said" "$unlocked/$applies/$(cat "$t/active")/$(grep -c "could not be read (the modem has no IMS settings service); calls run on ROW_Commercial's" "$t/out")" "1/0/ROW_Commercial/1"

IMS_NOSAVE=1 IMS_KEPT=H3G_UK_Commercial run 0 "" 100000
check "settings for calls that cannot be read, a set kept at an earlier start: that set is written" "$applies/$(cat "$t/ims_on")/$(grep -c "using the ones kept before" "$t/out")" "1/H3G_UK_Commercial/1"

CONF='CARRY_IMS="no"' run 0 "" 100000
check "CARRY_IMS=no: the switch is made, the settings for calls are not touched" "$unlocked/$saves/$applies/$(cat "$t/active")/$(cat "$t/ims_on")" "1/0/0/ROW_Commercial/ROW_Commercial"

CONF='WANT="EE_Commercial"' run 0 "" 100000
check "carrier.conf is read: another wanted file is switched to, with the SIM's file's settings for calls" "$(cat "$t/active")/$(cat "$t/ims_on")" "EE_Commercial/H3G_UK_Commercial"

echo; [ $fails -eq 0 ] && echo "all passed" || echo "$fails failed"; exit $fails
