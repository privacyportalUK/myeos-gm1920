#!/bin/sh
# Builds the image for boot_a from the phone's /boot/boot.img, as mkinitfs made it. boot_a is not
# /boot/boot.img: it carries the 5G modem's device tree changes (docs/5G.md, stage 5, twelfth step) and,
# since 4 December 2026, the kernel without its start-up wait for the 5G modem's PCIe link
# (docs/MYEOS-ANDROID.md, "How long a switch takes"). Start the result once with fastboot boot before
# writing it to boot_a.
#
#   scp myeos:/boot/boot.img .
#   tools/5g/boot-a-image.sh boot.img boot_a.img
set -e
[ $# -eq 2 ] || { echo "usage: $0 boot.img boot_a.img" >&2; exit 2; }
exec python3 "$(dirname "$0")/pcie1-test-image.py" --uc-stream --mhi-region --modem-sid --no-link-wait \
	--release "$1" "$2"
