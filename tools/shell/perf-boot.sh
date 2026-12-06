#!/bin/bash
# perf-boot.sh arm|fetch|status|disarm
#
# Records the phone's next boot with perf, to see what the session shell's main thread does while it
# starts (needs the perf package; debug symbols help: mutter-mobile-dbg, mesa-dbg, cairo-dbg, pango-dbg).
#
#   arm      installs myeos-perf-boot.service (once) and arms it for the next boot only: it records the
#            whole system from early in the boot for 22 s, with frame-pointer call graphs, on-CPU samples
#            (cpu-clock, 1 kHz per CPU), scheduler switches and wake-ups, and CPU frequency changes,
#            timestamped with CLOCK_MONOTONIC so they line up with `journalctl -o short-monotonic`.
#            Restart the phone afterwards.
#   fetch    after that boot: writes the session shell's samples and events, as `perf script` text, to
#            DIR (default ./perf-boot), with the shell's journal markers; perf-shell.py reads them.
#   status   shows whether it is armed and what the last recording holds.
#   disarm   takes the arming away (the unit stays, and does nothing unless armed).
#
# Frame pointers: GLib, GIO, mutter, St and Mesa keep them on the phone, as does SpiderMonkey's JIT code,
# so stacks walk through those; SpiderMonkey's own C++ (libmozjs) does not, and has no debug package, so
# a sample inside it ends there. DWARF unwinding (--call-graph dwarf) stops at the first JIT frame, which
# is where most of the shell's JavaScript runs while it starts, so it is not used.
set -e
PHONE=${PHONE:-myeos}
DIR=/var/lib/myeos-perf
UNIT=/etc/systemd/system/myeos-perf-boot.service

case "${1:-}" in
arm)
	ssh "$PHONE" "set -e; command -v perf >/dev/null || { echo 'perf is not installed' >&2; exit 1; }
		sudo -n install -d -m700 $DIR
		sudo -n tee $UNIT >/dev/null <<'EOF'
# MyeOS: records one boot with perf when armed (tools/shell/perf-boot.sh in the myeos-gm1920 repository).
[Unit]
Description=MyeOS: record this boot with perf
DefaultDependencies=no
After=local-fs.target
ConditionPathExists=$DIR/armed

[Service]
Type=simple
ExecStartPre=/bin/rm -f $DIR/armed $DIR/boot.data
ExecStart=/usr/bin/perf record -q -a -k mono -m 16M -o $DIR/boot.data \
	-e cpu-clock/freq=1000,call-graph=fp/ \
	-e sched:sched_switch/call-graph=fp/ \
	-e sched:sched_wakeup/call-graph=no/ \
	-e power:cpu_frequency/call-graph=no/ \
	-- sleep 22

[Install]
WantedBy=sysinit.target
EOF
		sudo -n systemctl daemon-reload
		sudo -n systemctl enable myeos-perf-boot.service 2>/dev/null
		sudo -n touch $DIR/armed
		echo 'armed: the next boot is recorded (restart the phone)'"
	;;
fetch)
	OUT=${2:-./perf-boot}
	mkdir -p "$OUT"
	# all of the session shell's threads, with call graphs; then every task's switches and wake-ups without them
	# (to see what ran instead of the shell), CPU frequencies, and the journal's start markers.
	ssh "$PHONE" "set -e; pid=\$(journalctl -b --no-pager | grep -m1 -a 'Running GNOME Shell' | sed -E 's/.*gnome-shell\[([0-9]+)\].*/\1/')
		[ -n \"\$pid\" ] || { echo 'no GNOME Shell start in this boot' >&2; exit 1; }
		sudo -n perf script -i $DIR/boot.data --ns --pid \$pid -F comm,pid,tid,cpu,time,event,ip,sym,dso,period,trace 2>/dev/null | gzip -1" > "$OUT/shell.txt.gz"
	ssh "$PHONE" "sudo -n perf script -i $DIR/boot.data --ns -G -F comm,pid,tid,cpu,time,event,period,trace 2>/dev/null | grep -av cpu_frequency | gzip -1" > "$OUT/all.txt.gz"
	ssh "$PHONE" "sudo -n perf script -i $DIR/boot.data --ns -G -F cpu,time,event,trace 2>/dev/null | grep -a cpu_frequency | gzip -1" > "$OUT/freq.txt.gz"
	ssh "$PHONE" "journalctl -b -o short-monotonic --no-pager | grep -aE 'Starting GNOME Shell|Running GNOME Shell|autolock@myeos: locked|myeos-t|Started .*Shell'" > "$OUT/journal.txt" || true
	ls -l "$OUT"
	;;
status)
	ssh "$PHONE" "sudo -n ls -l $DIR 2>/dev/null; systemctl is-enabled myeos-perf-boot.service 2>/dev/null; systemctl status --no-pager -n0 myeos-perf-boot.service 2>/dev/null | sed -n 3p"
	;;
disarm)
	ssh "$PHONE" "sudo -n rm -f $DIR/armed; echo disarmed"
	;;
*)
	echo "usage: $0 arm|fetch [DIR]|status|disarm" >&2
	exit 2
	;;
esac
