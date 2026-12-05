#!/bin/sh
# MyeOS auto-reboot: restart the phone when it has stayed locked for too long.
#
# After a reboot nobody is logged in: the session's keys and unlocked secrets
# are gone from memory, and with disk encryption so is the disk key ("before
# first unlock"). A phone that is seized while locked therefore ends up in
# that state by itself after TIMEOUT_HOURS, instead of staying in the far
# more exposed "after first unlock" state for as long as it has power.
#
# The clock starts when the session locks and is cleared by any unlock. With
# nobody logged in there is nothing to protect, so nothing happens. Like
# GrapheneOS, it only runs once the phone has been unlocked since it started:
# with automatic login (myeos-autologin) the session starts locked, and a
# phone nobody has unlocked is already as it would be after a reboot. An
# unlock counts when seen here or when autolock@myeos has noted it
# (/run/user/*/myeos-unlocked-once), so a quick unlock between two polls is
# not missed. A reboot
# is put off while an answered call is in progress, for at most
# CALL_GRACE_SECONDS in total: ringing does not count, and nobody can hold the
# reboot off for good by keeping a call open.

CONF=/etc/myeos/auto-reboot.conf
STATE=/run/myeos-auto-reboot
TIMEOUT_HOURS=18
POLL_SECONDS=60
CALL_GRACE_SECONDS=1800
[ -r "$CONF" ] && . "$CONF"

now() { cut -d. -f1 /proc/uptime; }

# "locked", "unlocked" or "none" for the graphical user sessions on seat0
session_state() {
	found=none
	for s in $(loginctl list-sessions --no-legend 2>/dev/null | awk '{print $1}'); do
		[ "$(loginctl show-session "$s" -p Class --value 2>/dev/null)" = user ] || continue
		[ "$(loginctl show-session "$s" -p Seat --value 2>/dev/null)" = seat0 ] || continue
		if [ "$(loginctl show-session "$s" -p LockedHint --value 2>/dev/null)" = yes ]; then
			[ "$found" = none ] && found=locked
		else
			found=unlocked
		fi
	done
	echo "$found"
}

unlocked_since_start() {
	[ -n "$seen_unlocked" ] && return 0
	for f in /run/user/*/myeos-unlocked-once; do [ -e "$f" ] && return 0; done
	return 1
}

call_in_progress() {
	command -v mmcli >/dev/null 2>&1 || return 1
	mmcli -m any --voice-list-calls 2>/dev/null | grep -qE "\((active|held)\)"
}

case "$TIMEOUT_HOURS" in
	''|*[!0-9]*) echo "auto-reboot: TIMEOUT_HOURS must be a whole number, got '$TIMEOUT_HOURS'" >&2; exit 1 ;;
esac
if [ "$TIMEOUT_HOURS" -eq 0 ]; then
	echo "auto-reboot: disabled (TIMEOUT_HOURS=0)"
	exit 0
fi

limit=$((TIMEOUT_HOURS * 3600))
[ -n "$TIMEOUT_SECONDS_FOR_TESTING" ] && limit=$TIMEOUT_SECONDS_FOR_TESTING
mkdir -p "$STATE"
rm -f "$STATE/locked-since"
seen_unlocked=
echo "auto-reboot: will reboot after ${limit}s locked, once unlocked since the start"

while :; do
	state=$(session_state)
	[ "$state" = unlocked ] && seen_unlocked=1
	if [ "$state" = locked ] && unlocked_since_start; then
		[ -e "$STATE/locked-since" ] || now > "$STATE/locked-since"
		locked_for=$(($(now) - $(cat "$STATE/locked-since")))
		if [ "$locked_for" -ge "$limit" ]; then
			if call_in_progress && [ "$locked_for" -lt $((limit + CALL_GRACE_SECONDS)) ]; then
				echo "auto-reboot: due, waiting for the call to end (at most ${CALL_GRACE_SECONDS}s past the limit)"
			else
				echo "auto-reboot: locked for ${locked_for}s, rebooting"
				[ -n "$DRY_RUN" ] && { echo "auto-reboot: dry run, not rebooting"; rm -f "$STATE/locked-since"; sleep "$POLL_SECONDS"; continue; }
				systemctl reboot
				exit 0
			fi
		fi
	else
		rm -f "$STATE/locked-since"
	fi
	sleep "$POLL_SECONDS"
done
