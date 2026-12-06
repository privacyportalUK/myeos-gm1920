#!/bin/sh
# MyeOS charge hold (initramfs hook, runs after the boot splash is up).
#
# A phone whose battery is flat must not start the full system: starting up
# draws more than a computer's USB port supplies, so the battery keeps
# falling, UPower powers the phone off at 2 %, the cable switches it straight
# back on, and it restarts for ever (this happened on 28 November 2026, about
# once every 50 seconds). The initramfs draws far less than the running
# system, so the phone waits here, showing the charge level, until the battery
# has enough to start. An iPhone does the same with its empty-battery screen.
#
#   battery above HOLD_AT              start normally
#   at or below HOLD_AT, charger on    wait until START_AT, showing the level
#   at or below OFF_AT, no charger     say so, wait briefly for one, power off
#
# Holding the power button or a volume button for a second ends the wait.
# The volume buttons then do what they always do in this initramfs (rescue
# shell, log dump). Anything unexpected, such as no fuel gauge or an
# unreadable value, means "start normally": this hook must never be the reason
# a phone does not boot.

HOLD_AT=3
START_AT=5
OFF_AT=2
NO_CHARGER_GRACE=15

PS_ROOT=${MYEOS_PS_ROOT:-/sys/class/power_supply}
# Optional overrides for testing, see README.md. Not installed by default.
TEST_CONF=${MYEOS_CHARGE_HOLD_TEST:-/etc/myeos/charge-hold.test}
FAKE_CAPACITY=
TEST_SECONDS=
# shellcheck disable=SC1090
[ -r "$TEST_CONF" ] && . "$TEST_CONF"
# A pretended level never changes, so a test hold always needs an end
[ -n "$FAKE_CAPACITY" ] && [ -z "$TEST_SECONDS" ] && TEST_SECONDS=30
# The test suite replaces sleep; ash may have it built in, so PATH cannot
SLEEP=${MYEOS_SLEEP:-sleep}

log() {
	echo "myeos-charge-hold: $*" >> "${MYEOS_KMSG:-/dev/kmsg}" 2>/dev/null || true
}

last_message=
say() {
	[ "$1" = "$last_message" ] && return
	last_message=$1
	log "screen: $(echo "$1" | tr '\n' ' ')"
	# The initramfs puts its own "Loading" on the splash beside the boot, without waiting for plymouthd
	# (splash_set_message in myeos-boost's init_functions_2nd.sh). Let that reach the screen first, so
	# that it cannot replace this message a moment later. At most three seconds.
	pending=0
	while ls /tmp/myeos-splash-pending.* > /dev/null 2>&1 && [ "$pending" -lt 30 ]; do
		sleep 0.1
		pending=$((pending + 1))
	done
	if plymouth --ping 2>/dev/null; then
		plymouth display-message --text "$1" 2>/dev/null || true
	fi
}

is_number() {
	case "$1" in
	'' | *[!0-9-]*) return 1 ;;
	esac
	return 0
}

# Directory of the first power supply that is a battery and reports a level
find_battery() {
	for d in "$PS_ROOT"/*; do
		[ "$(cat "$d/type" 2>/dev/null)" = Battery ] || continue
		is_number "$(cat "$d/capacity" 2>/dev/null)" || continue
		echo "$d"
		return 0
	done
	return 1
}

capacity() {
	if [ -n "$FAKE_CAPACITY" ]; then
		echo "$FAKE_CAPACITY"
		return
	fi
	cat "$battery/capacity" 2>/dev/null
}

# Battery current in mA, positive while it is gaining charge; empty if unknown
battery_ma() {
	ua=$(cat "$battery/current_now" 2>/dev/null)
	is_number "$ua" || return 0
	echo $((ua / 1000))
}

charger_online() {
	for d in "$PS_ROOT"/*; do
		[ "$(cat "$d/type" 2>/dev/null)" = Battery ] && continue
		[ "$(cat "$d/online" 2>/dev/null)" = 1 ] && return 0
	done
	return 1
}

key_held() {
	iskey KEY_POWER KEY_VOLUMEDOWN KEY_VOLUMEUP KEY_LEFTCTRL KEY_LEFTSHIFT 2>/dev/null
}

# No charger and nothing left: give the owner a moment to plug one in.
# Returns 0 if a charger appeared, 1 if a key ended the wait; otherwise the
# phone powers off and this does not return.
wait_for_charger_or_power_off() {
	say "Battery empty
Connect a charger"
	n=0
	while [ "$n" -lt "$NO_CHARGER_GRACE" ]; do
		charger_online && return 0
		if key_held; then
			log "button held: starting without a charger"
			return 1
		fi
		$SLEEP 1
		n=$((n + 1))
	done
	log "battery at ${cap}% and no charger: powering off"
	sync
	poweroff -f
	# poweroff -f does not return on the phone; in tests it is a stub
	exit 0
}

# The gauge can appear a moment after the splash; give it five seconds.
battery=
n=0
while [ "$n" -lt 5 ]; do
	battery=$(find_battery) && break
	$SLEEP 1
	n=$((n + 1))
done
if [ -z "$battery" ]; then
	log "no battery gauge found: starting normally"
	exit 0
fi

cap=$(capacity)
if ! is_number "$cap"; then
	log "battery level unreadable: starting normally"
	exit 0
fi
if [ "$cap" -gt "$HOLD_AT" ]; then
	log "battery at ${cap}%: starting normally"
	exit 0
fi

if ! charger_online; then
	if [ "$cap" -gt "$OFF_AT" ]; then
		log "battery at ${cap}%, no charger: starting normally"
		exit 0
	fi
	if ! wait_for_charger_or_power_off; then
		exit 0
	fi
fi

log "battery at ${cap}% with a charger: holding until ${START_AT}%"
elapsed=0
while :; do
	cap=$(capacity)
	is_number "$cap" || { log "battery level unreadable: starting"; break; }
	if [ -z "$FAKE_CAPACITY" ] && [ "$cap" -ge "$START_AT" ]; then
		log "battery at ${cap}% after ${elapsed}s: starting"
		break
	fi
	if [ -n "$TEST_SECONDS" ] && [ "$elapsed" -ge "$TEST_SECONDS" ]; then
		log "test hold of ${TEST_SECONDS}s over: starting"
		break
	fi
	if key_held; then
		log "button held after ${elapsed}s at ${cap}%: starting"
		break
	fi
	if ! charger_online; then
		if [ "$cap" -gt "$OFF_AT" ]; then
			log "charger removed at ${cap}%: starting"
			break
		fi
		wait_for_charger_or_power_off || break
	fi

	ma=$(battery_ma)
	text="Charging  ${cap}%
MyeOS starts at ${START_AT}%"
	# After two minutes, a battery that is still losing charge means the
	# charger cannot keep up even with the system idle like this.
	if [ "$elapsed" -ge 120 ] && [ -n "$ma" ] && [ "$ma" -le 0 ]; then
		text="$text
This charger is too weak. Use a wall charger"
	fi
	say "$text"

	# For the log, so a slow charge can be read back later: every ten
	# seconds in the first minute, then once a minute
	if [ $((elapsed % 60)) -eq 0 ] ||
		{ [ "$elapsed" -lt 60 ] && [ $((elapsed % 10)) -eq 0 ]; }; then
		log "holding: ${cap}% ${ma:-?} mA after ${elapsed}s"
	fi

	$SLEEP 1
	elapsed=$((elapsed + 1))
done

say "Loading"
exit 0
