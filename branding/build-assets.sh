#!/bin/bash
# Render the MyeOS logo and copy the results where the package and the README use them.
# Needs python3 with Pillow and the Ubuntu Sans font (apt: python3-pil fonts-ubuntu).
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
PKG="$HERE/../pmaports/main/myeos-branding"
T=$(mktemp -d)
python3 "$HERE/make-logo.py" "$T"
tar -C "$T" -czf "$PKG/myeos-plymouth-frames.tar.gz" --sort=name --mtime=@0 --owner=0 --group=0 plymouth
# System icon (About page): fixed colours so that it reads on light and dark
sed -e 's/stroke="currentColor" stroke-opacity="0.45"/stroke="#8a9099"/' \
    -e 's/stroke="currentColor"/stroke="#2ec27e"/' "$T/myeos-mark.svg" > "$PKG/myeos-logo.svg"
cp "$T/myeos-wallpaper.png" "$PKG/"
cp "$T/myeos-logo.svg" "$T/myeos-mark.svg" "$T/myeos-logo.png" "$T/myeos-mark.png" "$T/myeos-boot.gif" "$T/myeos-bootlogo.png" "$HERE/"
# MyeOS Android's boot and shutdown animations, from the same frames (needs ImageMagick and zip)
sh "$HERE/make-android-animation.sh" "$PKG/myeos-plymouth-frames.tar.gz" "$HERE/../tools/android/vendor-extra/media"
rm -rf "$T"
ls -la "$PKG" "$HERE"
