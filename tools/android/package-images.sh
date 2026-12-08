#!/bin/bash
# Packs a finished build's images for the phone, as tools/slot/install-android.sh takes them.
# Run on the build server as the build user, after build.sh (m bacon):
#
#   package-images.sh NAME [TREE] [OUT]      NAME: the package's name, such as 20261208
#
# Makes OUT/NAME/ and OUT/myeos-android-NAME.tar.zst (TREE: ~/lineage, OUT: ~/myeos-android-images):
#   boot.img dtbo.img vbmeta.img   as the build made them
#   system.img vendor.img          unsparsed, as they go onto their partitions
#   firmware/                      the 16 firmware images of the build's target files (the phone's own)
#   SHA256SUMS                     of all of them
# Before the sums are written, avbtool checks every image against vbmeta's signed descriptors.
# The package goes to the computer and from there to the phone over USB (docs/MYEOS-ANDROID.md,
# "Installing MyeOS Android"); it holds OnePlus's firmware, so it goes in no repository.
set -euo pipefail
NAME=${1:?usage: package-images.sh NAME [TREE] [OUT]}
TOP=${2:-$HOME/lineage}
OUT=${3:-$HOME/myeos-android-images}
T=$TOP/out/target/product/guacamoleg/obj/PACKAGING/target_files_intermediates/lineage_guacamoleg-target_files
BIN=$TOP/out/host/linux-x86/bin
D=$OUT/$NAME

[ -d "$T/IMAGES" ] && [ -d "$T/RADIO" ] || { echo "no target files in $T: build first" >&2; exit 1; }
[ ! -e "$D" ] && [ ! -e "$OUT/myeos-android-$NAME.tar.zst" ] || { echo "$NAME is taken in $OUT" >&2; exit 1; }
mkdir -p "$D/firmware"
cd "$OUT"    # wherever it was started from may not be readable by the build user
cp "$T"/IMAGES/boot.img "$T"/IMAGES/dtbo.img "$T"/IMAGES/vbmeta.img "$D/"
for i in system vendor; do
    if [ "$(head -c 4 "$T/IMAGES/$i.img" | xxd -p)" = 3aff26ed ]; then
        "$BIN/simg2img" "$T/IMAGES/$i.img" "$D/$i.img"
    else
        cp "$T/IMAGES/$i.img" "$D/"
    fi
done
cp "$T"/RADIO/*.img "$D/firmware/"
set -- "$D"/firmware/*.img
[ $# = 16 ] || { echo "$# firmware images, not 16" >&2; exit 1; }

(cd "$D" && "$BIN/avbtool" verify_image --image vbmeta.img)
(cd "$D" && sha256sum boot.img dtbo.img system.img vbmeta.img vendor.img firmware/*.img > SHA256SUMS)
tar -C "$OUT" -I 'zstd -T0 -6' -cf "$OUT/myeos-android-$NAME.tar.zst" "$NAME"
ls -l "$OUT/myeos-android-$NAME.tar.zst"
