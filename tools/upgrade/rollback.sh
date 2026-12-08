#!/bin/sh
# rollback.sh ROOT [BEFORE]: puts the system back as it was before an upgrade.
#
# For where MyeOS is not running from ROOT: the rescue shell, with the root filesystem mounted at ROOT
# and the boot filesystem at ROOT/boot (`upgrade.sh rollback` on the computer does all of it). BEFORE is
# the copy to go back to: by default ROOT/var/lib/myeos-upgrade/before, the one the last `apply` made.
#
#   /usr    exchanged whole with the copy, by two renames: the programs, the libraries and apk's record
#           of what is installed go back together.
#   /etc    only what the upgrade changed goes back (BEFORE/etc-changes, written straight after the
#           upgrade), so a network or a PIN set since then stays. Where that list is missing (the
#           upgrade did not get that far) /etc is exchanged whole, like /usr.
#   /boot   the files that differ are copied back from the copy.
#
# Nothing is deleted: what is replaced is kept beside the copy, in after-<the copy's date>/. It stops at
# the first failure and says how far it got; run again, it goes on from there. It needs only a shell
# with mv, cp, cmp, find, mkdir, ln, rm and sync, which the initramfs's busybox has. boot_a is not
# touched: an upgrade does not write it either. Tests: test-rollback.sh.
set -u
stop() { echo "STOPPED: $*"; exit 1; }

ROOT=${1:-}
[ -n "$ROOT" ] && [ -d "$ROOT" ] || { echo "usage: sh rollback.sh ROOT [BEFORE]"; exit 2; }
ROOT=$(cd "$ROOT" && pwd -P)
[ "$ROOT" != / ] || stop "ROOT is /: this is for a system that is not running (the rescue shell)"
[ -d "$ROOT/etc" ] || stop "$ROOT has no etc: is the root filesystem mounted there?"
if [ -d "$ROOT/usr" ] && [ "$ROOT/usr" -ef /usr ]; then
	stop "$ROOT/usr is the running system's /usr: this is for a system that is not running"
fi

BEFORE=${2:-$ROOT/var/lib/myeos-upgrade/before}
BEFORE=$(cd "$BEFORE" 2> /dev/null && pwd -P) || stop "no copy to go back to (${2:-$ROOT/var/lib/myeos-upgrade/before})"
[ -e "$BEFORE/complete" ] || stop "$BEFORE is not a finished copy (no 'complete' in it)"
[ ! -e "$BEFORE/rolled-back" ] || stop "$BEFORE has been put back already ($(cat "$BEFORE/rolled-back"))"
name=${BEFORE##*/}
AFTER=${BEFORE%/*}/after-${name#before-}
mkdir -p "$AFTER" || stop "cannot make $AFTER"

# the two renames need the copy on the root filesystem itself: a hard link across says so
same_fs() { rm -f "$2/.myeos-rollback-link"; ln "$1" "$2/.myeos-rollback-link" 2> /dev/null && rm -f "$2/.myeos-rollback-link"; }

exchange() { # NAME: ROOT/NAME goes to AFTER/NAME, BEFORE/NAME takes its place
	n=$1
	if [ ! -e "$BEFORE/$n" ] && [ -e "$AFTER/$n" ]; then
		echo "/$n: already back"
		return 0
	fi
	[ -d "$BEFORE/$n" ] || stop "the copy has no $n"
	[ ! -e "$AFTER/$n" ] || stop "$AFTER/$n is in the way"
	same_fs "$BEFORE/complete" "$ROOT/$n" || stop "$BEFORE and $ROOT/$n are not on one filesystem"
	mv "$ROOT/$n" "$AFTER/$n" || stop "cannot move $ROOT/$n aside; nothing changed"
	if ! mv "$BEFORE/$n" "$ROOT/$n"; then
		mv "$AFTER/$n" "$ROOT/$n" || stop "/$n is now in $AFTER/$n and the copy did not move in: put one of them at $ROOT/$n by hand"
		stop "cannot move the copy's $n in; $ROOT/$n is as it was"
	fi
	echo "/$n: back as it was; the upgraded one is $AFTER/$n"
}

aside() { # PATH under ROOT/etc: moved to AFTER/etc, with its folders
	mkdir -p "$AFTER/etc/$(dirname "$1")" && mv "$ROOT/etc/$1" "$AFTER/etc/$1"
}

[ -x "$BEFORE/usr/bin/busybox" ] || [ -e "$AFTER/usr" ] || stop "the copy's usr has no bin/busybox: not a copy of a system"
exchange usr

if [ -e "$BEFORE/etc-changes" ]; then
	if [ -e "$BEFORE/etc-done" ]; then
		echo "/etc: already back"
	else
		n=0
		while IFS= read -r line; do
			k=${line%% *}
			p=${line#* }
			[ -n "$p" ] && [ "$p" != "$line" ] || continue
			case "$p" in /* | ../* | */../* | */..) stop "etc-changes names a path outside /etc: $p" ;; esac
			if [ -e "$ROOT/etc/$p" ] || [ -L "$ROOT/etc/$p" ]; then
				# a second run finds some already done: what is aside stays, the current one goes
				if [ -e "$AFTER/etc/$p" ] || [ -L "$AFTER/etc/$p" ]; then rm -rf "$ROOT/etc/$p"; else aside "$p" || stop "cannot move /etc/$p aside"; fi
			fi
			case "$k" in
			C | D)
				mkdir -p "$ROOT/etc/$(dirname "$p")" && cp -a "$BEFORE/etc/$p" "$ROOT/etc/$p" || stop "cannot put /etc/$p back"
				;;
			A) ;;
			*) stop "etc-changes has a line this does not know: $line" ;;
			esac
			n=$((n + 1))
		done < "$BEFORE/etc-changes"
		: > "$BEFORE/etc-done"
		echo "/etc: $n files and folders back as they were; the rest of /etc is as it is now"
	fi
else
	exchange etc
fi

if [ -d "$BEFORE/boot" ] && [ -e "$ROOT/boot/vmlinuz" ]; then
	n=0
	(cd "$BEFORE/boot" && find . -type f) > "$AFTER/boot-files" || stop "cannot list the copy's boot"
	while IFS= read -r f; do
		f=${f#./}
		cmp -s "$BEFORE/boot/$f" "$ROOT/boot/$f" 2> /dev/null && continue
		mkdir -p "$AFTER/boot/$(dirname "$f")" "$ROOT/boot/$(dirname "$f")" || stop "cannot make folders for boot/$f"
		if [ -e "$ROOT/boot/$f" ] && [ ! -e "$AFTER/boot/$f" ]; then
			cp -a "$ROOT/boot/$f" "$AFTER/boot/$f" || stop "cannot keep the upgraded boot/$f"
		fi
		cp -a "$BEFORE/boot/$f" "$ROOT/boot/$f.myeos-back" && mv -f "$ROOT/boot/$f.myeos-back" "$ROOT/boot/$f" || stop "cannot put boot/$f back"
		n=$((n + 1))
	done < "$AFTER/boot-files"
	rm -f "$AFTER/boot-files"
	echo "/boot: $n files back as they were"
elif [ -d "$BEFORE/boot" ]; then
	echo "/boot: not mounted at $ROOT/boot, left as it is (boot_a does not use it; mkinitfs writes it anew)"
fi

date > "$BEFORE/rolled-back" 2> /dev/null || echo done > "$BEFORE/rolled-back"
sync
echo "rolled back to the system of $(cat "$BEFORE/complete")"
