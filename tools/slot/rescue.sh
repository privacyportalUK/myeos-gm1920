#!/bin/bash
# rescue.sh enter [BOOT_A.IMG]|run 'COMMAND'|linux|status
#
# MyeOS's rescue shell from the computer: the initramfs's shell, open before anything is mounted (telnet
# 172.16.42.1 over USB; see check_keys in pmaports/main/myeos-boost/initramfs-functions.sh).
#
#   enter    restarts the phone into the rescue shell and waits for it, with no key to hold. From the
#            running MyeOS: a restart in the bootloader's recovery mode (what `myeos-rescue` does), over
#            SSH. From the bootloader (fastboot), for when MyeOS does not start: give a copy of the
#            boot_a image; it is started from memory with the request on its command line
#            (rescue-image.py), and nothing on the phone is written. This bootloader does not take
#            `fastboot reboot recovery`; by hand, "Recovery mode" in its menu does the same.
#   run      runs one command there and prints its output (rescue-run.py); exits with its exit code.
#   linux    leaves the shell: the start goes on into MyeOS; waits until SSH answers.
#   status   says where the phone is: MyeOS, the rescue shell, the bootloader, or not reachable.
#
# The shell is reached over its telnet server on the USB network, or, when that network does not come up
# on the computer, over the serial port the shell shows beside it (rescue-serial.py). On a Mac the network
# does not come up for a phone that entered the shell while the Mac's screen was locked, not even after it
# is unlocked (the shell's USB device is not the one MyeOS shows): the serial port still works.
set -e
PHONE=${PHONE:-myeos}
HOST=172.16.42.1
HERE=$(cd "$(dirname "$0")" && pwd)
FB=${FASTBOOT:-$HOME/.local/android-platform-tools/platform-tools/fastboot}
command -v "$FB" > /dev/null 2>&1 || FB=fastboot

in_shell_net() { nc -z -G 2 $HOST 23 > /dev/null 2>&1 && ! nc -z -G 2 $HOST 22 > /dev/null 2>&1; }
in_shell_serial() { ls /dev/cu.usbmodempostmarketOS* > /dev/null 2>&1; }
in_shell() { in_shell_net || in_shell_serial; }
mac_locked() { ioreg -n Root -d1 2> /dev/null | grep -q '"CGSSessionScreenIsLocked"=Yes'; }
in_myeos() { ssh -o ConnectTimeout=3 -o BatchMode=yes "$PHONE" true > /dev/null 2>&1; }
in_fastboot() { [ "$("$FB" devices 2> /dev/null | grep -c fastboot)" -ge 1 ]; }

case "${1:-}" in
enter)
	if in_shell; then
		echo "already in the rescue shell"
		exit 0
	fi
	if mac_locked; then
		echo "this Mac's screen is locked: the shell's network will not come up here; its serial port may" >&2
	fi
	if in_myeos; then
		ssh "$PHONE" 'sync; sudo -n systemctl reboot --reboot-argument=recovery' > /dev/null 2>&1 || true
	elif in_fastboot; then
		if [ -z "${2:-}" ] || [ ! -r "$2" ]; then
			echo "the phone is in the bootloader: give a boot_a image ($0 enter BOOT_A.IMG)," >&2
			echo "or choose \"Recovery mode\" in the bootloader's menu on the phone" >&2
			exit 1
		fi
		tmp=$(mktemp -t myeos-rescue)
		python3 "$HERE"/rescue-image.py "$2" "$tmp"
		"$FB" boot "$tmp" > /dev/null 2>&1 || { rm -f "$tmp"; echo "fastboot boot failed" >&2; exit 1; }
		rm -f "$tmp"
	else
		echo "the phone answers neither over SSH nor in fastboot" >&2
		exit 1
	fi
	for _ in $(seq 1 60); do
		sleep 2
		if in_shell_net; then
			echo "in the rescue shell: $0 run 'COMMAND', $0 linux, or telnet $HOST"
			exit 0
		fi
	done
	if in_shell_serial; then
		echo "in the rescue shell, over its serial port only: $0 run 'COMMAND', $0 linux"
		exit 0
	fi
	echo "no rescue shell after two minutes" >&2
	exit 1
	;;
run)
	[ $# -eq 2 ] || { echo "usage: $0 run 'COMMAND'" >&2; exit 2; }
	if [ -z "${RESCUE_SERIAL:-}" ] && in_shell_net; then
		exec python3 "$HERE"/rescue-run.py "$2"
	fi
	exec python3 "$HERE"/rescue-serial.py "$2"
	;;
linux)
	in_shell || { echo "the phone is not in the rescue shell" >&2; exit 1; }
	# the shell's own command; it ends the telnet server, so start it apart from this connection
	if [ -z "${RESCUE_SERIAL:-}" ] && in_shell_net; then
		python3 "$HERE"/rescue-run.py --timeout 5 'setsid /sbin/linux > /dev/null 2>&1 &' > /dev/null 2>&1 || true
	else
		python3 "$HERE"/rescue-serial.py --timeout 5 '(setsid /sbin/linux > /dev/null 2>&1 &)' > /dev/null 2>&1 || true
	fi
	for _ in $(seq 1 60); do
		sleep 2
		if in_myeos; then
			echo "MyeOS is up"
			exit 0
		fi
	done
	echo "MyeOS did not answer over SSH after two minutes" >&2
	exit 1
	;;
status)
	if in_myeos; then echo "MyeOS"
	elif in_shell_net; then echo "rescue shell"
	elif in_shell_serial; then echo "rescue shell (serial port only)"
	elif in_fastboot; then echo "bootloader (fastboot)"
	else echo "not reachable"; fi
	;;
*)
	echo "usage: $0 enter [BOOT_A.IMG]|run 'COMMAND'|linux|status" >&2
	exit 2
	;;
esac
