#!/bin/sh
# Stage 3 of docs/5G.md, on a pcie1 test image, as root on the phone:
#
#   sahara-boot.sh on    bring the SDX50M onto PCIe, have the kernel's MHI
#                        driver send its first loader, then serve the rest of
#                        its firmware over the Sahara channel
#   sahara-boot.sh off   unbind the driver, power the modem down, tidy up
#
# Stage 2 bound the MHI PCI driver with the SDX55's settings, which have no
# Sahara channel. The only settings in the driver that have both a loader to
# send and the Sahara channel pair (2 and 3) belong to the QDU100, so the
# modem is bound with those here, and its sbl1.mbn is offered under the file
# name they ask for. The channel is handed to sahara-server.py by the bridge
# module in mhi-bridge/, which has to be built first (see docs/5G.md).
#
# Nothing is written to flash. The firmware and the modem's partitions are
# only read.
#
# Once the modem is running, the kernel's own drivers attach to the channel
# names in the QDU100 table (a network interface, a diagnostics port, a GNSS
# port). Those names are the QDU100's, not this modem's: leave them alone.
# Opening the loopback channel makes the modem raise its fatal-error line and
# restart (docs/5G.md, stage 3).
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
KO=${KO:-$HERE/mhi-bridge/myeos_mhi_bridge.ko}
PCI=/sys/bus/pci/devices/0001:01:00.0
DRV=/sys/bus/pci/drivers/mhi-pci-generic
FWPATH=/sys/module/firmware_class/parameters/path
step() { echo; echo "### $*"; }

if [ "${1:-}" = off ]; then
	[ -e "$PCI/driver" ] && echo 0001:01:00.0 > "$DRV/unbind"
	echo "17cb 0305" > "$DRV/remove_id" 2>/dev/null
	rmmod myeos_mhi_bridge 2>/dev/null
	# Forget the device before it loses power: a powered-down modem that
	# the kernel still lists reads back as all ones the next time round.
	[ -e "$PCI" ] && echo 1 > "$PCI/remove"
	python3 "$HERE/sdx50m-power.py" off
	python3 "$HERE/tlmm.py" set 102 0
	umount /tmp/modem_b 2>/dev/null
	exit 0
fi
[ "${1:-}" = on ] || { echo "usage: $0 on|off"; exit 2; }

case "$(tr -d '\0' < /proc/device-tree/model)" in
*"pcie1 test"*) ;;
*) echo "this needs the pcie1 test image (tools/5g/pcie1-test-image.py)"; exit 1 ;;
esac
[ -f "$KO" ] || { echo "bridge module not built: $KO"; exit 1; }

OUT=${OUT:-/home/user/kbuild/sahara-runs/$(date +%Y%m%d-%H%M%S)}
mkdir -p "$OUT"
echo "results in $OUT"

step "firmware from the modem partition"
mkdir -p /tmp/modem_b /tmp/fw/qcom/qdu100
mountpoint -q /tmp/modem_b || mount -o ro /dev/disk/by-partlabel/modem_b /tmp/modem_b
cp /tmp/modem_b/image/sdx50m/sbl1.mbn /tmp/fw/qcom/qdu100/xbl_s.melf
ls -l /tmp/modem_b/image/sdx50m/ | awk 'NR>1 {print $5, $9}'
OLDPATH=$(cat "$FWPATH")
printf %s /tmp/fw > "$FWPATH"
restore() { printf %s "$OLDPATH" > "$FWPATH"; }

step "bridge module"
modprobe mhi_pci_generic
lsmod | grep -q '^myeos_mhi_bridge ' || insmod "$KO" debug="${DEBUG:-0}" || { restore; exit 1; }
dmesg -C

step "modem onto the bus"
[ -e "$PCI" ] && echo 1 > "$PCI/remove"
python3 "$HERE/sdx50m-power.py" on
python3 "$HERE/tlmm.py" set 102 1
sleep 1
echo 1 > /sys/bus/pci/rescan
sleep 1
if [ ! -e "$PCI" ]; then
	echo "the modem did not appear on PCIe"
	restore
	exit 1
fi
# keep the link awake for the whole transfer
echo on > "$PCI/power/control"
python3 "$HERE/bhi-read.py"

step "bind the MHI driver with the QDU100 settings"
INFO=$(grep " mhi_qcom_qdu100_info" /proc/kallsyms | cut -d" " -f1)
[ -n "$INFO" ] || { echo "settings structure not found in kallsyms"; restore; exit 1; }
python3 "$HERE/bhi-watch.py" "${WATCH:-150}" > "$OUT/bhi-watch.log" 2>&1 &
WATCHER=$!
sleep 0.3
echo "17cb 0305 ffffffff ffffffff 0 0 $INFO" > "$DRV/new_id"

DEV=
n=0
while [ $n -lt 150 ]; do
	DEV=$(ls /dev/mhi*_SAHARA 2>/dev/null | head -1)
	[ -n "$DEV" ] && break
	sleep 0.1
	n=$((n + 1))
done
restore
if [ -z "$DEV" ]; then
	echo "no Sahara channel appeared"
	kill $WATCHER 2>/dev/null
	cat "$OUT/bhi-watch.log"
	dmesg | cut -c1-200
	exit 1
fi
echo "Sahara channel: $DEV"

step "serve the firmware"
# shellcheck disable=SC2086
python3 "$HERE/sahara-server.py" --firmware /tmp/modem_b/image/sdx50m --out "$OUT" \
	--log "$OUT/sahara.log" ${SERVER_ARGS:-} "$DEV"
echo "server exit status: $?"

step "afterwards"
sleep "${SETTLE:-15}"
kill $WATCHER 2>/dev/null
wait $WATCHER 2>/dev/null
echo "the modem's registers over time:"
cat "$OUT/bhi-watch.log"
step "kernel log"
dmesg | cut -c1-220 | tee "$OUT/dmesg.log" | tail -n "${DMESG_LINES:-80}"
step "state now"
echo "driver bound: $([ -e "$PCI/driver" ] && basename "$(readlink "$PCI/driver")" || echo none)"
echo "runtime power: $(cat "$PCI/power/runtime_status" 2>/dev/null)"
echo "MHI devices: $(ls /sys/bus/mhi/devices/ 2>/dev/null | tr '\n' ' ')"
python3 "$HERE/bhi-read.py"
echo "modem status lines (142 = running, 53 = fatal error):"
python3 "$HERE/tlmm.py" read 142 53
