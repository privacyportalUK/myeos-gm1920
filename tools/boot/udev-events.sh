#!/bin/bash
# udev-events.sh arm|fetch|disarm
#
# Records every device event of the phone's next boot: each uevent as the kernel sends it and again when
# udev has finished its rules for it, with times (CLOCK_MONOTONIC, as in `journalctl -o short-monotonic`).
# udev-events.py reads the result: events per subsystem and action, how long udev took for each, and the
# devices with the most events.
#
#   arm      installs myeos-udev-events.service (once) and arms it for the next boot only: `udevadm monitor`
#            from just before systemd replays the devices (systemd-udev-trigger.service), for 60 s, into
#            /run. Restart the phone afterwards.
#   fetch    after that boot: writes the events to FILE (default ./udev-events.txt.gz).
#   disarm   takes the arming away (the unit stays, and does nothing unless armed).
set -e
PHONE=${PHONE:-myeos}
DIR=/var/lib/myeos-perf
UNIT=/etc/systemd/system/myeos-udev-events.service

case "${1:-}" in
arm)
	ssh "$PHONE" "set -e
		sudo -n install -d -m700 $DIR
		sudo -n tee $UNIT >/dev/null <<'EOF2'
# MyeOS: records one boot's device events when armed (tools/boot/udev-events.sh in the myeos-gm1920 repository).
[Unit]
Description=MyeOS: record this boot's device events
DefaultDependencies=no
After=systemd-udevd-kernel.socket
Before=systemd-udev-trigger.service
ConditionPathExists=$DIR/udev-events-armed

[Service]
Type=exec
ExecStartPre=/bin/rm -f $DIR/udev-events-armed
ExecStart=/bin/sh -c 'exec timeout 60 udevadm monitor --kernel --udev > /run/myeos-udev-events.txt'
SuccessExitStatus=124 143
# the replay waits until the monitor is listening (it prints its header then)
ExecStartPost=/bin/sh -c 'for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do grep -q KERNEL /run/myeos-udev-events.txt 2>/dev/null && exit 0; sleep 0.01; done; exit 0'

[Install]
WantedBy=sysinit.target
EOF2
		sudo -n systemctl daemon-reload
		sudo -n systemctl enable myeos-udev-events.service 2>/dev/null
		sudo -n touch $DIR/udev-events-armed
		echo 'armed: the next boot'\\''s device events are recorded (restart the phone)'"
	;;
fetch)
	OUT=${2:-./udev-events.txt.gz}
	ssh "$PHONE" "sudo -n gzip -1 < /run/myeos-udev-events.txt" > "$OUT"
	echo "$(gzip -dc "$OUT" | grep -c '^KERNEL') kernel events, $(gzip -dc "$OUT" | grep -c '^UDEV') udev events in $OUT"
	;;
disarm)
	ssh "$PHONE" "sudo -n rm -f $DIR/udev-events-armed; echo disarmed"
	;;
*)
	echo "usage: $0 arm|fetch [FILE]|disarm" >&2
	exit 2
	;;
esac
