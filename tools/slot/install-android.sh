#!/bin/sh
# Installs or updates MyeOS Android on slot B, from MyeOS Linux on slot A. As root, on the phone:
#
#   sh install-android.sh DIR 2>&1                     first install: the checks and the plan; writes nothing
#   sh install-android.sh DIR --write 2>&1             first install: writes slot B, then marks it bootable
#   sh install-android.sh DIR --update 2>&1            update, keeping Android's data: the checks and the plan
#   sh install-android.sh DIR --update --write 2>&1    update: writes slot B, keeping metadata and userdata
#
# DIR holds the images from the build (boot, dtbo, vbmeta, and system and vendor unsparsed; the firmware in
# firmware/) and SHA256SUMS. See docs/MYEOS-ANDROID.md, "Installing MyeOS Android". It stops unless:
#   MyeOS runs on slot A and slot A is the active slot;
#   first install: slot B is still marked unbootable (nothing installed: the end of a run marks it bootable,
#   so a run that stopped part way can be run again) and userdata is still empty (zeros: Android has never
#   started; once it has, its data is only readable with the keys in metadata, which a first install zeroes);
#   every image matches its sum, has exactly one partition of its name with _b, fits it, and the partition
#   is not in use.
# Then, in this order, stopping at the first failure:
#   update     slot B is marked unbootable first, so a half-written slot B can never start (a run that stopped
#              is run again with --update)
#   firmware   each image is compared with slot B's copy. The same is skipped. A different one is written,
#              except for the pairs slot A loads from slot B (stay_on_b in slot.conf): changing those would
#              change what MyeOS starts with, so it stops instead
#   boot, dtbo, vbmeta, system, vendor   written to their _b partitions and read back
#   metadata   first install only (shared; Android keeps its userdata keys there, and it still holds an
#              earlier Android's): saved to DIR/metadata-before.img, then zeroed; Android formats it, and
#              userdata, at its first start. An update leaves both as they are
#   myeos-slot bootable b
# Nothing named _a is ever written, nor userdata. Slot A stays the active slot: the switch is the tile's, or
# myeos-slot switch b.
set -u
DIR=${1:-}
WRITE=0
UPDATE=0
[ $# -ge 1 ] && shift
for a in "$@"; do
	case "$a" in
	--write) WRITE=1 ;;
	--update) UPDATE=1 ;;
	*) DIR="" ;;
	esac
done
SLOT=${SLOT:-/usr/sbin/myeos-slot}
CONF=${CONF:-/etc/myeos/slot.conf}

# (on stderr: part() runs inside $(...))
stop() { echo "STOPPED: $*" >&2; exit 1; }
[ -n "$DIR" ] && [ -d "$DIR" ] || { echo "usage: sh install-android.sh DIR [--update] [--write]"; exit 2; }
[ "$(id -u)" = 0 ] || stop "run as root"
DIR=$(cd "$DIR" && pwd)

# The block device of the one partition with this GPT name (stops on none, or on more than one)
part() {
	m=$(grep -lx "PARTNAME=$1" /sys/class/block/*/uevent 2>/dev/null)
	c=$(printf '%s' "$m" | grep -c .)
	[ "$c" = 1 ] || stop "partition $1: $c found, need exactly one"
	echo "/dev/$(basename "$(dirname "$m")")"
}
psize() { echo $(( $(cat "/sys/class/block/$(basename "$1")/size") * 512 )); }
fsize() { stat -c %s "$1"; }
inuse() {
	[ -n "$(ls "/sys/class/block/$(basename "$1")/holders" 2>/dev/null)" ] || grep -q "^$1 " /proc/mounts ||
		grep -q "^$1 " /proc/swaps
}
# sha256 of the first N bytes of a device, read past the page cache
devsum() { blockdev --flushbufs "$1"; head -c "$2" "$1" | sha256sum | cut -d' ' -f1; }
want() { grep "  $1\$" "$DIR/SHA256SUMS" | cut -d' ' -f1; }
# (read in full first: myeos-slot stops with an error if grep -q closes the pipe early)
b_unbootable() { st=$("$SLOT" status) || stop "myeos-slot status"; printf '%s\n' "$st" | grep -q '^boot_b: .*UNBOOTABLE'; }

echo "== checks"
tr ' ' '\n' < /proc/cmdline | grep -qx 'androidboot.slot_suffix=_a' || stop "MyeOS is not running on slot A"
st=$("$SLOT" status) || stop "myeos-slot status"
printf '%s\n' "$st" | grep -qx 'active slot (boot entries): a' || stop "slot A is not the active slot; refusing"
UD=$(part userdata) || exit 1
blockdev --flushbufs "$UD"
if [ "$(head -c 1048576 "$UD" | tr -d '\000' | wc -c)" = 0 ]; then UD_EMPTY=1; else UD_EMPTY=0; fi
if [ "$UPDATE" = 0 ]; then
	b_unbootable || stop "slot B is not marked unbootable: something is installed there already (to update it, \
keeping its data: --update); refusing"
	[ "$UD_EMPTY" = 1 ] || stop "userdata ($UD) holds data: Android has started on slot B. A first install \
zeroes metadata, which holds the keys to it; to keep it: --update. Refusing"
	echo "running slot A, active slot A; slot B marked unbootable (nothing installed); userdata empty"
else
	if b_unbootable; then B_MARKED=1; else B_MARKED=0; fi
	# marked unbootable with nothing ever started: the state before a first install (metadata may still hold
	# an earlier Android's keys, which only a first install clears)
	[ "$B_MARKED" = 1 ] && [ "$UD_EMPTY" = 1 ] && stop "slot B is marked unbootable and userdata is empty: \
nothing has started there, so this is a first install (without --update)"
	echo "running slot A, active slot A; update: metadata and userdata are kept"
	[ "$B_MARKED" = 1 ] && echo "  slot B is marked unbootable already (a run that stopped, or a first install)" ||
		echo "  slot B is bootable: it is marked unbootable before anything is written"
	[ "$UD_EMPTY" = 1 ] && echo "  (userdata is still empty: Android has not started on slot B yet)"
fi
[ -f "$DIR/SHA256SUMS" ] || stop "no SHA256SUMS in $DIR"
for f in boot dtbo vbmeta system vendor; do
	[ -f "$DIR/$f.img" ] || stop "no $f.img"
done
echo "checking the sums (a minute)"
(cd "$DIR" && sha256sum -c SHA256SUMS > /tmp/install-android.sums 2>&1) ||
	{ grep -v ': OK$' /tmp/install-android.sums; stop "images do not match SHA256SUMS"; }
echo "all $(grep -c ': OK$' /tmp/install-android.sums) images match their sums"
STAY=$(sed -n 's/#.*//; s/^[[:space:]]*stay_on_b[[:space:]]*=//p' "$CONF")
[ -n "$STAY" ] || stop "no stay_on_b in $CONF"

# What would be written: "name|image|device"
PLAN=""
for f in "$DIR"/firmware/*.img; do
	n=$(basename "$f" .img)
	d=$(part "${n}_b") || exit 1
	s=$(fsize "$f")
	[ "$s" -le "$(psize "$d")" ] || stop "${n}: $s bytes, ${n}_b is $(psize "$d")"
	if [ "$(devsum "$d" "$s")" = "$(want "firmware/$n.img")" ]; then
		echo "  ${n}_b ($d): the same as the image, skipped"
		continue
	fi
	# LOGO_b holds MyeOS's boot logo in place of OnePlus's (tools/logo/oneplus-logo.py); the build's is OnePlus's
	if [ "$n" = LOGO ]; then
		echo "  ${n}_b ($d): MyeOS's boot logo, not the image's: kept"
		continue
	fi
	for k in $STAY; do
		[ "$k" = "$n" ] && stop "${n}_b differs from the image, and slot A loads ${n} from slot B: not writing it"
	done
	inuse "$d" && stop "${n}_b ($d) is in use"
	echo "  ${n}_b ($d): differs, will be written ($s bytes)"
	PLAN="$PLAN $n|$f|$d"
done
for n in boot dtbo vbmeta system vendor; do
	f="$DIR/$n.img"
	d=$(part "${n}_b") || exit 1
	s=$(fsize "$f")
	[ "$s" -le "$(psize "$d")" ] || stop "${n}: $s bytes, ${n}_b is $(psize "$d")"
	inuse "$d" && stop "${n}_b ($d) is in use"
	echo "  ${n}_b ($d): will be written ($s of $(psize "$d") bytes)"
	PLAN="$PLAN $n|$f|$d"
done
if [ "$UPDATE" = 0 ]; then
	MD=$(part metadata) || exit 1
	inuse "$MD" && stop "metadata ($MD) is in use"
	echo "  metadata ($MD, $(psize "$MD") bytes): will be saved to $DIR/metadata-before.img, then zeroed"
else
	echo "  metadata and userdata ($UD): kept as they are"
fi
for x in $PLAN; do
	case "${x%%|*}" in *_a) stop "refusing a slot A partition: $x" ;; esac
done

if [ "$WRITE" = 0 ]; then
	echo "checks passed; nothing written (add --write)"
	exit 0
fi

if [ "$UPDATE" = 1 ] && [ "$B_MARKED" = 0 ]; then
	echo "== slot B unbootable while it is written"
	"$SLOT" unbootable b || stop "myeos-slot unbootable b"
	b_unbootable || stop "slot B is not marked unbootable after myeos-slot unbootable b"
	echo "  marked"
fi

echo "== writing slot B"
for x in $PLAN; do
	n=${x%%|*}; r=${x#*|}; f=${r%%|*}; d=${r#*|}
	s=$(fsize "$f")
	t0=$(date +%s)
	dd if="$f" of="$d" bs=4M conv=fsync status=none || stop "writing ${n}_b"
	got=$(devsum "$d" "$s")
	[ "$got" = "$(want "${f#"$DIR"/}")" ] || stop "${n}_b reads back differently"
	echo "  ${n}_b: written and read back ($s bytes, $(( $(date +%s) - t0 )) s)"
done

if [ "$UPDATE" = 0 ]; then
	echo "== metadata"
	ms=$(psize "$MD")
	if [ -s "$DIR/metadata-before.img" ]; then
		# a run that stopped after this point: its copy is the one from before, keep it
		echo "  kept the copy saved by an earlier run: $DIR/metadata-before.img"
	else
		dd if="$MD" of="$DIR/metadata-before.img" bs=1M status=none || stop "saving metadata"
		blockdev --flushbufs "$MD"
		[ "$(head -c "$ms" "$MD" | sha256sum | cut -d' ' -f1)" = "$(sha256sum < "$DIR/metadata-before.img" | cut -d' ' -f1)" ] ||
			stop "the saved metadata differs from the partition"
		sha256sum "$DIR/metadata-before.img" > "$DIR/metadata-before.img.sha256"
		echo "  saved ($ms bytes): $DIR/metadata-before.img"
	fi
	dd if=/dev/zero of="$MD" bs=1M count=$(( ms / 1048576 )) conv=fsync status=none || stop "zeroing metadata"
	blockdev --flushbufs "$MD"
	[ "$(head -c "$ms" "$MD" | tr -d '\000' | wc -c)" = 0 ] || stop "metadata is not all zeros"
	echo "  zeroed"
fi

echo "== slot B bootable"
"$SLOT" bootable b || stop "myeos-slot bootable b"
"$SLOT" status | grep -E '^(running|active|boot_a|boot_b)'
[ "$UPDATE" = 1 ] && what="updated (its data kept)" || what="installed"
echo "MyeOS Android is $what on slot B; slot A is still the active slot. Next: the Android tile (myeos-slot switch b)."
