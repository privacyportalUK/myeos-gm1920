#!/bin/busybox ash
# shellcheck shell=dash disable=SC1090,SC1091,SC3043
#
# MyeOS: its own versions of seven steps of postmarketOS's initramfs, for a quicker start, and the way
# into the rescue shell (check_keys). In the initramfs
# this file is /init_functions_2nd.sh, which init_2nd.sh reads after /init_functions.sh; postmarketOS's own
# /init_functions_2nd.sh is beside it as /init_functions_2nd_pmos.sh and is read first, here. Every other
# step is postmarketOS's, unchanged. The steps below are copied from postmarketos-initramfs 3.12.7.
#
# Each step falls back to postmarketOS's own version whenever anything is not as expected (no partition
# named "myeos", no root UUID on the kernel command line, a different UUID, the root filesystem not inside a
# MyeOS disk), so this file is never the reason the phone does not start.
#
# Measured on 4 December 2026 in the kernel log, from /init to the switch to systemd: 6.05 s before,
# 2.60 s with this file (the three steps 3.6 s before, 0.25 s now). With the disk's name changed for a test,
# postmarketOS's search found it and the phone started as before. Checked by test-initramfs-functions.sh.
# Since 6 December 2026 udev's replay of the devices runs beside the other steps instead of before them,
# and the splash screen's message is not waited for (setup_udev and splash_set_message below).
#
# boot_a is not mkinitfs's /boot/boot.img: it carries the 5G modem's device tree changes (docs/5G.md) and a
# kernel without its PCIe link wait. After mkinitfs, build boot_a's image from /boot/boot.img with
# tools/5g/boot-a-image.sh, as in docs/MYEOS-ANDROID.md, "How long a switch takes".

MYEOS_INITFS=${MYEOS_INITFS:-} # empty in the initramfs; test-initramfs-functions.sh points it elsewhere
MYEOS_UDC_DIR=${MYEOS_UDC_DIR:-/sys/class/udc} # the USB controllers the kernel has registered; as above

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

# The rescue shell, and the way into it. postmarketOS looks at the volume keys once, at this point (and
# first slept a whole second beside the check, which MyeOS took out on 4 December 2026). Since the
# initramfs stopped waiting for udev (6 December) this point comes about 1.3 s after the kernel's start
# instead of 3 s, too soon to hit by hand. So:
#
# - A start in the bootloader's recovery mode is a request for the rescue shell. The bootloader then puts
#   androidboot.mode=recovery on the kernel's command line (and leaves skip_initramfs out); it starts this
#   same boot image. Reached with `myeos-rescue` on the phone (systemctl reboot
#   --reboot-argument=recovery), `fastboot reboot recovery`, or "Recovery mode" in the bootloader's own
#   menu: no key to time.
# - The volume keys are watched from the moment their event nodes are there (setup_udev below) until this
#   point, so a key that is down at any time in between counts, not only at this instant.
# - From the shell, `linux` goes on with the start, after either key as well: postmarketOS stops for good
#   after Volume Up. It is postmarketOS's pmos_continue_boot with two things before it (see the script
#   below): whatever has the shell's USB serial port open is stopped first, since postmarketOS then takes
#   the port out and the kernel waits until nothing has it open, while postmarketOS's login prompt on it
#   is started again the moment it ends (on 7 December 2026 the start waited there for ever, off USB,
#   with the shell on the screen); and should the start still be in the shell's clean-up 30 s later,
#   the phone restarts as usual, which also ends in MyeOS.
#
# The shell is postmarketOS's debug shell: telnet on 172.16.42.1 over USB, and a console with an
# on-screen keyboard on the phone. It comes before the MyeOS disk is opened, so nothing is mounted.
myeos_recovery_mode() {
	# MYEOS_CMDLINE: test-initramfs-functions.sh points it at a file of its own
	grep -qw 'androidboot.mode=recovery' "${MYEOS_CMDLINE:-/proc/cmdline}" 2> /dev/null
}

# myeos_rescue_shell BUZZES
myeos_rescue_shell() {
	local i
	beebzzr -b "$1" -d 250 &
	echo "myeos: rescue shell" > /dev/kmsg
	# The shell is reached over the USB network; its set-up may still be waiting for the USB controller
	# (setup_usb_network below).
	i=0
	while [ -e /tmp/myeos-usb-waiting ] && [ $i -lt 100 ]; do
		sleep 0.05
		i=$((i + 1))
	done
	# read by the shells at login, after postmarketOS's /etc/profile
	cat > "$MYEOS_INITFS"/.profile <<-EOF
	echo
	echo "MyeOS rescue shell: nothing is mounted. 'linux' starts MyeOS from here, 'reboot -f' restarts."
	EOF
	# Tabs are taken out by <<-, and nothing in it is expanded now: it is run as written.
	cat > "$MYEOS_INITFS"/sbin/linux <<-'EOF'
	#!/bin/sh
	# linux: leaves MyeOS's rescue shell; the start goes on into MyeOS. Written by myeos_rescue_shell
	# (initramfs-functions.sh in myeos-boost), which says why it is more than pmos_continue_boot.
	port=${MYEOS_RESCUE_PORT:-/dev/ttyGS0}

	# the processes that have the port open (one listing of every process's open files)
	holders() {
		ls -l /proc/[0-9]*/fd 2> /dev/null | awk -v port="$port" '
			/^\/proc\/[0-9]+\/fd:$/ { split($0, a, "/"); pid = a[3]; next }
			$NF == port && $(NF - 1) == "->" { print pid }' | sort -u
	}

	# stop them, until the port has stayed free for half a second (longer than postmarketOS's pause
	# before it starts its login prompt again); at most ten seconds
	release() {
		stopped=0
		free=0
		n=0
		while [ $free -lt 5 ] && [ $n -lt 100 ]; do
			h=$(holders)
			if [ -n "$h" ]; then
				# shellcheck disable=SC2086
				kill -9 $h 2> /dev/null
				stopped=$((stopped + $(echo "$h" | wc -l)))
				free=0
			else
				free=$((free + 1))
			fi
			sleep 0.1
			n=$((n + 1))
		done
	}

	case "${1:-}" in
	--release)
		# for test-initramfs-functions.sh
		release
		echo "$stopped"
		;;
	--go)
		release
		echo "myeos: leaving the rescue shell; stopped $stopped processes that had the USB serial port open" > /dev/kmsg
		/sbin/pmos_continue_boot > /dev/null 2>&1 &
		# myeos_rescue_shell marks the moment the shell's clean-up is done
		i=0
		while [ ! -e /tmp/myeos-rescue-left ] && [ $i -lt 300 ]; do
			sleep 0.1
			i=$((i + 1))
		done
		if [ ! -e /tmp/myeos-rescue-left ]; then
			echo "myeos: the start did not get out of the rescue shell's clean-up in 30 s; restarting" > /dev/kmsg
			sync
			reboot -f
			sleep 5
			echo b > /proc/sysrq-trigger
		fi
		;;
	*)
		echo "Starting MyeOS..."
		# apart from this shell, which may be one of the processes it stops
		setsid "$0" --go < /dev/null > /dev/null 2>&1 &
		;;
	esac
	EOF
	chmod +x "$MYEOS_INITFS"/sbin/linux
	debug_shell
	: > /tmp/myeos-rescue-left
	echo "myeos: leaving the rescue shell, starting MyeOS" > /dev/kmsg
}

check_keys() {
	local i
	# The keys are read from their event nodes. setup_udev below no longer waits for udev to finish, so
	# make sure the volume keys' node is there (it is, unless the kernel registered the keys very late).
	i=0
	while ! ls /sys/devices/platform/gpio-keys/input/input*/event* > /dev/null 2>&1 && [ $i -lt 20 ]; do
		sleep 0.05
		i=$((i + 1))
	done
	{
		if myeos_recovery_mode; then
			myeos_rescue_shell 3
		# Volume up (or left shift): three buzzes
		elif [ -e /tmp/myeos-key-up ] || iskey KEY_LEFTSHIFT KEY_VOLUMEUP; then
			myeos_rescue_shell 3
		# Volume down (or left control): two buzzes
		elif [ -e /tmp/myeos-key-down ] || iskey KEY_LEFTCTRL KEY_VOLUMEDOWN; then
			myeos_rescue_shell 2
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

# udev in the initramfs. postmarketOS starts udevd, replays every device (1,357 of them) and waits until
# udev has handled the last one before it does anything else: 1.28 s (6 December 2026), of which
# `udevadm trigger` spends 0.65 s listing the devices before it sends the first event. The steps that
# follow need little of that: the keys' event nodes (the evdev module, loaded for the input devices) for
# the key check, and the screen's device for the splash. Those are replayed first and waited for. The
# rest is left to udev beside the boot: the block devices, whose links and properties the root filesystem
# relies on (it does not replay the partitions MyeOS does not use), and the buses whose devices load the
# initramfs's other modules (the touchscreen's and the PMIC clock's). The hook
# hooks-cleanup/90-myeos-udev-settle.sh waits for udev to finish, just before udevd is stopped for the
# switch to the root filesystem. Devices that appear meanwhile reach udev from the kernel as before.
setup_udev() {
	local i
	if ! command -v udevd > /dev/null || ! command -v udevadm > /dev/null; then
		myeos_pmos setup_udev
		return
	fi
	touch /tmp/myeos-udev-started
	udevd -d --resolve-names=never
	udevadm trigger --type=devices --action=add \
		--subsystem-match=input --subsystem-match=drm --subsystem-match=graphics
	i=0
	while [ ! -e /dev/input/event0 ] && [ $i -lt 100 ]; do
		sleep 0.01
		i=$((i + 1))
	done
	# The volume keys, watched from now until check_keys has looked: see there.
	{
		while [ ! -e /tmp/debug_shell_exited ] && [ ! -e /tmp/myeos-key-up ] && [ ! -e /tmp/myeos-key-down ]; do
			if iskey KEY_VOLUMEUP; then
				: > /tmp/myeos-key-up
			elif iskey KEY_VOLUMEDOWN; then
				: > /tmp/myeos-key-down
			fi
			sleep 0.05
		done
	} > /dev/null 2>&1 &
	{
		udevadm trigger --type=devices --action=add --subsystem-match=block
		udevadm trigger --type=devices --action=add \
			--subsystem-match=platform --subsystem-match=i2c --subsystem-match=spmi
		touch /tmp/myeos-udev-triggered
	} > /dev/null 2>&1 &
}

# The USB network: the gadget "g1", through which the rescue shell is reached and which the root
# filesystem takes over (tools/usb-link gives it its fixed address there, before usb-signaller starts).
# postmarketOS sets it up at this point, straight after setup_udev, and leaves it out for the whole start
# when the kernel has not registered the USB controller yet. The kernel registers it on its own, usually
# before /init runs, and while setup_udev waited a second for udev (until 6 December 2026) it was always
# there by now. Without that wait it came after this point in one start in about fifty (7 December: the
# USB PHY's deferred probe at 0.79 s, /init at 0.73 s): no gadget was made, the root filesystem's
# usb-signaller made its own under a new random address, and a Mac with a locked screen does not connect
# a network device it has not seen before. So when the controller is not there yet, the set-up waits for
# it beside the boot (and says so in the kernel log); myeos_rescue_shell waits for that.
myeos_usb_network_now() {
	myeos_pmos setup_usb_network
	# postmarketOS starts its DHCP server right after its own call, which found no gadget
	[ -n "${1:-}" ] && start_unudhcpd
}

myeos_udc_there() {
	[ ! -d "$MYEOS_UDC_DIR" ] || [ -n "$(ls "$MYEOS_UDC_DIR" 2> /dev/null)" ]
}

setup_usb_network() {
	local i
	if myeos_udc_there; then
		myeos_usb_network_now
		return
	fi
	: > /tmp/myeos-usb-waiting
	{
		i=0
		while ! myeos_udc_there && [ $i -lt 500 ]; do
			sleep 0.02
			i=$((i + 1))
		done
		echo "myeos: the USB controller came $((i * 20)) ms after the USB network's step; set up now" > /dev/kmsg
		myeos_usb_network_now late
		rm -f /tmp/myeos-usb-waiting
	} > /dev/null 2>&1 &
}

# The screen. The kernel shows the bootloader's picture through a simple framebuffer until the display
# driver proper takes the screen over, about 0.9 to 1.0 s after the kernel's start; fb0 is the one, then
# the other. postmarketOS's step, which sets fb0's mode before plymouthd is started, used to come long
# after that. With udev no longer waited for it comes at about that very moment, and when it came first
# (one start in four), about a second was lost while the driver took over. So wait until fb0 is no longer
# the simple framebuffer, for 2 s at most; the rest is postmarketOS's step, unchanged.
setup_framebuffer() {
	local i
	if [ "$nosplash" = "y" ]; then
		return
	fi

	i=0
	while [ "$(cat /sys/class/graphics/fb0/name 2> /dev/null)" = simpledrmdrmfb ] && [ $i -lt 100 ]; do
		sleep 0.02
		i=$((i + 1))
	done
	[ $i -gt 0 ] && echo "myeos: waited $((i * 20)) ms for the display driver" > /dev/kmsg

	for _ in $(seq 1 100); do
		[ -e "/dev/fb0" ] && break
		sleep 0.1
	done
	if ! [ -e "/dev/fb0" ]; then
		echo "ERROR: /dev/fb0 did not appear after waiting 10 seconds!"
		echo "If your device does not have a framebuffer, disable this with:"
		echo "no_framebuffer=true in <https://postmarketos.org/deviceinfo>"
		return
	fi

	set_framebuffer_mode
}

# The message on the splash screen. postmarketOS waits here until plymouthd, started a moment before,
# answers: 0.55 s at the first message, with nothing else running. The same calls, beside the boot; the
# message shows as soon as plymouthd is ready. While a message is on its way there is a file
# /tmp/myeos-splash-pending.N, which the charge hold's hook (myeos-power) waits for before it shows a
# message of its own, so that this one cannot come after it and replace it.
splash_set_message() {
	local pending
	info "SPLASH: $1"
	MYEOS_SPLASH_N=$((${MYEOS_SPLASH_N:-0} + 1))
	pending=/tmp/myeos-splash-pending.$MYEOS_SPLASH_N
	: > "$pending"
	{
		splash_show
		if plymouth --ping 2> /dev/null; then
			plymouth display-message --text "$(printf '%b' "$1")"
		fi
		rm -f "$pending"
	} > /dev/null 2>&1 &
}
