#!/bin/bash
# Build the firmware tree for firmware-oneplus-guacamoleg from partition dumps
# taken from YOUR OWN OnePlus 7 Pro 5G (modem_b, dsp_b, bluetooth_b, vendor_b).
#
# usage: extract-firmware.sh <partition-dump-dir> <output-dir>
#
# Needs: pil-squasher, qca-swiss-army-knife (ath10k-bdencoder/-fwencoder),
#        root (loop mounts). The output is proprietary: never commit it.
set -euo pipefail

SRC=${1:?partition dump dir}
OUT=${2:?output dir}
TOOLS=${TOOLS:-/root/nura}
SQUASH=$TOOLS/pil-squasher/pil-squasher
QSAK=$TOOLS/qca-swiss-army-knife/tools/scripts/ath10k
SLOT=${SLOT:-b}

FW=$OUT/usr/lib/firmware
QC=$FW/qcom/sm8150/oneplus/guacamoleg
ATH=$FW/ath10k/WCN3990/hw1.0/oneplus-guacamoleg
QCA=$FW/qca/oneplus-guacamoleg

MNT=$(mktemp -d)
cleanup() {
	for m in "$MNT"/*; do mountpoint -q "$m" && umount "$m"; done
	rm -rf "$MNT"
}
trap cleanup EXIT

# The duplicate-name note below is why modem_pr is copied with tar.
mount_ro() { mkdir -p "$MNT/$1"; mount -o "loop,ro${3:+,$3}" "$SRC/$2.img" "$MNT/$1"; }
mount_ro modem "modem_$SLOT"
mount_ro dsp "dsp_$SLOT"
mount_ro bt "bluetooth_$SLOT"
mount_ro vendor "vendor_$SLOT"
# persist is a live ext4 image whose journal was never replayed
mount_ro persist persist noload

rm -rf "$OUT"
mkdir -p "$QC" "$ATH" "$QCA"

squash() { # <src.mdt> <dst.mbn>
	"$SQUASH" "$2" "$1"
	echo "  squashed $(basename "$1") -> $(basename "$2") ($(stat -c %s "$2") bytes)"
}

echo "== Remote processors (modem partition)"
for p in adsp cdsp slpi modem venus; do
	squash "$MNT/modem/image/$p.mdt" "$QC/$p.mbn"
done
install -m644 "$MNT/modem/image/wlanmdsp.mbn" "$QC/"
install -m644 "$MNT"/modem/image/*.jsn "$QC/"
# Carrier configuration (MCFG) served to the modem over TFTP. The OEM FAT
# image contains duplicate directory names (Android sees them too), so copy
# with tar, which merges them instead of failing.
tar -C "$MNT/modem/image" -cf - modem_pr | tar -C "$QC" -xf -
chmod -R u=rwX,go=rX "$QC/modem_pr"

echo "== GPU zap shader and IPA (vendor partition)"
squash "$MNT/vendor/firmware/a640_zap.mdt" "$QC/a640_zap.mbn"
squash "$MNT/vendor/firmware/ipa_fws.mdt" "$QC/ipa_fws.mbn"

echo "== Wi-Fi board data and host firmware features"
# This phone's WLAN firmware loads bdwlan.e0e (Android dmesg: cnss-daemon).
install -m644 "$MNT/modem/image/bdwlan.e0e" "$ATH/board.bin"
# ath10k tries "...,qmi-chip-id=<id>,variant=<v>", then without the variant,
# then "bus=snoc,qmi-board-id=e0e"; the last one matches any chip revision.
# board.bin (API 1) above is the final fallback.
tmp=$(mktemp -d)
cp "$MNT/modem/image/bdwlan.e0e" "$tmp/bdwlan.e0e"
cat > "$tmp/board-2.json" <<-EOF
[{"names": ["bus=snoc,qmi-board-id=ff,qmi-chip-id=30224,variant=oneplus_guacamoleg"], "data": "bdwlan.e0e"}]
EOF
(cd "$tmp" && python3 -I "$QSAK/ath10k-bdencoder" -c board-2.json -o board-2.bin >/dev/null)
install -m644 "$tmp/board-2.bin" "$ATH/board-2.bin"
rm -rf "$tmp"
# SM8150 WLAN firmware needs single-chan-info-per-channel; linux-firmware's
# firmware-5.bin (crc32 b3d4b790) lacks it and makes the firmware crash.
(cd "$ATH" && python3 -I "$QSAK/ath10k-fwencoder" --create \
	--features=wowlan,mgmt-tx-by-ref,non-bmi,single-chan-info-per-channel \
	--set-wmi-op-version=tlv --set-htt-op-version=tlv \
	--set-fw-api=5 -o firmware-5.bin >/dev/null)

echo "== Bluetooth (bluetooth partition, board id 0x00 -> default NVM)"
install -m644 "$MNT/bt/image/crbtfw21.tlv" "$MNT/bt/image/crnv21.bin" "$QCA/"

# hexagonrpcd layout: <dir>/{dsp,sensors/{config,registry,sns_reg.conf},socinfo,acdb}
HEX=$OUT/usr/share/qcom/sm8150/oneplus/guacamoleg
echo "== Sensor configs (vendor) and per-device sensor registry (persist)"
mkdir -p "$HEX/sensors"
cp -r "$MNT/vendor/etc/sensors/." "$HEX/sensors/"
# hexagonrpcd serves <dir>/sensors/sns_reg.conf as /vendor/etc/sensors/sns_reg_config
# and <dir>/sensors/registry as /mnt/vendor/persist/sensors/registry/registry.
mv "$HEX/sensors/sns_reg_config" "$HEX/sensors/sns_reg.conf"
mkdir -p "$HEX/sensors/registry"
cp -r "$MNT/persist/sensors/registry/registry/." "$HEX/sensors/registry/"
# The SLPI reads these through hexagonrpcd instead of /sys/devices/soc0 to pick
# its sensor configs (downstream board-id 0x1010008 0x1: MTP v1.1, subtype 1).
mkdir -p "$HEX/socinfo"
echo MTP > "$HEX/socinfo/hw_platform"
echo 339 > "$HEX/socinfo/soc_id"
echo > "$HEX/socinfo/platform_subtype"
echo 1 > "$HEX/socinfo/platform_subtype_id"
echo 65792 > "$HEX/socinfo/platform_version"
echo 2.0 > "$HEX/socinfo/revision"
echo "== DSP userspace libraries (dsp partition, for fastrpc/hexagonrpcd)"
mkdir -p "$HEX/dsp"
cp -r "$MNT/dsp/adsp" "$MNT/dsp/cdsp" "$MNT/dsp/sdsp" "$HEX/dsp/"
echo "== Speaker amp container and haptics waveforms (vendor)"
install -Dm644 "$MNT/vendor/firmware/tfa98xx.cnt" "$QC/tfa98xx.cnt"
install -m644 "$MNT"/vendor/firmware/aw8697_*.bin "$MNT"/vendor/firmware/awinic_*.bin "$QC/"
echo "== Audio calibration (vendor)"
if [ -d "$MNT/vendor/etc/acdbdata" ]; then
	cp -r "$MNT/vendor/etc/acdbdata" "$HEX/acdb"
fi

chmod -R u=rwX,go=rX "$OUT"
echo "== Done: $(find "$OUT" -type f | wc -l) files, $(du -sh "$OUT" | cut -f1)"
