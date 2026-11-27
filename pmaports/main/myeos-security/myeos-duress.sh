#!/bin/sh
# myeos-duress: manage the duress credential.
#
#   myeos-duress status
#   myeos-duress enable [--dry-run]   set the duress PIN or password
#   myeos-duress disable
#   myeos-duress self-test            prove the wipe on a throw-away LUKS file
#
# Entering the duress credential wherever the phone asks for the unlock
# credential destroys every LUKS keyslot and powers the phone off. There is
# no confirmation and no undo. With --dry-run a match is only written to
# /var/log/myeos-duress.log, for trying the hook without risk.
. /usr/libexec/myeos/duress-lib

[ "$(id -u)" = 0 ] || { echo "myeos-duress: run as root" >&2; exit 1; }

ask() {
	printf '%s' "$1" >&2
	stty -echo 2>/dev/null
	IFS= read -r reply
	stty echo 2>/dev/null
	echo >&2
	printf %s "$reply"
}

case "$1" in
status)
	if [ -r "$DURESS_HASH" ]; then
		if [ -e "$DURESS_DRY_RUN" ]; then
			echo "duress credential: set (DRY RUN: a match is only logged)"
		else
			echo "duress credential: set and armed"
		fi
	else
		echo "duress credential: not set"
	fi
	if root_is_encrypted; then
		echo "storage: root is on LUKS"
	else
		echo "storage: root is NOT encrypted; a wipe could not make the data unrecoverable"
	fi
	;;
enable)
	dry=
	[ "$2" = "--dry-run" ] && dry=1
	if [ -z "$dry" ] && ! root_is_encrypted; then
		echo "myeos-duress: the root filesystem is not on LUKS." >&2
		echo "The duress wipe works by destroying the disk encryption keys; with an" >&2
		echo "unencrypted disk there is nothing it can destroy. Install with full" >&2
		echo "disk encryption first, or use --dry-run to try the hook." >&2
		exit 1
	fi
	a=$(ask "Duress credential: ")
	b=$(ask "Again: ")
	[ -n "$a" ] || { echo "myeos-duress: empty credential" >&2; exit 1; }
	[ "$a" = "$b" ] || { echo "myeos-duress: the two entries differ" >&2; exit 1; }
	salt=$(head -c 12 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 16)
	mkdir -p "$DURESS_DIR"
	chmod 700 "$DURESS_DIR"
	( umask 077; printf '%s\n' "$a" | duress_hash "$salt" > "$DURESS_HASH" )
	if [ -n "$dry" ]; then
		: > "$DURESS_DRY_RUN"
		echo "Duress credential set (dry run)."
	else
		rm -f "$DURESS_DRY_RUN"
		echo "Duress credential set and armed."
	fi
	echo "If it is the same as your real credential, the real one wins and nothing is wiped."
	;;
disable)
	rm -f "$DURESS_HASH" "$DURESS_DRY_RUN"
	echo "Duress credential removed."
	;;
self-test)
	img=$(mktemp /tmp/duress-test.XXXXXX)
	trap 'rm -f "$img"' EXIT
	truncate -s 64M "$img"
	printf 'correct horse' | cryptsetup luksFormat -q --type luks2 --pbkdf pbkdf2 \
		--pbkdf-force-iterations 1000 "$img" - || exit 1
	printf 'correct horse' | cryptsetup open --test-passphrase "$img" --key-file - || {
		echo "self-test: could not open the fresh container" >&2
		exit 1
	}
	echo "before: the passphrase opens the container"
	wipe_luks_device "$img"
	if printf 'correct horse' | cryptsetup open --test-passphrase "$img" --key-file - 2>/dev/null; then
		echo "self-test FAILED: the container still opens" >&2
		exit 1
	fi
	if cryptsetup isLuks "$img" 2>/dev/null; then
		echo "after: a LUKS header is still present, with no keyslots"
	else
		echo "after: no LUKS header left"
	fi
	echo "after: the passphrase no longer opens it. Self-test passed."
	;;
*)
	sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
	exit 1
	;;
esac
