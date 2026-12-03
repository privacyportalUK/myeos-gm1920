#!/bin/sh
# MyeOS Android's boot and shutdown animations, made from MyeOS's own Plymouth frames, so that both systems
# start and stop with the same picture:
#
#   make-android-animation.sh FRAMES.tar.gz OUTDIR
#
# FRAMES.tar.gz is pmaports/main/myeos-branding/myeos-plymouth-frames.tar.gz (made by build-assets.sh:
# intro-0..49 and loop-0..199, 560 x 560 with alpha, and word.png, 520 x 120 on black). Writes
# OUTDIR/bootanimation.zip and OUTDIR/shutdownanimation.zip. Needs ImageMagick 6 (convert) and zip.
#
# Each Android frame is what myeos.script puts on the screen, cut to 560 x 700 around the screen's centre
# (Android centres the frame on the 1440 x 3120 screen, at its own size, as Plymouth does): the mark 60 px
# above the centre (top at 10), the name under it (top at 580, 20 in from the left), on black. The name fades
# in over the second half of the intro, as in the script. 50 frames a second, as Plymouth's refresh.
#
#   boot      the intro once, to the end, then the loop until Android has started, fading out over half a
#             second when it has
#   shutdown  the loop (Android starts the boot one when a restart begins, and init starts this one when
#             the system goes down: the rings keep turning)
set -eu
FRAMES=$1
OUT=$2
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
tar -C "$T" -xzf "$FRAMES"
P=$T/plymouth
LOOPS=$(ls "$P" | grep -c '^loop-[0-9]*\.png$')
[ -f "$P/intro-49.png" ] && [ -f "$P/loop-$((LOOPS - 1)).png" ] && [ -f "$P/word.png" ] || { echo "not the Plymouth frames"; exit 1; }

frame() { # MARK WORD_OPACITY OUT
	convert -size 560x700 xc:black \
		"$1" -geometry +0+10 -composite \
		\( "$P/word.png" -evaluate multiply "$2" \) -geometry +20+580 -composite \
		-strip -define png:color-type=2 "$3"
}

mkdir -p "$T/boot/part0" "$T/boot/part1" "$T/shutdown/part0"
i=0
while [ "$i" -lt 50 ]; do
	a=$(awk -v t="$i" 'BEGIN { o = (t - 25) / 25; if (o < 0) o = 0; if (o > 1) o = 1; printf "%.4f", o }')
	frame "$P/intro-$i.png" "$a" "$T/boot/part0/$(printf %03d "$i").png"
	i=$((i + 1))
done
i=0
while [ "$i" -lt "$LOOPS" ]; do
	frame "$P/loop-$i.png" 1 "$T/boot/part1/$(printf %03d "$i").png"
	i=$((i + 1))
done
cp "$T"/boot/part1/*.png "$T/shutdown/part0/"

printf '560 700 50\nc 1 0 part0 #000000\nf 0 0 part1 25 #000000\n' > "$T/boot/desc.txt"
printf '560 700 50\np 0 0 part0 #000000\n' > "$T/shutdown/desc.txt"

# stored, not compressed (Android maps the frames straight from the archive), in order, with fixed times
for a in boot shutdown; do
	rm -f "$OUT/${a}animation.zip"
	(cd "$T/$a" && find . -type f -exec touch -d @0 {} + &&
		{ echo desc.txt; find part* -type f | sort; } | zip -q -0 -X "$OUT/${a}animation.zip" -@)
done
ls -l "$OUT"/*.zip
