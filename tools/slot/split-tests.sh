#!/bin/sh
# Tests for `myeos-slot split-userdata`, on copies, on the phone, as root:
#   sudo sh split-tests.sh MYEOS_SLOT_BINARY
# Needs in /var/tmp/split-test: sda20-first-8MiB.bin and sda20-last-1MiB.bin (the first 8 MiB and last
# 1 MiB of userdata from the backup: the MyeOS disk's real GPT), and next to this script gpt-read.py,
# gpt-check.py and split-check.py. The phone's disks are only read (gpt-read.py saves sda's GPT).
#
# It builds a sparse copy of userdata (243 GB, on the root filesystem) with that GPT and a test ext4 in
# partition 2 (another UUID and label, not the real root), made small and grown as the phone's was, fills
# it with files spread over the whole disk, then runs the split with split-rescue.sh, as in the rescue
# shell (check, shrink, write), pointed at the copies. Expected:
#  1  used blocks and inodes past the new end (so the shrink has to move them)
#  2  refused (filesystem too big), unchanged           5  dry run: checks pass, unchanged
#  3  four refusals, unchanged; 3b stopped, attached,   6  written      7  ALL CHECKS PASSED, valid
#     autoclear 0, unchanged
#  4  e2fsck 0, resize2fs 0, e2fsck -n 0                8  2 partitions, no free space at the end, e2fsck
#                                                          clean, resize2fs "Nothing to do", files the same
#                                                       9  refused (already split)
set -u
S="$1"
H="$(cd "$(dirname "$0")" && pwd)"
W=/var/tmp/split-test
T=/tmp/split-t
FIRST=2125192 UDB=59284083 AT=31767552
NEWB=$((AT - FIRST)) ROOTB=29517427
U=$(cat /proc/sys/kernel/random/uuid)
step() { echo; echo "######## $*"; }
# the first 8 MiB and last 1 MiB of a (sparse) image, read with seeks
rhash() { n=$(( $(stat -c %s "$1") / 4096 )); { dd if="$1" bs=4096 count=2048 status=none; dd if="$1" bs=4096 skip=$((n - 256)) status=none; } | sha256sum | cut -c1-16; }
regions() { echo "$(rhash $T/t1/sda.img) $(rhash $W/ud.img)"; }
# the initramfs counts partitions with its busybox fdisk
BB=/tmp/initfs-read/bin/busybox; [ -x $BB ] || BB=busybox
rescue() { UD=$W/ud.img DISK=$T/t1/sda.img ROOT_UUID="$U" SLOT="$S" sh "$H/split-rescue.sh" "$@"; echo "exit $?"; }
run() { "$S" split-userdata --disk $T/t1/sda.img --userdata $W/ud.img --root-uuid "$U" "$@"; echo "exit $?"; }

step "0. setup: sda's GPT now, a copy of userdata with the MyeOS disk's GPT, a test filesystem"
rm -rf $T; mkdir -p $T $W/mnt
python3 "$H/gpt-read.py" $T/save >/dev/null || exit 1
python3 "$H/gpt-check.py" make $T/save $T/t0 >/dev/null && python3 "$H/gpt-check.py" make $T/save $T/t1 >/dev/null || exit 1
rm -f $W/ud.img; truncate -s $((UDB * 4096)) $W/ud.img
dd if=$W/sda20-first-8MiB.bin of=$W/ud.img bs=1M conv=notrunc status=none
dd if=$W/sda20-last-1MiB.bin of=$W/ud.img bs=4096 seek=$((UDB - 256)) conv=notrunc status=none
L=$(losetup --show -Pf --sector-size 4096 $W/ud.img) || exit 1
echo "$L: partition 2 is $(( $(cat /sys/class/block/${L#/dev/}p2/size) / 8 )) blocks"
mkfs.ext4 -q -F -U "$U" -L split-test -O orphan_file,metadata_csum_seed ${L}p2 1000000 || exit 1
resize2fs ${L}p2 >/dev/null 2>&1
dumpe2fs -h ${L}p2 2>/dev/null | grep -E "^(Filesystem features|Block count|Inodes per group)"
mount ${L}p2 $W/mnt || exit 1
cd $W/mnt
i=0
while [ $i -lt 300 ]; do
	mkdir -p d$i/s
	head -c $(( (i % 7 + 1) * 65536 )) /dev/urandom > d$i/a
	head -c 300000 /dev/urandom > d$i/s/b
	ln -s a d$i/l
	i=$((i + 1))
done
head -c 200000000 /dev/urandom > d150/big
ln d150/big d299/big-link
find . -type f | sort | xargs sha256sum > $W/before.sha
find . | sort > $W/before.list
ls -l d*/l | awk '{print $NF}' | sort | uniq -c > $W/before.links
cd /; umount $W/mnt
echo "$(wc -l < $W/before.sha) files, $(wc -l < $W/before.list) paths"

step "1. used blocks and inodes in the groups past the new end"
dumpe2fs ${L}p2 2>/dev/null | awk -v cut=$ROOTB '
	/^Group [0-9]+:/ { match($0, /Blocks [0-9]+-[0-9]+/); split(substr($0, RSTART + 7, RLENGTH - 7), r, "-"); s = r[1]; e = r[2] }
	/^ +[0-9]+ free blocks, [0-9]+ free inodes/ { if (s >= cut) { ub += e - s + 1 - $1; ui += ipg - $4 } }
	/^Inodes per group:/ { ipg = $4 }
	END { print "used blocks past the cut: " ub ", used inodes past the cut: " ui }'
losetup -d $L

step "2. split while the filesystem is still too big: refused, nothing changed"
before=$(regions); rescue check; run --at $AT --write; [ "$before" = "$(regions)" ] && echo "unchanged" || echo "CHANGED"

step "3. refused: wrong UUID; --at not on 1 MiB; --at outside userdata; userdata of the wrong size"
before=$(regions)
"$S" split-userdata --disk $T/t1/sda.img --userdata $W/ud.img --root-uuid 00000000-0000-0000-0000-000000000000 --at $AT --write; echo "exit $?"
run --at $((AT + 8)) --write
run --at 1000 --write
truncate -s 1G $T/small.img
"$S" split-userdata --disk $T/t1/sda.img --userdata $T/small.img --root-uuid "$U" --at $AT --write; echo "exit $?"
[ "$before" = "$(regions)" ] && echo "unchanged" || echo "CHANGED"

step "3b. split-rescue.sh write while the root is mounted (as on a running MyeOS): stopped, loop device untouched"
L=$(losetup -j $W/ud.img | head -n1 | cut -d: -f1)
mount ${L}p2 $W/mnt && rescue write
echo "loop device $(losetup -j $W/ud.img | grep -q "^$L:" && echo attached || echo GONE), autoclear $(losetup -l -n -O AUTOCLEAR $L | tr -d ' ')"
umount $W/mnt; [ "$before" = "$(regions)" ] && echo "unchanged" || echo "CHANGED"

step "4. split-rescue.sh shrink: e2fsck -f -p, resize2fs to $ROOTB blocks, e2fsck -f -n"
t0=$(date +%s); rescue shrink > $T/shrink.log 2>&1
grep -vE "^Pass [1-5]|^split-test: [0-9]+/" $T/shrink.log; echo "($(( $(date +%s) - t0 )) s)"

step "5. split-rescue.sh check after the shrink: checks pass, nothing changed"
before=$(regions); rescue check; [ "$before" = "$(regions)" ] && echo "unchanged" || echo "CHANGED"

step "6. split-rescue.sh write"
rescue write
losetup -j $W/ud.img | grep -q . && echo "A LOOP DEVICE IS STILL ATTACHED" || echo "no loop device on the copy"

step "7. independent check of both tables"
python3 "$H/split-check.py" $T/t0/sda.img $T/t1/sda.img $W/sda20-first-8MiB.bin $W/sda20-last-1MiB.bin $W/ud.img $AT
python3 "$H/gpt-check.py" check $T/t1 | tail -1

step "8. the MyeOS disk at its new size, as the kernel and the initramfs will see it"
k=$(dmesg | wc -l)
L=$(losetup --show -Pf --sector-size 4096 --sizelimit $((NEWB * 4096)) $W/ud.img) || exit 1
sleep 1
echo "$L: $(( $(cat /sys/class/block/${L#/dev/}/size) / 8 )) blocks; p1 $(( $(cat /sys/class/block/${L#/dev/}p1/size) / 8 )), p2 $(( $(cat /sys/class/block/${L#/dev/}p2/size) / 8 ))"
dmesg | tail -n +$((k + 1)) | grep -iE "gpt|${L#/dev/}" | head -5
echo "partitions as the initramfs counts them: $($BB fdisk -l $L 2>/dev/null | grep -cE "^ +[0-9]|^$L")"
echo "parted's last line (the initramfs grows root only if it says Free Space): $(parted -s $L print free 2>&1 | tail -n2 | head -n1)"
e2fsck -f -n ${L}p2 >/dev/null 2>&1; echo "e2fsck -n exit $?"
resize2fs ${L}p2 2>&1 | grep -v "^$" | tail -1
mount -o ro ${L}p2 $W/mnt && cd $W/mnt
echo "files not OK: $(sha256sum -c $W/before.sha 2>&1 | grep -vc ': OK$')"
find . | sort | cmp -s - $W/before.list && echo "paths: same" || echo "paths: DIFFERENT"
ls -l d*/l | awk '{print $NF}' | sort | uniq -c | cmp -s - $W/before.links && echo "symlinks: same" || echo "symlinks: DIFFERENT"
echo "hard links of big: $(stat -c %h d150/big)"
cd /; umount $W/mnt; losetup -d $L

step "9. running it again: refused (already split)"
run --at $AT --write

rm -f $W/ud.img $W/before.*; rm -rf $T
