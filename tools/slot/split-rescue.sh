#!/bin/sh
# The userdata split, run in the initramfs rescue shell (root is not mounted there). See
# docs/MYEOS-ANDROID.md, "The userdata split". With this script and a static myeos-slot in one directory:
#
#   sh split-rescue.sh check     the MyeOS disk's loop device and myeos-slot's plan; until the shrink,
#                                myeos-slot refuses because the root filesystem is too big (expected)
#   sh split-rescue.sh shrink    e2fsck -f -p, resize2fs to the new root size, e2fsck -f -n
#   sh split-rescue.sh write     detaches the loop device, then myeos-slot split-userdata --write
#   reboot -f                    the kernel reads the new tables at the next start
#
# Each step stops at the first failure. Up to "write", a restart undoes nothing and breaks nothing: the
# initramfs grows the root filesystem back to fill its partition. The tests (split-tests.sh) run this
# script on copies, with UD, DISK, ROOT_UUID set to them.
set -u
D=$(cd "$(dirname "$0")" && pwd)
UD=${UD:-/dev/sda20}
DISK=${DISK:-/dev/sda}
# the root filesystem's UUID, as the initramfs finds root by it (not written here: it is this install's)
ROOT_UUID=${ROOT_UUID:-$(tr ' ' '\n' < /proc/cmdline | sed -n 's/^pmos_root_uuid=//p')}
AT=31767552
ROOTB=29517427
SLOT=${SLOT:-$D/myeos-slot}

stop() { echo "STOPPED: $*"; exit 1; }
[ -n "$ROOT_UUID" ] || stop "no pmos_root_uuid on the kernel command line"

# The MyeOS disk's loop device (as the initramfs makes it: 4096-byte sectors, partitions scanned)
loopdev() {
	L=$(losetup -j "$UD" | head -n1 | cut -d: -f1)
	[ -n "$L" ] || L=$(losetup --show -Pf --sector-size 4096 "$UD") || stop "losetup"
	P2=${L}p2
	i=0
	while [ ! -b "$P2" ] && [ $i -lt 50 ]; do sleep 0.1; i=$((i + 1)); done
	[ -b "$P2" ] || stop "no $P2"
	grep -q "^$P2 " /proc/mounts && stop "$P2 is mounted"
	echo "MyeOS disk: $L ($UD), root $P2"
}

plan() {
	"$SLOT" split-userdata --disk "$DISK" --userdata "$UD" --at $AT --root-uuid "$ROOT_UUID" "$@"
}

[ -e /etc/mtab ] || touch /etc/mtab # resize2fs needs it (the initramfs does the same)

case "${1:-}" in
check)
	loopdev
	echo "root filesystem: $(blkid "$P2")"
	plan
	echo "(a refusal above for a filesystem that is too big is expected before 'shrink')"
	;;
shrink)
	loopdev
	blkid "$P2" | grep -q "UUID=\"$ROOT_UUID\"" || stop "$P2 is not the root filesystem $ROOT_UUID"
	echo "== e2fsck -f -p"
	e2fsck -f -p "$P2"; r=$?
	[ $r -lt 4 ] || stop "e2fsck exit $r"
	echo "e2fsck exit $r"
	echo "== resize2fs to $ROOTB blocks"
	resize2fs "$P2" $ROOTB || stop "resize2fs"
	echo "== e2fsck -f -n"
	e2fsck -f -n "$P2" || stop "e2fsck -n found problems after the shrink"
	echo "shrink done; next: write"
	;;
write)
	# a mounted partition (MyeOS running from it) stops everything: losetup -d on a busy loop device
	# does not fail, it only marks it to go when released
	for l in $(losetup -j "$UD" | cut -d: -f1); do
		grep -q "^${l}p[0-9]* " /proc/mounts && stop "$l has a mounted partition (run this in the rescue shell)"
	done
	for l in $(losetup -j "$UD" | cut -d: -f1); do
		losetup -d "$l" || stop "losetup -d $l"
	done
	plan --write || stop "myeos-slot"
	sync
	echo "split written; next: reboot -f"
	;;
*)
	echo "usage: sh split-rescue.sh check | shrink | write"
	exit 2
	;;
esac
