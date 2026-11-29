#!/bin/sh
# Stage 5 of docs/5G.md: bring the two modems together.
#
#   imp-test.sh [param=value ...]
#
# On a test image made with "pcie1-test-image.py --ipa-test --uc-stream":
# loads the rebuilt IPA driver with the proxy for the 5G modem's link
# (ipa-imp, with any module parameters given, for example imp_grant=0 or
# imp_step_ms=1200), starts the main modem, brings the 5G modem up, serves
# its storage sync in the background, joins it to QRTR, and then hands its
# IP_HW_OFFLOAD_0 channels to the proxy. From there the proxy tells the IPA's
# microcontroller where the doorbells are and tells the main modem that the
# 5G modem is there; what the main modem asks for in return is in the kernel
# log.
#
# A wrong step can reset the phone. So the journal is told to reach storage
# every second for this boot, and every step is written to imp-test.log
# beside this script and synced first. After a reset, that file and
# "journalctl -b -1 -k" say how far it got.
# Run as root on the phone.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
LOG=$HERE/imp-test.log
MHI=/sys/bus/mhi

step() {
	echo "$(cut -d' ' -f1 /proc/uptime) $*" >> "$LOG"
	sync
	echo "### $*"
}

: > "$LOG"
step "start: $(tr -d '\0' < /proc/device-tree/model), parameters: $*"

mkdir -p /run/systemd/journald.conf.d
printf '[Journal]\nSyncIntervalSec=1\n' > /run/systemd/journald.conf.d/imp-test.conf
systemctl restart systemd-journald

step "IPA driver and main modem"
sh "$HERE/ipa-test.sh" start "$@" 2>&1 | grep -E "^IPA driver|^main modem|not |already" || true
[ -d /sys/bus/mhi/drivers/ipa-imp ] || { step "the loaded IPA driver has no proxy (ipa-imp)"; exit 1; }
sleep 8

# A 5G modem left running by the boot before comes up wanting to hand over a
# crash dump, so start from power off.
step "5G modem off, then on"
sh "$HERE/sahara-boot.sh" off > /dev/null 2>&1
sleep 2
sh "$HERE/sahara-boot.sh" on > /tmp/imp-test-on.log 2>&1 || { tail -5 /tmp/imp-test-on.log; step "the 5G modem did not come up"; exit 1; }
grep -E "^MHI: state|^BHI:" /tmp/imp-test-on.log | tail -2
[ -e "$MHI/devices/mhi0_IP_HW_OFFLOAD_0" ] || { step "the 5G modem's driver has no IP_HW_OFFLOAD_0 channels"; exit 1; }

step "storage sync served in the background, QRTR joined"
systemd-run --quiet --collect --unit=myeos-x50-efs sh "$HERE/sahara-boot.sh" efs
sh "$HERE/sahara-boot.sh" qrtr 2>&1 | grep -E "^node [23]:" || true
sleep 3

dmesg -C
# From here on, note the time on storage four times a second: after a reset
# the last one says when.
( while :; do echo "$(cut -d' ' -f1 /proc/uptime) alive" >> "$LOG"; sync; sleep 0.25; done ) &
BEAT=$!
step "handing the channels to the proxy"
echo mhi0_IP_HW_OFFLOAD_0 > "$MHI/drivers/ipa-imp/bind" 2>/dev/null
step "handed over (result $?)"
n=0
while [ $n -lt "${WAIT:-30}" ]; do
	sleep 1
	n=$((n + 1))
	dmesg | grep -q "imp: answered the main modem" && break
done
step "waited $n s for the main modem's request to be answered"
sleep "${AFTER:-10}"
kill $BEAT 2>/dev/null
dmesg | grep -E "imp:|microcontroller|REMOTE_IPA_INFO|arm-smmu|mhi mhi0|mhi-pci-generic|remoteproc|ipa 1e40000" | cut -c1-190
step "done"
