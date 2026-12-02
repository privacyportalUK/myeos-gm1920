#!/bin/sh
# Take a screenshot of the phone's screen as it is, with GNOME's own
# screenshot shortcut, and copy it here. Run on the Mac.
#
#   look.sh [OUT.png]      default ./phone-screen.png
#
# The phone has to be unlocked: on the lock screen the shortcut does nothing.
# GNOME shows its usual "Screenshot captured" notice on the phone, and keeps
# the picture in ~/Pictures/Screenshots there; this deletes it afterwards.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
PHONE=${PHONE:-myeos}
OUT=${1:-phone-screen.png}
scp -q "$HERE/keys.py" "$PHONE:/tmp/myeos-keys.py"
new=$(ssh "$PHONE" 'D=$HOME/Pictures/Screenshots; mkdir -p "$D"; before=$(ls -1 "$D" 2>/dev/null | wc -l)
	sudo python3 /tmp/myeos-keys.py shift+print
	i=0; while [ $i -lt 20 ]; do
		n=$(ls -1t "$D" 2>/dev/null | head -1)
		[ "$(ls -1 "$D" | wc -l)" -gt "$before" ] && { sleep 0.5; echo "$D/$n"; exit 0; }
		sleep 0.5; i=$((i + 1))
	done; exit 1') || { echo "no screenshot (is the phone locked?)"; exit 1; }
scp -q "$PHONE:$new" "$OUT"
ssh "$PHONE" "rm -f \"$new\""
echo "$OUT"
