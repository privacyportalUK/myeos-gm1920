#!/bin/sh
# Stage 2 of docs/5G.md, on a pcie1 test image, as root on the phone:
#
#   mhi-probe.sh on    bring the SDX50M onto PCIe, then have the kernel's MHI
#                      driver send it its first loader (sbl1)
#   mhi-probe.sh off   unbind the driver, power the modem down
#
# The MHI PCI driver has no entry for the SDX50M (17cb:0305). It is bound here
# with the SDX55's settings instead: PCI "new_id" accepts a device ID together
# with the address of a settings structure the driver already has, and that
# address is in /proc/kallsyms. The SDX55 settings ask for the firmware file
# qcom/sdx55m/sbl1.mbn, so the SDX50M's own sbl1.mbn is offered under that
# name from a temporary firmware directory. Nothing is written to flash.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
PCI=/sys/bus/pci/devices/0001:01:00.0
DRV=/sys/bus/pci/drivers/mhi-pci-generic
FWPATH=/sys/module/firmware_class/parameters/path
step() { echo; echo "### $*"; }

if [ "${1:-}" = off ]; then
	[ -e "$PCI/driver" ] && echo 0001:01:00.0 > "$DRV/unbind"
	echo "17cb 0305" > "$DRV/remove_id" 2>/dev/null
	python3 "$HERE/sdx50m-power.py" off
	python3 "$HERE/tlmm.py" set 102 0
	exit 0
fi

step "first loader from the modem partition"
mkdir -p /tmp/modem_b /tmp/fw/qcom/sdx55m
mount -o ro /dev/disk/by-partlabel/modem_b /tmp/modem_b
cp /tmp/modem_b/image/sdx50m/sbl1.mbn /tmp/fw/qcom/sdx55m/sbl1.mbn
umount /tmp/modem_b
OLDPATH=$(cat "$FWPATH")
printf %s /tmp/fw > "$FWPATH"

step "modem onto the bus"
modprobe mhi_pci_generic
python3 "$HERE/sdx50m-power.py" on
python3 "$HERE/tlmm.py" set 102 1
sleep 1
echo 1 > /sys/bus/pci/rescan
sleep 1
if [ ! -e "$PCI" ]; then
	echo "the modem did not appear on PCIe"
	printf %s "$OLDPATH" > "$FWPATH"
	exit 1
fi
python3 "$HERE/bhi-read.py"

step "bind the MHI driver with the SDX55 settings"
INFO=$(grep " mhi_qcom_sdx55_info" /proc/kallsyms | cut -d" " -f1)
[ -n "$INFO" ] || { echo "settings structure not found in kallsyms"; printf %s "$OLDPATH" > "$FWPATH"; exit 1; }
dmesg -C
python3 "$HERE/bhi-watch.py" 25 > /tmp/bhi-watch.log 2>&1 &
sleep 0.3
echo "17cb 0305 ffffffff ffffffff 0 0 $INFO" > "$DRV/new_id"
wait

step "what the modem's registers did"
cat /tmp/bhi-watch.log
step "kernel log"
dmesg | cut -c1-200
step "state now"
echo "driver bound: $([ -e "$PCI/driver" ] && basename "$(readlink "$PCI/driver")" || echo none)"
python3 "$HERE/bhi-read.py"
python3 "$HERE/tlmm.py" read 142 53
printf %s "$OLDPATH" > "$FWPATH"
