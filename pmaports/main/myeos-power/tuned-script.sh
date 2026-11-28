#!/bin/sh
# Called by tuned with "start" when Low Power Mode is entered and "stop" when
# it is left.
#
# The device package gives every process of a user session a 30 % CPU
# utilisation floor (uclamp.min 307 of 1024) so that short bursts start at a
# useful frequency. That trades power for snappiness, which is the wrong way
# round here, so the floor is taken away for the duration. New sessions that
# start meanwhile are handled by the user@.service drop-in, which looks for
# the flag file.

FLAG=/run/myeos/low-power
FLOOR=307

# set_floor <value> <cgroup directory>...
set_floor() {
	value=$1
	shift
	command -v uclampset >/dev/null 2>&1 || return 0
	find "$@" -name cgroup.procs 2>/dev/null |
		while read -r f; do cat "$f" 2>/dev/null; done |
		while read -r pid; do
			uclampset -m "$value" -a -p "$pid" >/dev/null 2>&1
		done
	return 0
}

case "$1" in
start)
	mkdir -p "$(dirname "$FLAG")"
	: > "$FLAG"
	# Everything a user runs, whichever way it was started
	set_floor 0 /sys/fs/cgroup/user.slice
	;;
stop)
	rm -f "$FLAG"
	# Only what had the floor before: the processes of each user manager.
	# Login and ssh sessions never had it.
	set_floor "$FLOOR" /sys/fs/cgroup/user.slice/user-*.slice/user@*.service
	;;
esac
exit 0
