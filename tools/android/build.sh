#!/bin/bash
# Builds MyeOS Android for the OnePlus 7 Pro 5G (lineage_guacamoleg, userdebug) in a synced lineage-24.0 tree.
# Run as the build user (build-server-setup.sh build starts it after the sync). Usage: build.sh [tree] [image dir]
#   1. guacamoleg's patches to the kernel and sm8150-common's vendor modules (skipped where already applied)
#   2. MyeOS's patches (patches/<project path, / written +>/*.patch): slot A, MyeOS Linux, is never written
#      or made active from Android; the device tree includes vendor/extra/BoardConfigExtra.mk
#   3. vendor/extra from vendor-extra/: myeos-slot for the vendor partition, the MyeOS app (switch and ghost
#      tiles, in place of the Updater) and its overlays and SELinux policy
#   4. vendor/oneplus/guacamoleg from the phone's own slot B images (radio-from-backup.sh), if not made yet;
#      the SAR sensor's settings in the 4G model's vendor files made the GM1920's (sar-config.py)
#   5. breakfast guacamoleg && m bacon (or the modules named in MODULES, for a quicker check)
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

# MyeOS's own patches; a project with a MyeOS commit among its last 30 counts as patched. (The authors are
# read into a variable first: with pipefail, `git log | grep -q` failed when grep quit before git had written
# everything, as in the kernel's repository on 7 December 2026, and the patches were applied a second time.)
for dir in "$HERE"/patches/*/; do
    proj=$(basename "$dir"); proj=${proj//+//}; p="$TOP/$proj"
    authors=$(git -C "$p" log --format=%an -30)
    if grep -qx MyeOS <<<"$authors"; then
        echo "MyeOS patches already in $proj"
    elif git -C "$p" -c user.name=MyeOS -c user.email=privacyportal@mail.com am -q "$dir"*.patch; then
        echo "applied MyeOS patches to $proj"
    else
        git -C "$p" am --abort || true; echo "FAILED to apply MyeOS patches to $proj" >&2; exit 1
    fi
done

# vendor/extra (LineageOS inherits vendor/extra/product.mk). myeos-slot's source is a link in the repository
# (pmaports/main/myeos-slot); copying tools/android with scp -r puts the real files here.
[ -f "$HERE/vendor-extra/myeos-slot/main.rs" ] && [ ! -L "$HERE/vendor-extra/myeos-slot/main.rs" ] ||
    { echo "vendor-extra/myeos-slot/main.rs is missing or a link: copy tools/android with scp -r" >&2; exit 1; }
rsync -a --delete "$HERE/vendor-extra/" "$TOP/vendor/extra/"

[ -s vendor/oneplus/guacamoleg/guacamoleg-vendor.mk ] || "$HERE/radio-from-backup.sh" "$IMG" "$TOP" b
# The GM1920's SAR sensor settings in place of the 4G model's reference ones (sar-config.py says why)
python3 "$HERE/sar-config.py" "$TOP/vendor/oneplus/guacamole/proprietary/vendor/etc/sensors/config"

# envsetup and breakfast are not written for set -e
set +e
source build/envsetup.sh
breakfast guacamoleg; rc=$?
set -e
[ "$rc" = 0 ] || { echo "breakfast failed ($rc)" >&2; exit 1; }
start=$(date +%s)
if [ -n "${MODULES:-}" ]; then
    # shellcheck disable=SC2086
    m $MODULES -j"$JOBS"
    echo "== $(date -u +%FT%TZ) built $MODULES in $(( ($(date +%s) - start) / 60 )) min"
    exit 0
fi
m bacon -j"$JOBS"
echo "== $(date -u +%FT%TZ) built in $(( ($(date +%s) - start) / 60 )) min"
ls -l out/target/product/guacamoleg/lineage-*.zip
