#!/bin/sh
# Start a test image from memory and wait until the phone answers. Run on
# the computer the phone is plugged into.
#
#   testboot.sh image.img     restart into the bootloader, start the image
#   testboot.sh leave         from a test boot back to the installed system
#
# Needs fastboot (FASTBOOT=/path/to/fastboot if it is not on the PATH) and an
# ssh host called "myeos" that logs in to the phone with sudo rights. On a
# Mac it uses ../usb-link/usb-replug if that has been built.
#
# A test boot is never left by an ordinary restart: see myeos-hard-restart in
# testboot-guard for why. From a test boot this first goes back to the
# installed system the hard way, then restarts from there into the
# bootloader.
FB=${FASTBOOT:-fastboot}
REPLUG=${USB_REPLUG:-$(cd "$(dirname "$0")" && pwd)/../usb-link/usb-replug}
P="ssh -o ConnectTimeout=4 -o BatchMode=yes myeos"

# On a Mac: is its screen locked? A locked Mac does not set up a network
# interface with an address it has not seen before (docs/5G.md).
mac_locked() {
	[ "$(uname)" = Darwin ] && ioreg -n Root -d1 | grep -q CGSSessionScreenIsLocked
}

# Wait for the phone to answer. If it is on USB without a network link, have
# the Mac attach it afresh (usb-replug, see ../usb-link), which only helps
# while the Mac is unlocked.
wait_ssh() {
	n=0
	told=0
	until $P true 2>/dev/null; do
		n=$((n + 1))
		[ $n -gt 90 ] && { echo "the phone does not answer over ssh"; exit 1; }
		if [ $n -gt 5 ] && [ $((n % 5)) = 0 ]; then
			if mac_locked; then
				[ $told = 0 ] && echo "this Mac is locked and may be ignoring the phone's network link; waiting"
				told=1
			elif [ -x "$REPLUG" ]; then
				"$REPLUG" 1d6b 0104 > /dev/null 2>&1
			fi
		fi
		sleep 2
	done
}

leave() {
	if $P 'grep -q myeos.testboot /proc/cmdline' 2>/dev/null; then
		echo "leaving the test boot"
		$P 'sudo -n systemd-run --quiet --collect /usr/local/sbin/myeos-hard-restart' 2>/dev/null
		sleep 6
		wait_ssh
		$P 'grep -q myeos.testboot /proc/cmdline' && { echo "still on the test boot"; exit 1; }
	fi
}

case "${1:-}" in
leave)
	leave
	$P 'tr -d "\0" < /proc/device-tree/model; echo'
	;;
"")
	echo "usage: $0 image.img | leave"
	exit 2
	;;
*)
	[ -f "$1" ] || { echo "no such image: $1"; exit 1; }
	wait_ssh
	leave
	$P 'sudo -n systemctl reboot --reboot-argument=bootloader' 2>/dev/null
	n=0
	until [ -n "$($FB devices 2>/dev/null)" ]; do
		n=$((n + 1))
		[ $n -gt 60 ] && { echo "the phone did not reach the bootloader within 60 s"; exit 1; }
		sleep 1
	done
	$FB boot "$1" 2>&1 | grep -v "^Finished" | tr "\n" " "; echo
	sleep 5
	wait_ssh
	$P 'tr -d "\0" < /proc/device-tree/model; echo'
	;;
esac
