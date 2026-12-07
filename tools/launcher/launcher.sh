#!/bin/sh
# Work on the text launcher (gnome-shell-mobile patch 0012) from the Mac, with
# the phone on USB. The launcher's source is taken out of the patch, so what is
# captured or tried is what the next package build will contain.
#
#   launcher.sh shot [STEPS] [OUT]  capture it off-screen on the phone and
#                                   copy the screenshots to OUT
#                                   (default ./launcher-shots). STEPS is one
#                                   of the .steps files here; without it the
#                                   top, middle and end of the list are taken.
#                                   SHELL_MODE=classic and FAKE_APPS=1 are
#                                   passed on to shot.py; JS=file captures
#                                   that file instead of the patch's.
#   launcher.sh sheet OUT.png Y0 WIDTH NAME...
#                                   put screenshots from the last "shot" side
#                                   by side, cut from Y0 down
#   launcher.sh try                 use the patch's launcher in the phone's
#                                   real session, from the next login, without
#                                   rebuilding the package
#   launcher.sh untry               go back to the installed launcher
#
# Nothing here needs the phone unlocked: "shot" starts a second copy of the
# shell with no screen, on its own D-Bus session and with settings in memory.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
PATCH=$HERE/../../pmaports/extra-repos/systemd/gnome-shell-mobile/0012-overview-Optional-text-launcher-without-icons.patch
PHONE=${PHONE:-myeos}
DIR=launcher-dev

# The launcher's source: the lines the patch adds to js/ui/textLauncher.js
extract() {
	awk '
		/^diff --git / { on = 0 }
		/^\+\+\+ b\/js\/ui\/textLauncher\.js$/ { on = 1; getline; next }
		on && /^\+/ { print substr($0, 2) }
	' "$PATCH"
}

case "${1:-}" in
shot)
	steps=${2:-}
	out=${3:-launcher-shots}
	mkdir -p "$out"
	if [ -n "${JS:-}" ]; then
		cp "$JS" "$out/textLauncher.js"
	else
		extract > "$out/textLauncher.js"
	fi
	ssh "$PHONE" "mkdir -p $DIR/shots"
	scp -q "$HERE/shot.py" "$HERE/sheet.py" "$out/textLauncher.js" "$PHONE:$DIR/"
	[ -z "$steps" ] || scp -q "$steps" "$PHONE:$DIR/steps"
	ssh -o ServerAliveInterval=5 -o ServerAliveCountMax=4 "$PHONE" \
		"cd $DIR && SHELL_MODE=${SHELL_MODE:-user} FAKE_APPS=${FAKE_APPS:-0} ${SHELL_ENV:-} timeout 300 dbus-run-session -- \
		 python3 shot.py textLauncher.js shots ${steps:+steps} 2>&1 |
		 grep -E '^(screen|launcher|saved|  |Traceback|RuntimeError|.*Error)' | grep -v libedbus;
		 grep -E 'JS ERROR' shots/shell.log | head -5"
	scp -q "$PHONE:$DIR/shots/*.png" "$out/" || scp -q "$PHONE:$DIR/shots/*.png" "$out/"
	echo "screenshots are in $out"
	;;
sheet)
	out=$2
	y0=$3
	width=$4
	shift 4
	names=
	for n in "$@"; do
		names="$names shots/$n.png"
	done
	ssh "$PHONE" "cd $DIR && python3 sheet.py sheet.png $y0 $width $names 2>&1 | grep -v -e CRITICAL -e '^\$'"
	scp -q "$PHONE:$DIR/sheet.png" "$out"
	;;
try)
	ssh "$PHONE" 'sudo mkdir -p /usr/local/share/myeos && mkdir -p ~/.config/systemd/user/org.gnome.Shell@.service.d'
	extract | ssh "$PHONE" 'sudo tee /usr/local/share/myeos/textLauncher.js > /dev/null'
	ssh "$PHONE" 'sudo tee /usr/local/share/myeos/launcher-try-guard > /dev/null && sudo chmod 755 /usr/local/share/myeos/launcher-try-guard' < "$HERE/launcher-try-guard"
	# the shell fixes' drop-in sets the same variable: merge-overlays combines them (see there)
	ssh "$PHONE" 'sudo tee /usr/local/share/myeos/merge-overlays > /dev/null && sudo chmod 755 /usr/local/share/myeos/merge-overlays' < "$HERE/../shell/merge-overlays.sh"
	ssh "$PHONE" 'D=~/.config/systemd/user/org.gnome.Shell@.service.d; cat > $D/50-myeos-launcher.conf && /usr/local/share/myeos/merge-overlays && ls -l /usr/local/share/myeos/ $D' < "$HERE/50-myeos-launcher.conf"
	echo "the phone uses this launcher from its next login; \"$0 untry\" undoes it"
	;;
untry)
	ssh "$PHONE" 'D=~/.config/systemd/user/org.gnome.Shell@.service.d; for f in $D/50-myeos-launcher.conf $D/50-myeos-launcher.conf.off; do [ ! -f $f ] || mv $f $D/removed; done; [ -x /usr/local/share/myeos/merge-overlays ] && /usr/local/share/myeos/merge-overlays; systemctl --user daemon-reload; ls $D'
	echo "the phone uses its installed launcher from its next login"
	;;
*)
	sed -n '2,25p' "$0"
	exit 2
	;;
esac
