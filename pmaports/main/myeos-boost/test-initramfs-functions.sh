#!/bin/busybox ash
# shellcheck shell=dash disable=SC1090,SC1091,SC3043
#
# Checks initramfs-functions.sh on a running MyeOS, as root, without changing anything: postmarketOS's
# initramfs files are copied to a temporary directory and read there, losetup and parted are replaced by
# stand-ins that cannot write, and the only devices read are the MyeOS disk's root partition and the
# partition table of the loop device it is open on.
#
#   sudo busybox ash test-initramfs-functions.sh [path to initramfs-functions.sh]
#
# Run by hand; not part of a package build.

here=$(dirname "$0")
src=${1:-$here/initramfs-functions.sh}
pmos=/usr/share/initramfs
fails=0
t=$(mktemp -d)
made_flag=
[ -e /tmp/debug_shell_exited ] || made_flag=y
trap 'rm -rf "$t" /tmp/myeos-rescue-left; [ -n "$made_flag" ] && rm -f /tmp/debug_shell_exited' EXIT

cp "$pmos"/init_functions.sh "$t"/init_functions.sh
cp "$pmos"/init_functions_2nd.sh "$t"/init_functions_2nd_pmos.sh
cp "$src" "$t"/init_functions_2nd.sh

ok() { echo "ok:   $*"; }
bad() { echo "FAIL: $*"; fails=$((fails + 1)); }
now() { cut -d' ' -f1 /proc/uptime; }
took() { awk -v a="$1" -v b="$2" 'BEGIN { printf "%.2f", b - a }'; }

# The values init.sh would have read from the kernel command line and deviceinfo
root_uuid=$(sed -n 's/.*pmos_root_uuid=\([^ ]*\).*/\1/p' /proc/cmdline)
boot_uuid=$(sed -n 's/.*pmos_boot_uuid=\([^ ]*\).*/\1/p' /proc/cmdline)
deviceinfo_rootfs_image_sector_size=4096
# (not "loop": the functions under test have a local variable of that name)
test_loop=$(losetup -j /dev/disk/by-partlabel/myeos 2>/dev/null | cut -d: -f1 | head -n 1)
[ -n "$root_uuid" ] || { echo "no pmos_root_uuid on this kernel's command line"; exit 1; }
[ -n "$test_loop" ] || { echo "the MyeOS disk is not open on a loop device"; exit 1; }

MYEOS_INITFS=$t
# The key check must never open a real rescue shell on a running phone: it reads this command line, not
# the kernel's (which says androidboot.mode=recovery after a restart into the rescue shell), and its
# shell is a stand-in wherever it could be reached (see 1b).
mkdir -p "$t"/sbin
sed 's/androidboot\.mode=recovery/androidboot.mode=normal/g' /proc/cmdline > "$t"/cmdline
MYEOS_CMDLINE=$t/cmdline
if [ -e /tmp/myeos-key-up ] || [ -e /tmp/myeos-key-down ]; then
	echo "/tmp/myeos-key-up or -down exists: remove it first"
	exit 1
fi
. "$t"/init_functions.sh
. "$t"/init_functions_2nd.sh

# Stand-ins. losetup hands out the loop device the running system already has the MyeOS disk on, and
# notes its arguments in a file (it runs inside $(...), where a variable would not outlive it).
calls=$t/losetup-calls
losetup() { echo "$*" >> "$calls"; case "$*" in -d*) return 0 ;; esac; echo "$test_loop"; }
losetup_calls() { tr '\n' '|' < "$calls" 2>/dev/null; }
parted() { [ "${3:-}" = print ] && command parted "$@" && return; echo "parted $* refused by the test" >&2; return 1; }
partprobe() { echo "partprobe refused by the test" >&2; return 1; }
iskey() { return 1; }
modprobe() { return 0; }

# 1. check_keys: quick, and the flag is there afterwards
rm -f /tmp/debug_shell_exited
a=$(now); check_keys; b=$(now)
[ -e /tmp/debug_shell_exited ] && ok "check_keys finished" || bad "check_keys left no flag"
[ "$(took "$a" "$b" | tr -d .)" -lt 30 ] && ok "check_keys took $(took "$a" "$b") s" \
	|| bad "check_keys took $(took "$a" "$b") s"

# 1b. the rescue shell: asked for by the bootloader's recovery mode or by a key seen earlier, and the
# start goes on when the shell is left. debug_shell and the buzzer are stand-ins here.
debug_shell() { echo shell >> "$t"/shell-calls; }
beebzzr() { echo "buzz $*" >> "$t"/shell-calls; }
shell_calls() { [ -e "$t"/shell-calls ] && tr '\n' '|' < "$t"/shell-calls; }
rm -f /tmp/debug_shell_exited "$t"/shell-calls
check_keys
[ -z "$(shell_calls)" ] && ok "no key, an ordinary start: no rescue shell" || bad "rescue shell without a reason: $(shell_calls)"
sed 's/androidboot\.mode=normal/androidboot.mode=recovery/g' "$t"/cmdline > "$t"/cmdline-recovery
grep -qw 'androidboot.mode=recovery' "$t"/cmdline-recovery || echo "androidboot.mode=recovery" >> "$t"/cmdline-recovery
rm -f /tmp/debug_shell_exited "$t"/shell-calls
MYEOS_CMDLINE=$t/cmdline-recovery check_keys
case "$(shell_calls)" in *shell*) ok "recovery mode opens the rescue shell" ;; *) bad "recovery mode did not open the rescue shell" ;; esac
[ -e /tmp/debug_shell_exited ] && ok "and the start goes on when the shell is left" || bad "the start does not go on after the shell"
[ -x "$t"/sbin/linux ] && grep -q pmos_continue_boot "$t"/sbin/linux && ok "'linux' is there and continues the start" || bad "no 'linux' command"
busybox ash -n "$t"/sbin/linux && ok "'linux' is a valid script" || bad "'linux' does not parse"
[ -e /tmp/myeos-rescue-left ] && ok "the shell's end is marked for 'linux'" || bad "no /tmp/myeos-rescue-left after the shell"
rm -f /tmp/myeos-rescue-left
# 'linux' stops whatever has the shell's serial port open (a stand-in file here), including a holder that
# is started again, as postmarketOS's login prompt is
: > "$t"/port
sleep 30 < "$t"/port &
h1=$!
( i=0; while [ $i -lt 3 ]; do sleep 30 < "$t"/port; sleep 0.2; i=$((i + 1)); done ) &
h2=$!
sleep 0.2
a=$(now)
n=$(MYEOS_RESCUE_PORT=$t/port "$t"/sbin/linux --release)
b=$(now)
sleep 0.3
left=0
for f in /proc/[0-9]*/fd/*; do [ "$(readlink "$f" 2> /dev/null)" = "$t/port" ] && left=$((left + 1)); done
kill -0 "$h1" 2> /dev/null && bad "the holder of the port is still running"
[ "$left" = 0 ] && [ "${n:-0}" -ge 2 ] && ok "'linux' stopped $n holders of the serial port, one of them started again, in $(took "$a" "$b") s" \
	|| bad "'linux' left $left holders of the serial port (stopped ${n:-none})"
kill "$h2" 2> /dev/null
wait 2> /dev/null
grep -q "linux" "$t"/.profile 2>/dev/null && ok "the shell's greeting names it" || bad "no greeting"
for k in up down; do
	rm -f /tmp/debug_shell_exited "$t"/shell-calls
	: > /tmp/myeos-key-$k
	check_keys
	rm -f /tmp/myeos-key-$k
	case "$(shell_calls)" in *shell*) ok "a volume-$k key seen before the check opens the rescue shell" ;; *) bad "volume-$k seen earlier was ignored" ;; esac
done
rm -f /tmp/debug_shell_exited

# 1c. the USB network: set up at once when the USB controller is there, and beside the boot, as soon as
# it comes, when it is not. The set-up itself is a stand-in here (the real one would rebuild the phone's
# USB gadget), and the controllers are looked for in a directory of the test's.
myeos_usb_network_now() { echo "setup ${1:-at-once}" >> "$t"/usb-calls; }
usb_calls() { [ -e "$t"/usb-calls ] && tr '\n' '|' < "$t"/usb-calls; }
if [ -e /tmp/myeos-usb-waiting ]; then
	bad "/tmp/myeos-usb-waiting exists: remove it first"
else
	mkdir "$t"/udc; : > "$t"/udc/a600000.usb
	MYEOS_UDC_DIR=$t/udc setup_usb_network
	[ "$(usb_calls)" = "setup at-once|" ] && [ ! -e /tmp/myeos-usb-waiting ] && ok "USB controller there: the network is set up at once" \
		|| bad "USB controller there, but: '$(usb_calls)'"
	rm -f "$t"/usb-calls "$t"/udc/a600000.usb
	a=$(now); MYEOS_UDC_DIR=$t/udc setup_usb_network; b=$(now)
	[ -z "$(usb_calls)" ] && [ -e /tmp/myeos-usb-waiting ] && [ "$(took "$a" "$b" | tr -d .)" -lt 10 ] \
		&& ok "no USB controller yet: the step returns at once ($(took "$a" "$b") s) and nothing is set up" \
		|| bad "no USB controller yet, but: '$(usb_calls)' after $(took "$a" "$b") s"
	sleep 0.3
	[ -z "$(usb_calls)" ] && ok "still waiting 0.3 s later" || bad "set up without a controller: '$(usb_calls)'"
	: > "$t"/udc/a600000.usb
	sleep 0.3
	[ "$(usb_calls)" = "setup late|" ] && [ ! -e /tmp/myeos-usb-waiting ] && ok "the controller comes: the network is set up then, with the DHCP server" \
		|| bad "the controller came, but: '$(usb_calls)'"
	# the rescue shell waits for a set-up that is still waiting
	rm -f "$t"/usb-calls "$t"/udc/a600000.usb "$t"/shell-calls /tmp/debug_shell_exited
	MYEOS_UDC_DIR=$t/udc setup_usb_network
	( sleep 0.4; : > "$t"/udc/a600000.usb ) &
	a=$(now); MYEOS_UDC_DIR=$t/udc MYEOS_CMDLINE=$t/cmdline-recovery check_keys; b=$(now)
	case "$(shell_calls)" in *shell*) [ "$(usb_calls)" = "setup late|" ] && [ "$(took "$a" "$b" | tr -d .)" -ge 35 ] \
		&& ok "the rescue shell opens once the late USB network is set up ($(took "$a" "$b") s)" \
		|| bad "the rescue shell did not wait for the USB network: '$(usb_calls)' after $(took "$a" "$b") s" ;;
	*) bad "no rescue shell" ;; esac
	rm -f /tmp/debug_shell_exited /tmp/myeos-usb-waiting
	dmesg | tail -n 5 | grep -q "myeos: the USB controller came" && ok "and the kernel log says the controller was late" || bad "no line in the kernel log"
fi

# 2. myeos_pmos runs postmarketOS's own version, then MyeOS's is back
rm -f /tmp/debug_shell_exited
a=$(now); myeos_pmos check_keys; b=$(now)
[ "$(took "$a" "$b" | tr -d .)" -ge 95 ] && ok "postmarketOS's check_keys took $(took "$a" "$b") s" \
	|| bad "postmarketOS's check_keys took only $(took "$a" "$b") s: was it MyeOS's?"
rm -f /tmp/debug_shell_exited
a=$(now); check_keys; b=$(now)
[ "$(took "$a" "$b" | tr -d .)" -lt 30 ] && ok "MyeOS's check_keys is back" || bad "MyeOS's check_keys is gone"
type myeos_mount_subpartitions >/dev/null 2>&1 && ok "MyeOS's functions are still defined" \
	|| bad "MyeOS's functions are gone"

# 3. the MyeOS disk found by name, its root partition by UUID
PMOS_ROOT="" PMOS_BOOT="" SUBPARTITION_DEV="" SUBPARTITION_LOOP=""
rm -f "$calls"
a=$(now); myeos_mount_subpartitions; rc=$?; b=$(now)
[ $rc -eq 0 ] && ok "MyeOS disk found in $(took "$a" "$b") s" || bad "MyeOS disk not found (rc $rc)"
[ "$PMOS_ROOT" = "${test_loop}p2" ] && ok "root is partition 2 of the loop device" || bad "root is '$PMOS_ROOT'"
[ "$PMOS_BOOT" = "${test_loop}p1" ] && ok "boot is partition 1 of the loop device" || bad "boot is '$PMOS_BOOT'"
[ "$SUBPARTITION_DEV" = "$(readlink -f /dev/disk/by-partlabel/myeos)" ] && ok "SUBPARTITION_DEV is the myeos partition" \
	|| bad "SUBPARTITION_DEV is '$SUBPARTITION_DEV'"
case "$(losetup_calls)" in *"--sector-size 4096 /dev/"*) ok "losetup used 4096-byte sectors" ;;
	*) bad "losetup called as '$(losetup_calls)'" ;; esac

# 4. a root UUID that does not match: the loop device is let go and the step reports failure
rm -f "$calls"
real_uuid=$root_uuid root_uuid=00000000-0000-0000-0000-000000000000
myeos_mount_subpartitions; rc=$?
root_uuid=$real_uuid
[ $rc -ne 0 ] && ok "a different UUID is not taken" || bad "a different UUID was taken"
case "$(losetup_calls)" in *"|-d $test_loop|"*) ok "and the loop device is let go" ;;
	*) bad "loop device kept: '$(losetup_calls)'" ;; esac

# 5. resize_root_partition, MyeOS's case: reads only the root partition and the loop device's table
PMOS_ROOT="${test_loop}p2" SUBPARTITION_LOOP="$test_loop"
out=$(resize_root_partition 2>&1)
case "$out" in "Not resizing root partition (${test_loop}p2): no free space left") ok "resize: $out" ;;
	*) bad "resize said: $out" ;; esac

# 6. resize_root_partition, any other case: postmarketOS's version
SUBPARTITION_LOOP=""
out=$(resize_root_partition 2>&1)
case "$out" in *"Unable to resize root partition: failed to find qualifying partition"*)
	ok "resize without a MyeOS disk goes to postmarketOS's version" ;;
	*) bad "resize without a MyeOS disk said: $out" ;; esac

echo
[ $fails -eq 0 ] && echo "all passed" || echo "$fails failed"
exit $fails
