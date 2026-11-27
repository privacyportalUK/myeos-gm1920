#!/bin/sh
# Called by pam_exec (expose_authtok) after the real credential was refused:
# the credential just typed is on stdin. If it is the duress credential, wipe.
# This never grants access: the PAM stack ignores its exit status and
# pam_deny follows it.
. /usr/libexec/myeos/duress-lib

[ -r "$DURESS_HASH" ] || exit 1
stored=$(cat "$DURESS_HASH")
salt=$(printf %s "$stored" | cut -d'$' -f3)
[ -n "$salt" ] || exit 1

typed=$(tr -d '\000' | head -c 512)
[ -n "$typed" ] || exit 1

if [ "$(printf '%s\n' "$typed" | duress_hash "$salt")" = "$stored" ]; then
	exec /usr/libexec/myeos/duress-wipe
fi
exit 1
