#!/bin/bash
# Builds MyeOS Android for the OnePlus 7 Pro 5G (lineage_guacamoleg, userdebug) in a synced lineage-24.0 tree.
# Run as the build user (build-server-setup.sh build starts it after the sync). Usage: build.sh [tree] [image dir]
#   1. guacamoleg's patches to the kernel and sm8150-common's vendor modules (skipped where already applied)
#   2. vendor/oneplus/guacamoleg from the phone's own slot B images (radio-from-backup.sh), if not made yet
#   3. breakfast guacamoleg && m bacon
set -eo pipefail
TOP=${1:-$HOME/lineage}
IMG=${2:-$HOME/stock-b}
JOBS=${JOBS:-8}
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$TOP"
echo "== $(date -u +%FT%TZ) build in $TOP"

for dir in "$TOP"/device/oneplus/guacamoleg/patches/*/; do   # absolute: git -C changes directory
    proj=$(basename "$dir"); p="$TOP/${proj//_//}"
    authors=$(git -C "$p" log --format=%an -30)
    if grep -qx guacamoleg <<<"$authors"; then
        echo "patches already in $proj"
    elif git -C "$p" -c user.name=guacamoleg -c user.email=guacamoleg@localhost am -q "$dir"*.patch; then
        echo "applied $proj"
    else
        git -C "$p" am --abort || true; echo "FAILED to apply $proj" >&2; exit 1
    fi
done

[ -s vendor/oneplus/guacamoleg/guacamoleg-vendor.mk ] || "$HERE/radio-from-backup.sh" "$IMG" "$TOP" b

# envsetup and breakfast are not written for set -e
set +e
source build/envsetup.sh
breakfast guacamoleg; rc=$?
set -e
[ "$rc" = 0 ] || { echo "breakfast failed ($rc)" >&2; exit 1; }
start=$(date +%s)
m bacon -j"$JOBS"
echo "== $(date -u +%FT%TZ) built in $(( ($(date +%s) - start) / 60 )) min"
ls -l out/target/product/guacamoleg/lineage-*.zip
