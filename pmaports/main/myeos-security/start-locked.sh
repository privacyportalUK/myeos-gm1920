#!/bin/sh
# MyeOS: start a session from automatic login locked (docs/SECURITY.md, "Automatic login").
#
#   start-locked flag    before GNOME Shell starts (myeos-start-locked.service): for a session that GDM
#                        started by automatic login, set $XDG_RUNTIME_DIR/myeos-start-locked for the
#                        autolock@myeos extension, and GNOME Shell's own "was locked" flag, which it acts on
#                        at the end of its start-up animation
#   start-locked check   after GNOME Shell has started (myeos-lock-check.service): if the extension has not
#                        locked (its flag is still there), lock through GNOME's screensaver interface
set -u
autologin() {
	for s in $(loginctl show-user "$(id -un)" -p Sessions --value 2>/dev/null); do
		[ "$(loginctl show-session "$s" -p Service --value 2>/dev/null)" = gdm-autologin ] &&
			[ "$(loginctl show-session "$s" -p Type --value 2>/dev/null)" = wayland ] && return 0
	done
	return 1
}
run=${XDG_RUNTIME_DIR:?}
case "${1:-}" in
flag)
	autologin || exit 0
	: > "$run/myeos-start-locked"
	# GNOME Shell's runtime state: a GVariant boolean, true. On Wayland its directory is named with a
	# display of "(null)".
	d="$run/gnome-shell/runtime-state-LE.(null)"
	mkdir -p "$d" && printf '\001' > "$d/screenShield.locked"
	echo "start-locked: session from automatic login, starting locked" ;;
check)
	[ -e "$run/myeos-start-locked" ] || exit 0
	gdbus call --session --dest org.gnome.ScreenSaver --object-path /org/gnome/ScreenSaver \
		--method org.gnome.ScreenSaver.Lock > /dev/null &&
		echo "start-locked: the extension had not locked; locked through org.gnome.ScreenSaver" ||
		echo "start-locked: could not lock through org.gnome.ScreenSaver" >&2
	rm -f "$run/myeos-start-locked" ;;
*) echo "usage: $0 flag|check" >&2; exit 2 ;;
esac
