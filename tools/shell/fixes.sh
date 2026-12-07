#!/bin/bash
# fixes.sh install|remove|status
#
# Runs gnome-shell-mobile's start-up patches (0013 to 0017, all JavaScript) on the phone before a shell
# package with them is built: that package is built on another machine. "install" copies the five files
# out of the phone's installed shell, applies the patches here (the phone has no patch), installs the
# results in /usr/local/share/myeos/shell-fixes, and adds a drop-in that has the session's shell load
# them in place of its own through G_RESOURCE_OVERLAYS. It takes effect at the shell's next start.
# "remove" takes them away again; do that once a package with the patches is installed.
#
# A guard switches the drop-in off if the shell crashes (or fails) within a minute of its start, so a bad
# file cannot keep the phone out of its session; a normal stop (logout, restart) leaves it on, and so does
# any stop while the whole system is stopping.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
PKG=$HERE/../../pmaports/extra-repos/systemd/gnome-shell-mobile
PHONE=${PHONE:-myeos}
FILES="calendar search keyboard extensionSystem components"
DEST=/usr/local/share/myeos/shell-fixes
DROPIN='.config/systemd/user/org.gnome.Shell@.service.d/40-myeos-shell-fixes.conf'

case "${1:-}" in
install)
	TMP=$(mktemp -d)
	trap 'rm -rf "$TMP"' EXIT
	scp -q "$HERE/extract-js.py" "$PHONE:/tmp/myeos-extract-js.py"
	ssh "$PHONE" 'rm -rf /tmp/myeos-shell-js && python3 /tmp/myeos-extract-js.py /tmp/myeos-shell-js >/dev/null &&
		cd /tmp/myeos-shell-js/org/gnome/shell && tar -cf - '"$(for f in $FILES; do printf 'ui/%s.js ' $f; done)"' &&
		rm -rf /tmp/myeos-shell-js /tmp/myeos-extract-js.py' | (mkdir -p "$TMP/js" && tar -C "$TMP/js" -xf -)
	for p in "$PKG"/001[3-7]-*.patch; do
		patch -d "$TMP" -p1 -s < "$p"
		echo "applied $(basename "$p")"
	done

	overlays=$(for f in $FILES; do printf '/org/gnome/shell/ui/%s.js=%s/%s.js:' $f $DEST $f; done)
	cat > "$TMP/guard" <<-EOF
	#!/bin/sh
	# Switches the MyeOS shell fixes off if the shell crashes or fails within a minute of its start
	# (installed by tools/shell/fixes.sh in the myeos-gm1920 repository). Not when the whole system is
	# stopping: the shell can dump core when it is stopped seconds after its start, which is not the
	# fixes' fault (a restart soon after a start switched them off that way on 6 December 2026).
	F=\${XDG_RUNTIME_DIR:-/tmp}/myeos-shell-fixes-started
	case "\$1" in
	start) date +%s > "\$F" ;;
	stop)
	    [ "\$(systemctl is-system-running 2>/dev/null)" = stopping ] && exit 0
	    t=\$(cat "\$F" 2>/dev/null || echo 0)
	    if [ "\$SERVICE_RESULT" != success ] && [ \$((\$(date +%s) - t)) -lt 60 ] && [ -f "\$HOME/$DROPIN" ]; then
	        mv "\$HOME/$DROPIN" "\$HOME/$DROPIN.off"
	        echo "myeos-shell-fixes: the shell stopped (\$SERVICE_RESULT) soon after its start; fixes switched off" >&2
	        /usr/local/share/myeos/merge-overlays
	    fi ;;
	esac
	exit 0
	EOF
	cat > "$TMP/dropin" <<-EOF
	# Run the session's shell with gnome-shell-mobile patches 0013 to 0017 from $DEST in place of its own
	# files, until a package with them is installed. Put here by tools/shell/fixes.sh install (myeos-gm1920
	# repository); "fixes.sh remove" takes it away.
	[Service]
	Environment=G_RESOURCE_OVERLAYS=${overlays%:}
	ExecStartPre=-$DEST/guard start
	ExecStopPost=-$DEST/guard stop
	EOF
	cp "$(dirname "$0")/merge-overlays.sh" "$TMP/merge-overlays"
	COPYFILE_DISABLE=1 tar -C "$TMP" -cf - js guard dropin merge-overlays | ssh "$PHONE" "set -e; T=\$(mktemp -d); tar -C \$T -xf - 2>/dev/null
		sudo -n install -d $DEST
		for f in $FILES; do sudo -n install -m644 \$T/js/ui/\$f.js $DEST/\$f.js; done
		sudo -n install -m755 \$T/guard $DEST/guard
		mkdir -p \$(dirname ~/$DROPIN); rm -f ~/$DROPIN.off; install -m644 \$T/dropin ~/$DROPIN
		sudo -n install -m755 \$T/merge-overlays /usr/local/share/myeos/merge-overlays
		rm -rf \$T; /usr/local/share/myeos/merge-overlays"
	echo "installed; the shell loads them from its next start"
	;;
remove)
	ssh "$PHONE" "rm -f ~/$DROPIN ~/$DROPIN.off; sudo -n rm -rf $DEST; [ -x /usr/local/share/myeos/merge-overlays ] && /usr/local/share/myeos/merge-overlays || systemctl --user daemon-reload"
	echo "removed; the shell's own files are used from its next start"
	;;
status)
	ssh "$PHONE" "ls -l $DEST 2>/dev/null; ls ~/$DROPIN* 2>/dev/null || echo 'no drop-in';
		systemctl --user show org.gnome.Shell@user.service -p Environment | tr ':' '\n' | grep -c shell-fixes | sed 's/^/files overlaid in the running unit: /'"
	;;
*)
	echo "usage: $0 install|remove|status" >&2
	exit 2
	;;
esac
