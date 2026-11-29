#!/bin/sh
# Stage 5 of docs/5G.md: try the IPA microcontroller's commands by hand.
#
#   ipa-uc-test.sh no-op        a command the microcontroller does not know;
#                               shows that it answers at all (status 4)
#   ipa-uc-test.sh doorbells    tell it where the 5G modem's four doorbells
#                               are, one mailbox each (REMOTE_IPA_INFO)
#
# Needs the rebuilt IPA driver with both patches of ipa-imp, loaded by
# ipa-test.sh, and a test image made with --uc-stream: without the
# microcontroller's IOMMU stream the phone resets when the command is sent.
# Every step is written to ipa-uc-test.log beside this script and synced
# first, so that a reset leaves a trace of how far it got.
# Run as root on the phone.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
LOG=$HERE/ipa-uc-test.log
A=$(ls -d /sys/devices/platform/soc@0/*.ipa 2>/dev/null | head -1)/uc_test
[ -e "$A" ] || { echo "no uc_test attribute: the loaded IPA driver is not the patched one"; exit 1; }

# channel 104, event ring 5, channel 105, event ring 6 of the 5G modem,
# in the order of the mailboxes the main modem writes to
DOORBELLS="40300640 40300728 40300648 40300730"

step() {
	echo "$(cut -d' ' -f1 /proc/uptime) $*" >> "$LOG"
	sync
}

send() {
	step "sending: $1"
	if echo "$1" > "$A" 2>/dev/null; then r=accepted; else r="not accepted"; fi
	step "$r: $1"
	echo "$1: $r"
}

step "start: $(tr -d '\0' < /proc/device-tree/model), IOMMU streams $(od -An -tx1 /proc/device-tree/soc@0/ipa@1e00000/iommus | tr -d ' \n' | sed 's/0000002f0000\(05..\)00000000/\1 /g')"
dmesg -C
case "${1:-}" in
no-op)
	send no-op
	;;
doorbells)
	n=0
	for d in $DOORBELLS; do
		send "remote $d $n"
		n=$((n + 1))
	done
	;;
*)
	echo "usage: $0 no-op|doorbells"
	exit 2
	;;
esac
dmesg | grep -E "microcontroller|REMOTE_IPA_INFO|smmu" | cut -c1-150
step "done"
