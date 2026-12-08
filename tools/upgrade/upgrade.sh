#!/bin/sh
# upgrade.sh plan [--refresh] | trial [--keep] | apply | check | rollback [BOOT_A.IMG] | rehearse [BOOT_A.IMG] |
#            status | clean [--yes]
#
# Upgrades MyeOS Linux's packages from the computer, in steps, with a way back. docs/UPGRADE.md has the
# procedure and what each step is for; in short:
#
#   plan      what an upgrade would change and what stops it. --refresh fetches new package lists first
#   trial     the whole upgrade on a copy on the phone, and what it changed; the running system is not
#             touched. Downloads the packages (over Wi-Fi only, unless ANY_NETWORK=1)
#   apply     copies the system aside, then upgrades the phone to exactly what the trial installed
#   check     after the restart that follows: what fails, what was replaced
#   rollback  restarts the phone into the rescue shell and puts the system back as the copy has it. From
#             the bootloader, for a phone that no longer starts: give a copy of boot_a's image
#   rehearse  the way back tried where it would run: restarts into the rescue shell, mounts the root
#             filesystem as rollback does and runs rollback.sh's tests there, on pretend systems, with
#             the initramfs's own shell. Touches nothing of the system; then starts MyeOS again. With a
#             boot_a image that is not on the phone yet, that image is started from memory (through
#             the bootloader): its rescue shell is tried before the image is written
#   status    where an upgrade stands, and the packages installed or changed since it, which a
#             rollback undoes as well
#   clean     lists the trial and the copies of earlier upgrades on the phone; --yes deletes them
#
# The phone's side is on-phone.sh, with report.py and rollback.sh; they are copied to
# /var/lib/myeos-upgrade/tools on the phone at every call. trial and apply run there in the background:
# a dropped connection does not end them, and this picks their output up again.
set -u
PHONE=${PHONE:-myeos}
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
DIR=${MYEOS_UPGRADE_DIR:-/var/lib/myeos-upgrade}
T=$DIR/tools
SSH="ssh -o BatchMode=yes -o ConnectTimeout=8"
RESCUE=$REPO/tools/slot/rescue.sh
FB=${FASTBOOT:-$HOME/.local/android-platform-tools/platform-tools/fastboot}
command -v "$FB" > /dev/null 2>&1 || FB=fastboot

push() { # the phone's side, and the names of the packages MyeOS builds itself, which an upgrade must leave.
	# Each file arrives by a rename: a step still running there keeps the file it started with.
	tmp=$(mktemp -d) || exit 1
	cp "$HERE/on-phone.sh" "$HERE/report.py" "$HERE/rollback.sh" "$HERE/test-rollback.sh" "$tmp/" || exit 1
	find "$REPO/pmaports" -name APKBUILD | sed -e 's#/APKBUILD$##' -e 's#.*/##' | sort -u > "$tmp/keep-origins"
	[ -s "$tmp/keep-origins" ] || { echo "no APKBUILD under $REPO/pmaports" >&2; exit 1; }
	# shellcheck disable=SC2086
	if ! COPYFILE_DISABLE=1 tar -C "$tmp" --no-xattrs -cf - on-phone.sh report.py rollback.sh test-rollback.sh keep-origins |
		$SSH "$PHONE" "sudo -n sh -c 'rm -rf $T.new && mkdir -p $T $T.new && tar -C $T.new --no-same-owner -xf - && mv -f $T.new/* $T/ && rmdir $T.new'"; then
		rm -rf "$tmp"
		echo "cannot reach the phone ($PHONE), or sudo asked for a password" >&2
		exit 1
	fi
	rm -rf "$tmp"
}

on_phone() { # STEP ARGS: runs it there and waits
	# shellcheck disable=SC2086
	$SSH "$PHONE" "sudo -n env MYEOS_UPGRADE_DIR=$DIR ANY_NETWORK=${ANY_NETWORK:-} ANY_BATTERY=${ANY_BATTERY:-} sh $T/on-phone.sh $*"
}

long() { # STEP ARGS: starts it there in the background and prints its output until it has ended
	on_phone start "$@" || exit 1
	seen=$(mktemp) || exit 1
	tries=0
	while :; do
		line=$(($(wc -l < "$seen") + 1))
		{
			on_phone follow "$1" "$line"
			echo $? > "$seen.rc"
		} | tee -a "$seen"
		rc=$(cat "$seen.rc")
		[ "$rc" = 255 ] || break
		tries=$((tries + 1))
		if [ $tries -gt 40 ]; then
			echo "no connection to the phone for some minutes; $1 goes on there. Later: $0 status" >&2
			break
		fi
		echo "(the connection to the phone dropped; $1 goes on there. Trying again)" >&2
		sleep 5
	done
	rm -f "$seen" "$seen.rc"
	return "$rc"
}

user_side() { # what only the owner's own session can say
	# shellcheck disable=SC2086,SC2016
	$SSH "$PHONE" '
		echo "== the session"
		echo "  units that failed: $(systemctl --user --failed --no-legend --plain 2> /dev/null | awk "{ printf \"%s \", \$1 } END { if (!NR) printf \"none\" }")"
		d=$HOME/.config/systemd/user/org.gnome.Shell@.service.d
		echo "  shell drop-ins: $(ls "$d" 2> /dev/null | tr "\n" " ")"
		echo "  GNOME Shell: $(systemctl --user list-units "org.gnome.Shell@*.service" --state=active --no-legend --plain 2> /dev/null | awk "{ printf \"%s %s \", \$1, \$4 } END { if (!NR) printf \"NOT RUNNING\" }")"'
}

in_rescue() { # COMMAND: runs it in the rescue shell with the root filesystem at /myeos-root and the boot
	# filesystem at /myeos-root/boot, and unmounts both again. The root filesystem is the second
	# partition of the disk image in the phone's "myeos" partition (sda20, as in
	# tools/slot/split-rescue.sh), the boot filesystem its first; the rescue shell has neither mounted.
	# shellcheck disable=SC2016
	"$RESCUE" run 'P=/dev/sda20; made=
L=$(losetup -j $P | head -n1 | cut -d: -f1)
[ -n "$L" ] || { L=$(losetup --show -Pf --sector-size 4096 $P); made=1; }
i=0; while [ ! -b "${L}p2" ] && [ $i -lt 50 ]; do sleep 0.1; i=$((i + 1)); done
mkdir -p /myeos-root && mount -t ext4 "${L}p2" /myeos-root && mount -t ext4 "${L}p1" /myeos-root/boot &&
	'"$1"'
rc=$?
sync; umount /myeos-root/boot 2> /dev/null; umount /myeos-root || rc=1
[ -z "$made" ] || losetup -d "$L"
[ $rc = 0 ]'
}

case "${1:-}" in
plan)
	push
	shift
	on_phone plan "$@"
	;;
trial)
	push
	long "$@"
	;;
apply)
	push
	if long apply; then
		echo
		echo "Next: restart the phone, then $0 check. If it does not come back: $0 rollback."
	else
		exit 1
	fi
	;;
check)
	push
	on_phone check
	rc=$?
	user_side
	echo "== to try by hand"
	echo "  a call each way, an SMS, mobile data and 5G, Wi-Fi, sound from the speaker and the earpiece,"
	echo "  both cameras, rotation, the keyboard's haptics, the launcher, the Android tile and back"
	exit $rc
	;;
status)
	push
	on_phone status
	;;
clean)
	push
	shift
	on_phone clean "$@"
	;;
rollback)
	where=$("$RESCUE" status)
	case "$where" in
	MyeOS)
		push
		on_phone status
		echo
		echo "This restarts the phone into the rescue shell and puts /usr, /boot and what the upgrade changed"
		echo "in /etc back as the copy above has them. Nothing is deleted; boot_a is not touched."
		echo "The packages listed above as installed or changed since the upgrade go back with it, and"
		echo "have to be installed again afterwards."
		if [ "${YES:-}" != 1 ]; then
			printf 'Go on? [y/N] '
			read -r answer
			[ "$answer" = y ] || exit 1
		fi
		"$RESCUE" enter || exit 1
		;;
	"bootloader (fastboot)")
		"$RESCUE" enter "${2:-}" || exit 1
		;;
	"rescue shell"*) ;;
	*)
		echo "the phone answers neither over SSH, nor in the rescue shell, nor in fastboot" >&2
		exit 1
		;;
	esac
	# the copy carries its own rollback.sh, so it runs even when the tools folder is gone
	in_rescue 'sh /myeos-root/var/lib/myeos-upgrade/before/rollback.sh /myeos-root' || {
		echo "the rollback did not finish (above). The phone is still in the rescue shell:" >&2
		echo "  $RESCUE run 'COMMAND' to look, $RESCUE linux to start MyeOS as it is" >&2
		exit 1
	}
	"$RESCUE" linux || exit 1
	push
	on_phone check
	user_side
	;;
rehearse)
	where=$("$RESCUE" status)
	if [ -n "${2:-}" ]; then
		[ -r "$2" ] || { echo "no such image: $2" >&2; exit 1; }
		if [ "$where" = MyeOS ]; then
			push
			# shellcheck disable=SC2086
			$SSH "$PHONE" 'sync; sudo -n systemctl reboot --reboot-argument=bootloader' > /dev/null 2>&1
			# Not rescue.sh status here: its ssh can hang on a connection made as the phone went down.
			n=0
			until [ -n "$("$FB" devices 2> /dev/null)" ]; do
				n=$((n + 1))
				[ $n -le 60 ] || { echo "the phone did not reach the bootloader within a minute" >&2; exit 1; }
				sleep 1
			done
		elif [ "$where" != "bootloader (fastboot)" ]; then
			echo "the phone is neither running MyeOS nor in the bootloader: $where" >&2
			exit 1
		fi
		# from the bootloader the tools are the ones last copied to the phone
		"$RESCUE" enter "$2" || exit 1
	else
		[ "$where" = MyeOS ] || { echo "the phone is not running MyeOS: $where" >&2; exit 1; }
		push
		"$RESCUE" enter || exit 1
	fi
	# The tests make their pretend systems on the root filesystem itself, where a rollback's renames
	# happen. What they print is kept there too and read once MyeOS is up again: over the shell's serial
	# port, the way in when its network does not come up, the output does not always come back.
	in_rescue 'U=/myeos-root/var/lib/myeos-upgrade; rm -f $U/rehearse.log; mkdir -p $U/rehearsal &&
	TMPDIR=$U/rehearsal sh $U/tools/test-rollback.sh > $U/rehearse.log 2>&1; t=$?
	tail -n 5 $U/rehearse.log; rmdir $U/rehearsal; [ $t = 0 ]' > /dev/null 2>&1
	"$RESCUE" linux || exit 1
	# shellcheck disable=SC2086
	log=$($SSH "$PHONE" "sudo -n cat $DIR/rehearse.log" 2> /dev/null)
	printf '%s\n' "$log" | tail -n 5
	if printf '%s\n' "$log" | tail -n 1 | grep -qE '^[1-9][0-9]* passed, 0 failed$'; then
		echo "the way back works in the rescue shell"
	else
		echo "THE REHEARSAL FAILED, or did not run: $DIR/rehearse.log on the phone has what it printed" >&2
		exit 1
	fi
	;;
*)
	sed -n '2,/^set -u/p' "$0" | sed -e '$d' -e 's/^# \{0,1\}//'
	exit 2
	;;
esac
