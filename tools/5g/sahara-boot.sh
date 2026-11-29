#!/bin/sh
# Stages 3 and 4 of docs/5G.md, on a pcie1 test image, as root on the phone:
#
#   sahara-boot.sh on     bring the SDX50M onto PCIe, have the kernel's MHI
#                         driver send its first loader, then serve the rest
#                         of its firmware over the Sahara channel
#   sahara-boot.sh efs    serve the running modem's storage sync (stays in
#                         the foreground; saves to files, not to partitions)
#   sahara-boot.sh qrtr   join the running modem to QRTR
#   sahara-boot.sh dump   restart a modem that has crashed (or force a running
#                         one to) and collect the memory dump it offers
#   sahara-boot.sh off    unbind the driver, power the modem down, tidy up
#
# The Sahara channel is handed to sahara-server.py by the bridge module in
# mhi-bridge/, which has to be built first (see docs/5G.md).
#
# Which MHI driver takes the modem:
#
#   - mhi-sdx50m/mhi_pci_generic.ko, if it has been built: the kernel's MHI
#     PCI driver with an entry for this modem (stage 4). ADDR_WIN=0 loads it
#     without the modem's address window.
#   - otherwise the phone's own mhi_pci_generic, bound by hand with the
#     QDU100's settings (stage 3): the only ones in it with both a loader to
#     send and the Sahara channel pair. Do not open the loopback channel with
#     those (docs/5G.md, stage 3).
#
# UNTRANSLATED=1 has the kernel stop translating bus addresses for the modem
# before it is put onto the bus (the IOMMU group of its root port is switched
# to "identity"). Android runs it that way. It only makes sense together with
# a test image made with --mhi-region: without a region of its own inside the
# modem's address window the driver has no memory the modem can reach.
#
# While this runs, the kernel is told not to give the modem's channels to
# drivers by itself. Each is handed over here, so that nothing talks to the
# modem unasked: Sahara and the loader's log while it loads, loopback and EFS
# to the bridge once it runs (which does nothing until they are opened), and
# QRTR only with "qrtr".
#
# Nothing is written to flash. The firmware and the modem's partitions are
# only read.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
KO=${KO:-$HERE/mhi-bridge/myeos_mhi_bridge.ko}
MHIKO=${MHIKO:-$HERE/mhi-sdx50m/mhi_pci_generic.ko}
PCI=/sys/bus/pci/devices/0001:01:00.0
DRV=/sys/bus/pci/drivers/mhi-pci-generic
MHI=/sys/bus/mhi
FWPATH=/sys/module/firmware_class/parameters/path
step() { echo; echo "### $*"; }

# bind CHANNEL DRIVER: hand one of the modem's channels to a driver
bind() {
	for d in "$MHI"/devices/*_"$1"; do
		[ -e "$d" ] || continue
		[ -e "$d/driver" ] && continue
		basename "$d" > "$MHI/drivers/$2/bind" 2>/dev/null || echo "could not give $1 to $2"
	done
}

# appear GLOB TENTHS: wait for a path to exist, print it
appear() {
	n=0
	while [ "$n" -lt "$2" ]; do
		# shellcheck disable=SC2086
		f=$(ls -d $1 2>/dev/null | head -1)
		[ -n "$f" ] && { echo "$f"; return 0; }
		sleep 0.1
		n=$((n + 1))
	done
	return 1
}

detach() {
	rmmod qrtr_mhi 2>/dev/null
	[ -e "$PCI/driver" ] && echo 0001:01:00.0 > "$DRV/unbind"
	echo "17cb 0305" > "$DRV/remove_id" 2>/dev/null
	# an own build of the driver is loaded afresh each time
	[ -f "$MHIKO" ] && rmmod mhi_pci_generic 2>/dev/null
	# Forget the device before it loses power or restarts: one that the
	# kernel still lists reads back as all ones the next time round.
	[ -e "$PCI" ] && echo 1 > "$PCI/remove"
}

status_lines() {
	echo "modem status lines (142 = running, 53 = fatal error):"
	python3 "$HERE/tlmm.py" read 142 53
}

case "${1:-}" in
off)
	detach
	rmmod myeos_mhi_bridge 2>/dev/null
	python3 "$HERE/sdx50m-power.py" off
	python3 "$HERE/tlmm.py" set 102 0
	umount /tmp/modem_b 2>/dev/null
	[ -e "$MHI/drivers_autoprobe" ] && echo 1 > "$MHI/drivers_autoprobe"
	exit 0
	;;
efs)
	OUT=${OUT:-/home/user/kbuild/sahara-runs/$(date +%Y%m%d-%H%M%S)-efs}
	mkdir -p "$OUT"
	bind EFS myeos_mhi_bridge
	DEV=$(appear "/dev/mhi*_EFS" 20) || { echo "no EFS channel"; exit 1; }
	exec python3 "$HERE/sahara-server.py" --efs-sync --out "$OUT" --log "$OUT/efs.log" "$DEV"
	;;
qrtr)
	modprobe qrtr_mhi
	bind IPCR qcom_mhi_qrtr
	sleep 2
	python3 "$HERE/qrtr-lookup.py" --nodes
	exit 0
	;;
on | dump) ;;
*)
	echo "usage: $0 on|efs|qrtr|dump|off"
	exit 2
	;;
esac

case "$(tr -d '\0' < /proc/device-tree/model)" in
*"pcie1 test"*) ;;
*) echo "this needs the pcie1 test image (tools/5g/pcie1-test-image.py)"; exit 1 ;;
esac
[ -f "$KO" ] || { echo "bridge module not built: $KO"; exit 1; }

OUT=${OUT:-/home/user/kbuild/sahara-runs/$(date +%Y%m%d-%H%M%S)-$1}
mkdir -p "$OUT"
echo "results in $OUT"

step "firmware from the modem partition"
mkdir -p /tmp/modem_b /tmp/fw/qcom/qdu100 /tmp/fw/qcom/sdx50m
mountpoint -q /tmp/modem_b || mount -o ro /dev/disk/by-partlabel/modem_b /tmp/modem_b
cp /tmp/modem_b/image/sdx50m/sbl1.mbn /tmp/fw/qcom/qdu100/xbl_s.melf
cp /tmp/modem_b/image/sdx50m/sbl1.mbn /tmp/fw/qcom/sdx50m/sbl1.mbn
ls -l /tmp/modem_b/image/sdx50m/ | awk 'NR>1 {print $5, $9}'
OLDPATH=$(cat "$FWPATH")
printf %s /tmp/fw > "$FWPATH"
restore() { printf %s "$OLDPATH" > "$FWPATH"; }

step "modules"
detach
if [ -f "$MHIKO" ]; then
	echo "MHI driver: own build with the SDX50M entry, address window ${ADDR_WIN:-1}"
	modprobe mhi
else
	echo "MHI driver: the phone's, with the QDU100 settings"
	modprobe mhi_pci_generic
fi
echo 0 > "$MHI/drivers_autoprobe"
lsmod | grep -q '^myeos_mhi_bridge ' || insmod "$KO" debug="${DEBUG:-0}" || { restore; exit 1; }
dmesg -C

if [ "${UNTRANSLATED:-0}" = 1 ]; then
	step "no translation of bus addresses for the modem"
	PORT=0001:00:00.0
	if [ ! -e "/sys/bus/pci/devices/$PORT/iommu_group" ]; then
		echo "the modem's PCIe port is not behind an IOMMU (test image made with --no-pcie-iommu)"
	else
		GROUP=$(basename "$(readlink "/sys/bus/pci/devices/$PORT/iommu_group")")
		TYPE=/sys/kernel/iommu_groups/$GROUP/type
		if [ "$(cat "$TYPE")" != identity ]; then
			# the type can only be changed while no driver has a
			# device of the group
			echo "$PORT" > /sys/bus/pci/drivers/pcieport/unbind
			echo identity > "$TYPE" || echo "the kernel refused"
			echo "$PORT" > /sys/bus/pci/drivers/pcieport/bind
		fi
		echo "IOMMU group $GROUP: $(cat "$TYPE")"
		[ "$(cat "$TYPE")" = identity ] || { restore; exit 1; }
	fi
fi

if [ "$1" = on ]; then
	step "modem onto the bus"
	python3 "$HERE/sdx50m-power.py" on
	SERVER_MODE=
else
	# What Android does to a modem that has crashed, or to make one hand
	# over its memory: tell it the phone has a fatal error, then restart
	# it without cutting its power. Its loader then offers the dump.
	step "restart the modem for a memory dump"
	status_lines
	python3 "$HERE/tlmm.py" set 102 0
	python3 "$HERE/sdx50m-power.py" dump
	SERVER_MODE=--memory-debug
fi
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

step "hand the modem to the MHI driver"
if [ "$1" = on ]; then
	python3 "$HERE/bhi-watch.py" "${WATCH:-150}" > "$OUT/bhi-watch.log" 2>&1 &
else
	# no register polling around a dump: the modem is about to leave the bus
	sleep 1 &
fi
WATCHER=$!
sleep 0.3
if [ -f "$MHIKO" ]; then
	insmod "$MHIKO" addr_win="${ADDR_WIN:-1}" || { kill $WATCHER; restore; exit 1; }
else
	INFO=$(grep " mhi_qcom_qdu100_info" /proc/kallsyms | cut -d" " -f1)
	[ -n "$INFO" ] || { echo "settings structure not found in kallsyms"; kill $WATCHER; restore; exit 1; }
	echo "17cb 0305 ffffffff ffffffff 0 0 $INFO" > "$DRV/new_id"
fi

appear "$MHI/devices/*_SAHARA" 150 > /dev/null
restore
bind SAHARA myeos_mhi_bridge
bind BL myeos_mhi_bridge
DEV=$(appear "/dev/mhi*_SAHARA" 20)
if [ -z "$DEV" ]; then
	echo "no Sahara channel appeared"
	kill $WATCHER 2>/dev/null
	cat "$OUT/bhi-watch.log"
	dmesg | cut -c1-200
	exit 1
fi
echo "Sahara channel: $DEV"

# The loader writes its log to the BL channel, if the settings have one
BL=$(ls /dev/mhi*_BL 2>/dev/null | head -1)
if [ -n "$BL" ] && [ "${BL_LOG:-1}" = 1 ]; then
	cat "$BL" > "$OUT/loader.log" 2>/dev/null &
	echo "loader log: $BL -> $OUT/loader.log"
fi

step "serve the modem"
# shellcheck disable=SC2086
python3 "$HERE/sahara-server.py" --firmware /tmp/modem_b/image/sdx50m --out "$OUT" \
	--log "$OUT/sahara.log" $SERVER_MODE ${SERVER_ARGS:-} "$DEV"
echo "server exit status: $?"

if [ "$1" = dump ]; then
	# Everything to disk, then take the modem off the bus and cut its power
	# before anything else looks at it.
	sync
	step "memory dump"
	ls -l "$OUT/dump" 2>/dev/null | awk 'NR>1 {print $5, $9}'
	if [ -s "$OUT/loader.log" ]; then
		echo "loader log, last lines:"
		tr -d '\r' < "$OUT/loader.log" | strings | tail -n "${BL_LINES:-12}"
	fi
	dmesg | cut -c1-220 > "$OUT/dmesg.log"
	sync
	detach
	python3 "$HERE/sdx50m-power.py" off
	python3 "$HERE/tlmm.py" set 102 0
	echo "modem powered off"
	exit 0
fi

step "afterwards"
sleep "${SETTLE:-15}"
kill $WATCHER 2>/dev/null
wait $WATCHER 2>/dev/null
# once the modem runs: loopback and EFS to the bridge, which leaves them
# alone until something opens them
bind LOOPBACK myeos_mhi_bridge
bind EFS myeos_mhi_bridge
echo "the modem's registers over time:"
cat "$OUT/bhi-watch.log"
step "kernel log"
dmesg | cut -c1-220 | tee "$OUT/dmesg.log" | tail -n "${DMESG_LINES:-80}"
step "state now"
echo "driver bound: $([ -e "$PCI/driver" ] && basename "$(readlink "$PCI/driver")" || echo none)"
echo "runtime power: $(cat "$PCI/power/runtime_status" 2>/dev/null)"
for d in "$MHI"/devices/*_*; do
	[ -e "$d" ] || continue
	echo "channel $(basename "$d"): $([ -e "$d/driver" ] && basename "$(readlink "$d/driver")" || echo "no driver")"
done
if [ -s "$OUT/loader.log" ]; then
	echo "loader log: $(wc -c < "$OUT/loader.log") bytes, last lines:"
	tr -d '\r' < "$OUT/loader.log" | strings | tail -n "${BL_LINES:-12}"
fi
python3 "$HERE/bhi-read.py"
status_lines
