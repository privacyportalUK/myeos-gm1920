#!/bin/sh
# MyeOS (myeos-boost), an initramfs hook run just before udevd is stopped for the switch to the root
# filesystem: waits until udev has finished the devices that setup_udev (init_functions_2nd.sh) left it
# working on beside the boot. The root filesystem's udev does not replay the partitions MyeOS does not
# use, so their links and properties are the ones made here. If setup_udev never got to replay them, the
# devices are replayed now, as postmarketOS does.
[ -e /tmp/myeos-udev-started ] || exit 0
t0=$(cut -d' ' -f1 /proc/uptime)
i=0
while [ ! -e /tmp/myeos-udev-triggered ] && [ $i -lt 100 ]; do
	sleep 0.05
	i=$((i + 1))
done
if [ ! -e /tmp/myeos-udev-triggered ]; then
	echo "myeos: udev's replay beside the boot did not finish; replaying the devices now" > /dev/kmsg
	udevadm trigger --type=devices --action=add
fi
udevadm settle --timeout=30
echo "myeos: udev done in the initramfs, waited $(awk -v a="$t0" -v b="$(cut -d' ' -f1 /proc/uptime)" 'BEGIN { printf "%.2f", b - a }') s for it" > /dev/kmsg
exit 0
