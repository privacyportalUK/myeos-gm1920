#!/bin/sh
# Tests for 20-myeos-charge-hold.sh. Runs the hook against a pretend
# /sys/class/power_supply with stand-ins for plymouth, iskey, poweroff and
# sleep, so it is safe anywhere. Run it with the shell the initramfs uses:
#
#   busybox ash test-charge-hold.sh [path/to/20-myeos-charge-hold.sh]
#
# Each "tick" is one sleep of the hook; a scenario may change the pretend
# hardware at a given tick.

HOOK=${1:-$(dirname "$0")/20-myeos-charge-hold.sh}
SH=${TEST_SHELL:-sh}
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
pass=0
fail=0

mkdir -p "$T/bin"
cat > "$T/bin/plymouth" <<'EOF'
#!/bin/sh
[ "$1" = "--ping" ] && exit 0
[ "$1" = "display-message" ] && echo "MSG: $(echo "$3" | tr '\n' '|')" >> "$OUT"
exit 0
EOF
cat > "$T/bin/iskey" <<'EOF'
#!/bin/sh
[ -e "$WORLD/key" ]
EOF
cat > "$T/bin/poweroff" <<'EOF'
#!/bin/sh
echo "POWEROFF" >> "$OUT"
EOF
cat > "$T/bin/sync" <<'EOF'
#!/bin/sh
exit 0
EOF
# One tick: count it, then let the scenario change the world
cat > "$T/bin/fakesleep" <<'EOF'
#!/bin/sh
n=$(($(cat "$WORLD/tick") + 1))
echo "$n" > "$WORLD/tick"
[ -x "$WORLD/on-tick" ] && "$WORLD/on-tick" "$n"
# A hook that never ends would hang the suite
[ "$n" -gt 400 ] && { echo "RUNAWAY" >> "$OUT"; kill "$PPID"; }
exit 0
EOF
chmod +x "$T/bin/"*

# world <battery level or "none"> <charger online 0/1> [battery current in uA]
world() {
	rm -rf "$T/world"
	mkdir -p "$T/world/ps/usb"
	WORLD=$T/world
	OUT=$T/world/out
	: > "$OUT"
	echo 0 > "$WORLD/tick"
	echo USB > "$WORLD/ps/usb/type"
	echo "$2" > "$WORLD/ps/usb/online"
	if [ "$1" != none ]; then
		mkdir -p "$WORLD/ps/bat"
		echo Battery > "$WORLD/ps/bat/type"
		echo "$1" > "$WORLD/ps/bat/capacity"
		echo "${3:-340000}" > "$WORLD/ps/bat/current_now"
	fi
}

on_tick() {
	{
		echo '#!/bin/sh'
		echo 'W=$(dirname "$0")'
		cat
	} > "$WORLD/on-tick"
	chmod +x "$WORLD/on-tick"
}

run() {
	WORLD=$WORLD OUT=$OUT PATH="$T/bin:$PATH" MYEOS_PS_ROOT="$WORLD/ps" \
		MYEOS_KMSG="$OUT" MYEOS_SLEEP=fakesleep \
		MYEOS_CHARGE_HOLD_TEST="${TEST_FILE:-$WORLD/no-test-file}" \
		"$SH" "$HOOK"
	rc=$?
	TEST_FILE=
}

# check <name> <expected exit> <pattern that must appear>... [! <pattern that must not>...]
check() {
	name=$1
	want_rc=$2
	shift 2
	ok=1
	[ "$rc" = "$want_rc" ] || { ok=0; echo "  exit $rc, expected $want_rc"; }
	must=1
	for pat in "$@"; do
		if [ "$pat" = "!" ]; then
			must=0
			continue
		fi
		if grep -q -- "$pat" "$OUT"; then
			[ "$must" = 1 ] || { ok=0; echo "  unexpected: $pat"; }
		else
			[ "$must" = 0 ] || { ok=0; echo "  missing: $pat"; }
		fi
	done
	if [ "$ok" = 1 ]; then
		pass=$((pass + 1))
		echo "ok   $name (ticks: $(cat "$WORLD/tick"))"
	else
		fail=$((fail + 1))
		echo "FAIL $name"
		sed 's/^/    | /' "$OUT"
	fi
}

world 60 1
run
check "healthy battery starts at once" 0 "battery at 60%: starting normally" ! "MSG:" "POWEROFF"

world 3 0
run
check "3% without a charger starts (the system handles it)" 0 "no charger: starting normally" ! "MSG:" "POWEROFF"

world 2 1
on_tick <<'EOF'
case "$1" in
30) echo 3 > "$W/ps/bat/capacity" ;;
60) echo 4 > "$W/ps/bat/capacity" ;;
90) echo 5 > "$W/ps/bat/capacity" ;;
esac
EOF
run
check "2% on a charger holds, shows each level, starts at 5%" 0 \
	"holding until 5%" "MSG: Charging  2%|MyeOS starts at 5%" "MSG: Charging  3%" \
	"MSG: Charging  4%" "battery at 5% after" "MSG: Loading" ! "POWEROFF" "too weak"

world 1 0
run
check "1% without a charger asks for one, then powers off" 0 \
	"MSG: Battery empty|Connect a charger" "no charger: powering off" "POWEROFF" ! "Charging"

world 1 0
on_tick <<'EOF'
case "$1" in
5) echo 1 > "$W/ps/usb/online" ;;
20) echo 5 > "$W/ps/bat/capacity" ;;
esac
EOF
run
check "a charger connected during the wait leads to a hold, then a start" 0 \
	"MSG: Battery empty" "MSG: Charging  1%" "battery at 5% after" ! "POWEROFF"

world 2 1
on_tick <<'EOF'
[ "$1" = 3 ] && touch "$W/key"
exit 0
EOF
run
check "a held button ends the hold" 0 "MSG: Charging  2%" "button held after" ! "POWEROFF"

world 1 0
on_tick <<'EOF'
[ "$1" = 3 ] && touch "$W/key"
exit 0
EOF
run
check "a held button skips the power-off" 0 "MSG: Battery empty" "starting without a charger" ! "POWEROFF"

world none 1
run
check "no fuel gauge: starts after five seconds" 0 "no battery gauge found" ! "MSG:" "POWEROFF"

world 2 1
echo "n/a" > "$WORLD/ps/bat/capacity"
run
check "unreadable level is treated as no gauge" 0 "no battery gauge found" ! "MSG:" "POWEROFF"

world 2 1 -150000
on_tick <<'EOF'
[ "$1" = 140 ] && echo 5 > "$W/ps/bat/capacity"
exit 0
EOF
run
check "a battery still draining after two minutes: weak charger warning" 0 \
	"MSG: Charging  2%|MyeOS starts at 5%|This charger is too weak. Use a wall charger" \
	"battery at 5% after" ! "POWEROFF"

world 2 1
on_tick <<'EOF'
[ "$1" = 10 ] && echo 0 > "$W/ps/usb/online"
exit 0
EOF
run
check "charger pulled at 2%: asks for it back, then powers off" 0 \
	"MSG: Charging  2%" "MSG: Battery empty" "POWEROFF"

world 2 1
on_tick <<'EOF'
case "$1" in
5) echo 4 > "$W/ps/bat/capacity" ;;
10) echo 0 > "$W/ps/usb/online" ;;
esac
EOF
run
check "charger pulled at 4%: starts" 0 "charger removed at 4%: starting" ! "POWEROFF"

world 60 1
TEST_FILE=$T/testconf
printf 'FAKE_CAPACITY=2\nTEST_SECONDS=7\n' > "$TEST_FILE"
run
check "test mode: pretends 2% for seven seconds on a full battery" 0 \
	"MSG: Charging  2%" "test hold of 7s over" "MSG: Loading" ! "POWEROFF"

world 60 1
TEST_FILE=$T/testconf
printf 'FAKE_CAPACITY=2\n' > "$TEST_FILE"
run
check "test mode without a duration still ends (30 s)" 0 "test hold of 30s over" ! "POWEROFF" "RUNAWAY"

echo
echo "$pass passed, $fail failed"
[ "$fail" = 0 ]
