#!/bin/bash
# trace-boot.sh arm [perf]|fetch|status|disarm
#
# Traces the phone's next boot from the switch to the root filesystem, with the kernel's own tracing
# (tracefs): every scheduler switch and wake-up, process start and exit, disk request, CPU clock change,
# and the kernel stack of every wait for the disk (D state). Unlike perf-boot.sh, which starts once the
# local filesystems are up and costs about a second to start, this starts before systemd does and costs
# a few milliseconds, so it shows systemd's own start and the unit start-up after it.
#
#   arm      replaces /sbin/init, for one boot, with a short shell script (below) that puts the real
#            /sbin/init back first, turns tracing on, then runs systemd. Restart the phone afterwards.
#            The trace keeps the first events and drops the rest once a CPU's buffer (10 MB) is full;
#            that covers the boot to well past the session shell's start.
#            With "perf", the script also starts perf for 12 s (all CPUs, 2 kHz, frame-pointer call stacks,
#            CLOCK_MONOTONIC), to see where the CPU time goes, and holds systemd back until perf records.
#   fetch    after that boot: stops tracing, writes the trace and this boot's journal to DIR
#            (default ./trace-boot), and turns tracing back off. boot-trace.py reads DIR. With perf, also
#            perf.txt.gz (`perf script` with stacks; boot-perf.py reads it) and removes the recording.
#   status   shows whether the next boot is armed and whether a trace is running.
#   disarm   puts the real /sbin/init back if the armed boot has not happened yet.
#
# /sbin/init is /usr/bin/init here (merged /usr), a link to ../lib/systemd/systemd. The script puts the
# link back as its first step, so a failure further on cannot stop the boot after this one.
set -e
PHONE=${PHONE:-myeos}
INIT=/usr/bin/init
PERFDATA=/var/lib/myeos-perf/early.data

case "${1:-}" in
arm)
	PERFLINE=
	WITHPERF=
	[ "${2:-}" = perf ] && WITHPERF=y
	# perf takes over a second to start this early (its own files are not in memory yet), so systemd is
	# held back until perf has written its file's header and a moment more: that boot is slower, but
	# systemd's own start is all in the recording.
	[ "${2:-}" = perf ] && PERFLINE="if [ -x /usr/bin/perf ]; then /usr/bin/perf record -q -a -k mono -F 1999 -g -m 4M -o $PERFDATA -- sleep 12 </dev/null >/dev/null 2>&1 & i=0; while [ ! -s $PERFDATA ] && [ \$i -lt 80 ]; do sleep 0.05; i=\$((i + 1)); done; sleep 0.8; echo \"myeos-trace: perf waited for, \$i polls\" > /dev/kmsg; fi"
	ssh "$PHONE" "set -e
		[ \"\$(readlink $INIT)\" = ../lib/systemd/systemd ] || { echo '$INIT is not the usual link to systemd; not touching it' >&2; exit 1; }
		cat > /tmp/myeos-trace-init <<'EOF'
#!/bin/sh
# MyeOS: traces this boot from here (tools/boot/trace-boot.sh in the myeos-gm1920 repository).
# The real /sbin/init first, so the boot after this one is normal whatever happens below.
ln -sf ../lib/systemd/systemd /usr/bin/.init-myeos && mv -f /usr/bin/.init-myeos /usr/bin/init
T=/sys/kernel/tracing
{
	[ -d /sys/kernel ] || mount -t sysfs sysfs /sys
	[ -e \$T/trace ] || mount -t tracefs nodev \$T
	echo 0 > \$T/tracing_on
	echo mono > \$T/trace_clock
	echo 10240 > \$T/buffer_size_kb
	echo 0 > \$T/options/overwrite
	echo > \$T/trace
	for e in sched/sched_switch sched/sched_wakeup sched/sched_wakeup_new sched/sched_process_fork \\
		sched/sched_process_exec sched/sched_process_exit block/block_rq_issue block/block_rq_complete \\
		power/cpu_frequency; do
		echo 1 > \$T/events/\$e/enable
	done
	echo 'stacktrace if prev_state == 2' > \$T/events/sched/sched_switch/trigger
	echo 1 > \$T/tracing_on
	echo \"myeos-trace: tracing_on \$(cat \$T/tracing_on), \$(cat \$T/set_event | wc -l) events\" > /dev/kmsg
} 2>/dev/kmsg
$PERFLINE
exec /usr/lib/systemd/systemd \"\$@\"
EOF
		sh -n /tmp/myeos-trace-init
		[ -z \"$WITHPERF\" ] || { command -v perf >/dev/null && sudo -n install -d -m700 /var/lib/myeos-perf && sudo -n rm -f $PERFDATA; }
		sudo -n install -m755 /tmp/myeos-trace-init /usr/bin/.init-trace
		sudo -n mv -f /usr/bin/.init-trace $INIT
		rm -f /tmp/myeos-trace-init
		head -2 $INIT | tail -1
		echo 'armed: the next boot is traced (restart the phone)'"
	;;
fetch)
	OUT=${2:-./trace-boot}
	mkdir -p "$OUT"
	ssh "$PHONE" "sudo -n sh -c 'T=/sys/kernel/tracing; echo 0 > \$T/tracing_on; for c in \$T/per_cpu/cpu*; do echo \"\$c: \$(grep -E \"^(entries|overrun|dropped events|oldest event ts)\" \$c/stats | tr \"\n\" \" \")\"; done'" > "$OUT/stats.txt"
	ssh "$PHONE" "sudo -n sh -c 'gzip -1 < /sys/kernel/tracing/trace'" > "$OUT/trace.txt.gz"
	ssh "$PHONE" "journalctl -b -o short-monotonic --no-pager | gzip -1" > "$OUT/journal.txt.gz"
	if ssh "$PHONE" "sudo -n test -s $PERFDATA"; then
		ssh "$PHONE" "sudo -n perf script -i $PERFDATA --ns -F comm,pid,tid,cpu,time,event,ip,sym,dso 2>/dev/null | gzip -1" > "$OUT/perf.txt.gz"
		ssh "$PHONE" "sudo -n rm -f $PERFDATA"
	fi
	ssh "$PHONE" "systemctl list-units --all --no-legend --plain | awk '{print \$1}' | grep -v '^-' | while read u; do systemctl show -p Id -p InactiveExitTimestampMonotonic -p ActiveEnterTimestampMonotonic -p ExecMainStartTimestampMonotonic --value -- \"\$u\" | tr '\n' ' '; echo; done" > "$OUT/units.txt"
	# tracing off again: events, trigger, buffer
	ssh "$PHONE" "sudo -n sh -c 'T=/sys/kernel/tracing; echo \"!stacktrace if prev_state == 2\" > \$T/events/sched/sched_switch/trigger; echo 0 > \$T/events/enable; echo 1 > \$T/options/overwrite; echo local > \$T/trace_clock; echo > \$T/trace; echo 1408 > \$T/buffer_size_kb; echo 1 > \$T/tracing_on'" || true
	cat "$OUT/stats.txt"
	ls -l "$OUT"
	;;
status)
	ssh "$PHONE" "if [ \"\$(readlink $INIT)\" = ../lib/systemd/systemd ]; then echo 'not armed'; else echo 'armed:'; sed -n 2p $INIT; fi
		sudo -n sh -c 'T=/sys/kernel/tracing; echo \"tracing_on \$(cat \$T/tracing_on), clock \$(cat \$T/trace_clock), events: \$(cat \$T/set_event | tr \"\n\" \" \")\"'"
	;;
disarm)
	ssh "$PHONE" "if [ \"\$(readlink $INIT)\" = ../lib/systemd/systemd ]; then echo 'not armed'; else
		sudo -n ln -sf ../lib/systemd/systemd /usr/bin/.init-myeos && sudo -n mv -f /usr/bin/.init-myeos $INIT && echo disarmed; fi; ls -l $INIT"
	;;
*)
	echo "usage: $0 arm|fetch [DIR]|status|disarm" >&2
	exit 2
	;;
esac
