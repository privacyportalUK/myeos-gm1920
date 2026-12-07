#!/bin/sh
# merge-overlays.sh: the session's shell overlays, combined. Installed on the phone as
# /usr/local/share/myeos/merge-overlays; run by tools/shell/fixes.sh, tools/launcher/launcher.sh and their
# guards after they change their drop-ins.
#
# The shell fixes (40-myeos-shell-fixes.conf) and the trial launcher (50-myeos-launcher.conf) each set
# G_RESOURCE_OVERLAYS for GNOME Shell, and systemd keeps only the last assignment: with both on, the
# launcher's replaced the fixes', and the fixes were not loaded (found on 7 December 2026). This writes
# 60-myeos-overlays.conf, which comes last, with the entries of every drop-in that is on, one list; with
# none on it is removed. Each drop-in still works alone.
D=$HOME/.config/systemd/user/org.gnome.Shell@.service.d
OUT=$D/60-myeos-overlays.conf
all=
for f in "$D"/40-myeos-shell-fixes.conf "$D"/50-myeos-launcher.conf; do
	[ -f "$f" ] || continue
	v=$(sed -n 's/^Environment=G_RESOURCE_OVERLAYS=//p' "$f" | sed 's/:*$//')
	[ -n "$v" ] && all=${all:+$all:}$v
done
if [ -n "$all" ]; then
	printf '%s\n' "# Written by /usr/local/share/myeos/merge-overlays (myeos-gm1920 tools/shell/merge-overlays.sh):" \
		"# the overlays of the drop-ins above, in one list (only the last G_RESOURCE_OVERLAYS counts)." \
		"[Service]" "Environment=G_RESOURCE_OVERLAYS=$all" > "$OUT.new" && mv "$OUT.new" "$OUT"
else
	rm -f "$OUT"
fi
systemctl --user daemon-reload 2>/dev/null
exit 0
