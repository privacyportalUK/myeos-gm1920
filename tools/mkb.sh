#!/bin/bash
# testboot.sh <name> [snippet.dtsi]
# Build a test DTB = sm8150-oneplus-guacamoleg.dts (+ optional snippet appended),
# then a header-v2 boot.img (export kernel+initramfs) with a verbose cmdline
# and the initramfs debug shell, written to out/boot-<name>.img.
# BASE_DTS can point at another dts (e.g. upstream guacamole) instead.
set -euo pipefail
NAME=$1
SNIP=${2:-}
K=/root/nura/linux-sm8150
QC=$K/arch/arm64/boot/dts/qcom
E=/tmp/postmarketOS-export
OUT="/mnt/c/Users/Privacy Portal/OnePlus 7 Pro 5G GNOME/out"
BASE_DTS=${BASE_DTS:-$QC/sm8150-oneplus-guacamoleg.dts}
W=$(mktemp -d)

{ echo "#include \"$BASE_DTS\""; [ -n "$SNIP" ] && cat "$SNIP"; } > "$W/test.dts"
cpp -nostdinc -undef -D__DTS__ -x assembler-with-cpp \
	-I "$QC" -I "$K/include" -I "$K/scripts/dtc/include-prefixes" \
	"$W/test.dts" -o "$W/test.pp.dts"
dtc -q -I dts -O dtb -@ -o "$W/test.dtb" "$W/test.pp.dts"

CMD=$(python3 -c 'd=open("/tmp/postmarketOS-export/boot.img","rb").read(4096); print(d[64:576].rstrip(b"\0").decode())')

CMD="$CMD ${EXTRA_CMDLINE:-}"

mkbootimg --header_version 2 --pagesize 4096 --base 0x0 \
	--kernel_offset 0x8000 --ramdisk_offset 0x1000000 --second_offset 0x0 \
	--tags_offset 0x100 --dtb_offset 0x1f00000 \
	--cmdline "$CMD" --kernel "${KIMG:-$E/vmlinuz}" --ramdisk "$E/initramfs" \
	--dtb "$W/test.dtb" -o "$OUT/boot-$NAME.img"
echo "built out/boot-$NAME.img (dtb $(stat -c %s "$W/test.dtb") bytes)"
rm -rf "$W"
