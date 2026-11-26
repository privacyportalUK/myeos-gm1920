#!/bin/bash
# Turn the out-of-tree kernel build and the extracted firmware into the source
# tarballs the local APKBUILDs expect, and sync this repo's aports into the
# pmaports checkout used by pmbootstrap.
#
# usage: package-artifacts.sh [kernel|firmware|aports|all]
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
K=${K:-/root/nura/linux-sm8150}
O=${O:-/root/nura/kbuild}
FWOUT=${FWOUT:-/root/nura/firmware-out}
PMAPORTS=${PMAPORTS:-/root/nura/pmaports}
DEV=$PMAPORTS/device/testing
what=${1:-all}

sync_aports() {
	for p in device-oneplus-guacamoleg firmware-oneplus-guacamoleg linux-oneplus-guacamoleg; do
		mkdir -p "$DEV/$p"
		# keep generated tarballs, refresh everything else
		find "$REPO/pmaports/device/testing/$p" -maxdepth 1 -type f -exec install -m644 {} "$DEV/$p/" \;
		sed -i 's/\r$//' "$DEV/$p"/*[!z]
	done
	echo "synced aports into $DEV"
}

package_kernel() {
	local krel stage
	krel=$(make -s -C "$K" O="$O" ARCH=arm64 LLVM=1 kernelrelease)
	stage=$(mktemp -d)/linux-oneplus-guacamoleg
	mkdir -p "$stage/boot/dtbs/qcom" "$stage/usr/share/kernel/oneplus-guacamoleg"
	install -m644 "$O/arch/arm64/boot/Image.gz" "$stage/boot/vmlinuz"
	install -m644 "$O"/arch/arm64/boot/dts/qcom/sm8150-oneplus-guacamole*.dtb "$stage/boot/dtbs/qcom/"
	make -s -C "$K" O="$O" ARCH=arm64 LLVM=1 INSTALL_MOD_PATH="$stage/usr" INSTALL_MOD_STRIP=1 modules_install
	rm -f "$stage/usr/lib/modules/$krel/build"
	echo "$krel" > "$stage/usr/share/kernel/oneplus-guacamoleg/kernel.release"
	tar -C "$(dirname "$stage")" -czf "$DEV/linux-oneplus-guacamoleg/linux-oneplus-guacamoleg-7.4_rc1.tar.gz" linux-oneplus-guacamoleg
	rm -rf "$(dirname "$stage")"
	echo "kernel $krel -> $DEV/linux-oneplus-guacamoleg/"
}

package_firmware() {
	local stage
	stage=$(mktemp -d)/firmware-oneplus-guacamoleg-1
	mkdir -p "$stage"
	cp -a "$FWOUT/usr" "$stage/"
	tar -C "$(dirname "$stage")" -czf "$DEV/firmware-oneplus-guacamoleg/firmware-oneplus-guacamoleg-1.tar.gz" firmware-oneplus-guacamoleg-1
	rm -rf "$(dirname "$stage")"
	echo "firmware -> $DEV/firmware-oneplus-guacamoleg/"
}

case "$what" in
	aports) sync_aports ;;
	kernel) sync_aports; package_kernel ;;
	firmware) sync_aports; package_firmware ;;
	all) sync_aports; package_kernel; package_firmware ;;
esac
