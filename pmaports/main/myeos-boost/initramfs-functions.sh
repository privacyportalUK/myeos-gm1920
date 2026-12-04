#!/bin/busybox ash
# shellcheck shell=dash disable=SC1090,SC1091,SC3043
#
# MyeOS: quicker versions of three steps of postmarketOS's initramfs. In the initramfs this file is
# /init_functions_2nd.sh, which init_2nd.sh reads after /init_functions.sh; postmarketOS's own
# /init_functions_2nd.sh is beside it as /init_functions_2nd_pmos.sh and is read first, here. Every other
# step is postmarketOS's, unchanged. The three steps below are copied from postmarketos-initramfs 3.12.7.
#
# Each step falls back to postmarketOS's own version whenever anything is not as expected (no partition
# named "myeos", no root UUID on the kernel command line, a different UUID, the root filesystem not inside a
# MyeOS disk), so this file is never the reason the phone does not start.
#
# Measured on 4 December 2026 in the kernel log, from /init to the switch to systemd: 6.05 s before,
# 2.60 s with this file (the three steps 3.6 s before, 0.25 s now). With the disk's name changed for a test,
# postmarketOS's search found it and the phone started as before. Checked by test-initramfs-functions.sh.
#
# boot_a is not mkinitfs's /boot/boot.img: since 2 December it carries the 5G modem's device tree changes
# (docs/5G.md). After mkinitfs, build boot_a's image from /boot/boot.img with
# tools/5g/pcie1-test-image.py --uc-stream --mhi-region --modem-sid --release, as in docs/MYEOS-ANDROID.md.

MYEOS_INITFS=${MYEOS_INITFS:-} # empty in the initramfs; test-initramfs-functions.sh points it elsewhere

. "$MYEOS_INITFS"/init_functions_2nd_pmos.sh

# Runs postmarketOS's own version of a step that this file replaces. init_functions.sh is made to be read
# a second time (it keeps every value that is already set), so reading it and postmarketOS's stage-2 file
# again brings back their versions; this file is then read again to bring back MyeOS's.
myeos_pmos() {
	local rc
	. "$MYEOS_INITFS"/init_functions.sh
	. "$MYEOS_INITFS"/init_functions_2nd_pmos.sh
	"$@"
	rc=$?
	. "$MYEOS_INITFS"/init_functions_2nd.sh
	return $rc
}

# The volume-key check at the start. postmarketOS starts the check beside the boot and then sleeps a whole
# second before it first looks whether the check has finished, so every start waited 1 s with no key held.
# The check itself (iskey) takes a few milliseconds. Same steps, looking every 50 ms.
check_keys() {
	{
		# If the user is pressing either the left control key or the volume down
		# key then drop to a debug shell.
		if iskey KEY_LEFTCTRL KEY_VOLUMEDOWN; then
			beebzzr -b 2 -d 100 &
			debug_shell
		# If instead they're pressing left shift or volume up, then fail boot
		# and dump logs
		elif iskey KEY_LEFTSHIFT KEY_VOLUMEUP; then
			fail_halt_boot
		fi

		touch /tmp/debug_shell_exited
	} &

	while ! [ -e /tmp/debug_shell_exited ]; do
		sleep 0.05
	done
}

# Finding the MyeOS disk. postmarketOS first asks blkid for the root filesystem's UUID, which reads all of
# the phone's 145 block devices (0.65-0.9 s) and finds nothing, since the root filesystem is inside a disk
# image that is not open yet; then runs fdisk on one partition after another until one holds two
# partitions (about two dozen before the MyeOS disk); then asks blkid again, reading every device again.
# The MyeOS disk is the GPT partition named "myeos", and the kernel gives each partition's name in sysfs,
# so it is found without reading any device; then only the root partition inside it is read, to check its
# UUID.
mount_subpartitions() {
	# skip if ran already (unmerged -extra)
	if [ -n "$PMOS_ROOT" ] && [ -n "$PMOS_BOOT" ]; then
		return
	fi
	myeos_mount_subpartitions && return
	echo "MyeOS disk not found by name: looking for it the postmarketOS way"
	myeos_pmos mount_subpartitions
}

myeos_mount_subpartitions() {
	local uevent part="" loop="" losetup_args="--show -Pf --direct-io=on" _

	[ -n "$root_uuid" ] || return 1
	for uevent in /sys/class/block/*/uevent; do
		if grep -qx "PARTNAME=myeos" "$uevent" 2>/dev/null; then
			part="/dev/${uevent#/sys/class/block/}"
			part="${part%/uevent}"
			break
		fi
	done
	[ -b "$part" ] || return 1

	modprobe loop 2>/dev/null || true
	if [ -n "$deviceinfo_rootfs_image_sector_size" ]; then
		losetup_args="$losetup_args --sector-size $deviceinfo_rootfs_image_sector_size"
	fi
	# shellcheck disable=SC2086
	loop="$(losetup $losetup_args "$part")"
	[ -n "$loop" ] || return 1
	for _ in $(seq 1 20); do
		[ -b "${loop}p2" ] && break
		sleep 0.05
	done
	if [ "$(blkid -p -s UUID -o value "${loop}p2" 2>/dev/null)" != "$root_uuid" ]; then
		losetup -d "$loop"
		return 1
	fi

	echo "Mount subpartitions of $part (the partition named myeos)"
	SUBPARTITION_DEV="$part"
	SUBPARTITION_LOOP="$loop"
	PMOS_ROOT="${loop}p2"
	if [ -n "$boot_uuid" ] && [ "$(blkid -p -s UUID -o value "${loop}p1" 2>/dev/null)" = "$boot_uuid" ]; then
		PMOS_BOOT="${loop}p1"
	fi
}

# Growing the root partition when the MyeOS disk has grown. postmarketOS first asks blkid which device is
# labelled pmOS_install (the on-device installer's partition), which reads every block device again
# (0.65-0.9 s); only the root partition's own label can make a difference, so only it is read. The rest is
# postmarketOS's subpartition case, unchanged.
resize_root_partition() {
	local partition

	find_root_partition partition
	if [ -z "$SUBPARTITION_LOOP" ] || [ "$partition" != "${SUBPARTITION_LOOP}p2" ]; then
		myeos_pmos resize_root_partition
		return
	fi

	# Do not resize the installer partition
	if [ "$(blkid -p -s LABEL -o value "$partition" 2>/dev/null)" = "pmOS_install" ]; then
		echo "Resize root partition: skipped (on-device installer)"
		return
	fi

	if has_unallocated_space "$SUBPARTITION_LOOP"; then
		echo "Resize root partition ($partition)"
		parted -f -s "$SUBPARTITION_LOOP" resizepart 2 100%
		partprobe
	else
		echo "Not resizing root partition ($partition): no free space left"
	fi
}
