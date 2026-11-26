#!/bin/bash
# From Android (slot b): mount the Nura rootfs in system_a read-only and decode its journal.
# usage: pull-journal.sh <name>
set -e
L="/c/Users/Privacy Portal/OnePlus 7 Pro 5G GNOME/backup/logs"; N=${1:-boot}
mkdir -p "$L"; rm -rf "$L/journal"
cat > "$L/.mnt.sh" <<'EOF'
M=/data/local/tmp/nroot
mkdir -p $M
if ! mountpoint -q $M; then
  D=$(losetup -r -o 511705088 -s -f /dev/block/by-name/system_a)
  mount -t ext4 -o ro,noload $D $M
fi
EOF
MSYS_NO_PATHCONV=1 adb push "$(cygpath -w "$L/.mnt.sh")" /data/local/tmp/nmnt.sh >/dev/null
adb shell "su -c 'sh /data/local/tmp/nmnt.sh'"
adb exec-out "su -c 'cd /data/local/tmp/nroot/var/log && tar -cf - journal 2>/dev/null'" | tar -xf - -C "$L"
adb shell "su -c 'umount /data/local/tmp/nroot'" || true
MSYS_NO_PATHCONV=1 wsl -d Ubuntu-24.04 --exec bash -c "cd '/mnt/c/Users/Privacy Portal/OnePlus 7 Pro 5G GNOME/backup/logs' && journalctl -D journal --no-pager -o short-monotonic 2>/dev/null | sed 's/oneplus-7pro5g //' > $N.txt; wc -l $N.txt; tail -1 $N.txt | cut -c1-150"
