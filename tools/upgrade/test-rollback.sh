#!/bin/sh
# Tests for rollback.sh, on pretend systems in a temporary folder, so it is safe anywhere:
#
#   sh test-rollback.sh [path/to/rollback.sh]
#
# Each case makes a small "system" (usr, etc, boot), copies it aside as `apply` does, changes it as an
# upgrade and its owner would, and then goes back.
TOOL=${1:-$(dirname "$0")/rollback.sh}
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
pass=0
fail=0

ok() { # NAME TEST...
	name=$1; shift
	if "$@"; then pass=$((pass + 1)); else fail=$((fail + 1)); echo "FAIL: $name"; fi
}
has() { printf '%s' "$out" | grep -qF -- "$1"; }
is() { [ "$(cat "$1" 2> /dev/null)" = "$2" ]; }
run() { out=$(sh "$TOOL" "$@" 2>&1); rc=$?; }

system() { # DIR: a system before its upgrade, with the copy `apply` makes of it
	R=$1
	U=$R/var/lib/myeos-upgrade
	B=$U/before-20260101-0000
	mkdir -p "$R/usr/bin" "$R/usr/lib/apk/db" "$R/etc/sub" "$R/boot/dtbs" "$B"
	echo old > "$R/usr/bin/busybox"; chmod +x "$R/usr/bin/busybox"
	echo "old db" > "$R/usr/lib/apk/db/installed"
	echo old > "$R/usr/lib/libx"
	echo old > "$R/etc/a.conf"
	echo old > "$R/etc/with space.conf"
	echo old > "$R/etc/sub/b.conf"
	echo owner > "$R/etc/keep.conf"
	echo kernel > "$R/boot/vmlinuz"
	echo old > "$R/boot/initramfs"
	echo dtb > "$R/boot/dtbs/x.dtb"
	cp -a "$R/usr" "$R/etc" "$B/"
	mkdir "$B/boot" && cp -a "$R/boot/." "$B/boot/"
	echo "1 January" > "$B/complete"
	ln -s before-20260101-0000 "$U/before"
}
upgrade() { # what an upgrade does to it, and what its owner did afterwards
	echo new > "$R/usr/bin/busybox"
	echo "new db" > "$R/usr/lib/apk/db/installed"
	rm "$R/usr/lib/libx"
	echo new > "$R/usr/lib/liby"
	echo new > "$R/etc/a.conf"
	echo new > "$R/etc/with space.conf"
	echo new > "$R/etc/new.conf"
	mkdir "$R/etc/newdir" && echo new > "$R/etc/newdir/f"
	rm "$R/etc/sub/b.conf"
	echo new > "$R/boot/initramfs"
	echo new > "$R/boot/extra"
	echo later > "$R/etc/later.conf"
	echo "owner, later" > "$R/etc/keep.conf"
}
changes() { printf 'C a.conf\nC with space.conf\nA new.conf\nA newdir\nD sub/b.conf\n' > "$B/etc-changes"; }

# --- refusals that touch nothing
run
ok "no arguments: usage, exit 2" [ "$rc" = 2 ]
run /
ok "ROOT is /: refused" [ "$rc" = 1 ]
ok "ROOT is /: says why" has "not running"
mkdir -p "$T/empty/etc"
run "$T/empty"
ok "no copy: refused" [ "$rc" = 1 ]
ok "no copy: says so" has "no copy to go back to"
system "$T/half"; upgrade; rm "$B/complete"
run "$R"
ok "unfinished copy: refused" [ "$rc" = 1 ]
ok "unfinished copy: /usr untouched" is "$R/usr/bin/busybox" new
mkdir -p "$T/live/etc" "$T/live/var/lib/myeos-upgrade/before"
ln -s /usr "$T/live/usr"
: > "$T/live/var/lib/myeos-upgrade/before/complete"
run "$T/live"
ok "ROOT/usr is the running /usr: refused" [ "$rc" = 1 ]
ok "running /usr: says why" has "running system"

# --- the ordinary way back, with the list of what the upgrade changed in /etc
system "$T/a"; upgrade; changes
run "$R"
A=$U/after-20260101-0000
ok "way back: exit 0" [ "$rc" = 0 ]
ok "usr: old program back" is "$R/usr/bin/busybox" old
ok "usr: apk's record back" is "$R/usr/lib/apk/db/installed" "old db"
ok "usr: a removed file is back" is "$R/usr/lib/libx" old
ok "usr: an added file is gone" [ ! -e "$R/usr/lib/liby" ]
ok "usr: the upgraded one is kept" is "$A/usr/bin/busybox" new
ok "etc: changed file back" is "$R/etc/a.conf" old
ok "etc: a name with a space" is "$R/etc/with space.conf" old
ok "etc: deleted file back" is "$R/etc/sub/b.conf" old
ok "etc: added file gone" [ ! -e "$R/etc/new.conf" ]
ok "etc: added folder gone" [ ! -e "$R/etc/newdir" ]
ok "etc: the upgrade's file is kept" is "$A/etc/new.conf" new
ok "etc: the upgrade's folder is kept" is "$A/etc/newdir/f" new
ok "etc: a file made since stays" is "$R/etc/later.conf" later
ok "etc: a file changed since stays" is "$R/etc/keep.conf" "owner, later"
ok "boot: changed file back" is "$R/boot/initramfs" old
ok "boot: the upgraded one is kept" is "$A/boot/initramfs" new
ok "boot: unchanged file left" is "$R/boot/vmlinuz" kernel
ok "boot: nothing deleted" is "$R/boot/extra" new
ok "says what it went back to" has "rolled back to the system of 1 January"
run "$R"
ok "second run: refused" [ "$rc" = 1 ]
ok "second run: says it was done" has "put back already"
ok "second run: /usr untouched" is "$R/usr/bin/busybox" old

# --- no list (the upgrade never finished): /etc goes back whole
system "$T/b"; upgrade
run "$R"
ok "no list: exit 0" [ "$rc" = 0 ]
ok "no list: etc back whole" is "$R/etc/a.conf" old
ok "no list: a file made since is not in /etc" [ ! -e "$R/etc/later.conf" ]
ok "no list: but kept" is "$U/after-20260101-0000/etc/later.conf" later

# --- a failure half way, then a second run
system "$T/c"; upgrade; changes
rm "$B/etc/sub/b.conf"
run "$R"
ok "copy lacks a file: stopped" [ "$rc" = 1 ]
ok "copy lacks a file: says which" has "cannot put /etc/sub/b.conf back"
ok "half way: /usr is back already" is "$R/usr/bin/busybox" old
echo old > "$B/etc/sub/b.conf"
run "$R"
ok "second run after a failure: exit 0" [ "$rc" = 0 ]
ok "second run: says /usr was done" has "/usr: already back"
ok "second run: etc finished" is "$R/etc/sub/b.conf" old
ok "second run: first files still right" is "$R/etc/a.conf" old
ok "second run: the upgrade's file still kept" is "$U/after-20260101-0000/etc/a.conf" new

# --- a list that points outside /etc
system "$T/d"; upgrade
echo outside > "$R/x"
printf 'C a.conf\nA ../x\n' > "$B/etc-changes"
run "$R"
ok "path outside /etc: stopped" [ "$rc" = 1 ]
ok "path outside /etc: nothing outside touched" is "$R/x" outside

# --- /boot not mounted
system "$T/e"; upgrade; changes
rm "$R/boot/vmlinuz"
run "$R"
ok "boot not mounted: exit 0" [ "$rc" = 0 ]
ok "boot not mounted: left alone" is "$R/boot/initramfs" new
ok "boot not mounted: says so" has "not mounted"

# --- a copy named by hand
system "$T/f"; upgrade; changes
rm "$U/before"
run "$R" "$B"
ok "copy given as an argument: exit 0" [ "$rc" = 0 ]
ok "copy given as an argument: usr back" is "$R/usr/bin/busybox" old

echo "$pass passed, $fail failed"
[ "$fail" = 0 ]
