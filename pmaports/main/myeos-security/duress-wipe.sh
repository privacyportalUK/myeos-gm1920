#!/bin/sh
# Irreversibly destroy access to the encrypted storage, then cut the power.
# No confirmation and no way to interrupt it: that is the point.
. /usr/libexec/myeos/duress-lib

trap '' HUP INT TERM QUIT

if [ -e "$DURESS_DRY_RUN" ]; then
	echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) duress credential entered; dry run, nothing wiped" >> "$DURESS_LOG"
	exit 1
fi

for dev in $(luks_devices); do
	wipe_luks_device "$dev"
done

# Power off at once: the keys stay in memory until the power goes.
echo 1 > /proc/sys/kernel/sysrq 2>/dev/null
echo o > /proc/sysrq-trigger 2>/dev/null
systemctl poweroff -ff 2>/dev/null
sleep 30
exit 1
