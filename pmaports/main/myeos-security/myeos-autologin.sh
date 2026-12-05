#!/bin/sh
# MyeOS: start straight into the owner's session, locked (docs/SECURITY.md, "Automatic login").
#   myeos-autologin on [user]   GDM logs [user] in at start (default: the first account from uid 10000)
#   myeos-autologin off         back to GDM's login screen
#   myeos-autologin status
set -eu
conf=/etc/gdm/custom.conf
set_key() { # key value: in [daemon], replacing any earlier value
	sed -i "/^$1=/d" "$conf"
	sed -i "/^\[daemon\]/a $1=$2" "$conf"
}
[ -f "$conf" ] || printf '[daemon]\n' > "$conf"
grep -q '^\[daemon\]' "$conf" || printf '[daemon]\n' >> "$conf"
case "${1:-status}" in
on)
	user=${2:-$(awk -F: '$3 >= 10000 && $3 < 60000 { print $1; exit }' /etc/passwd)}
	[ -n "$user" ] && id "$user" > /dev/null || { echo "myeos-autologin: no such user '$user'" >&2; exit 1; }
	set_key AutomaticLoginEnable True
	set_key AutomaticLogin "$user"
	echo "myeos-autologin: on for $user from the next start" ;;
off)
	set_key AutomaticLoginEnable False
	sed -i '/^AutomaticLogin=/d' "$conf"
	echo "myeos-autologin: off from the next start" ;;
status)
	grep -E '^AutomaticLogin(Enable)?=' "$conf" || echo "AutomaticLoginEnable not set (off)" ;;
*) echo "usage: $0 on [user] | off | status" >&2; exit 2 ;;
esac
