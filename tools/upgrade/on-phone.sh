#!/bin/sh
# on-phone.sh: the phone's side of upgrade.sh, which copies this folder's files over and runs this as
# root on MyeOS Linux (docs/UPGRADE.md has the procedure):
#
#   plan [--refresh]   what an upgrade would change and what stops it. Changes nothing but its own notes;
#                      --refresh fetches the repositories' package lists first, as apk update does
#   trial [--keep]     the whole upgrade on a copy of /usr, /etc and /boot, the packages' scripts
#                      included, and what it changed. The running system is not touched. Downloads the
#                      packages into apk's cache, where `apply` finds them. --keep leaves the copy
#   apply              copies /usr, /etc and /boot aside (the way back, rollback.sh), then upgrades the
#                      running system to exactly what the last trial installed, from the cache
#   check              after the restart that follows: what fails, what the upgrade replaced
#   status             where an upgrade stands, and what is kept on the phone for it
#   clean [--yes]      lists the trial and the copies of earlier upgrades; --yes deletes them
#   start STEP ...     STEP in the background as a systemd unit (myeos-upgrade-STEP), where a dropped
#                      connection does not end it
#   follow STEP [LINE] its output from LINE on, until it has ended; exits with its exit code
#
# Everything it keeps is in /var/lib/myeos-upgrade. It never refreshes the package lists by itself and
# never writes boot_a.
set -u
B=${MYEOS_UPGRADE_DIR:-/var/lib/myeos-upgrade}
T=$(cd "$(dirname "$0")" && pwd)
W=$B/work
R=$B/trial
OLD=99999999	# minutes: apk takes the package lists as they are; only `plan --refresh` fetches new ones
DB=/lib/apk/db/installed

say() { printf '%s\n' "$*"; }
stop() { printf 'STOPPED: %s\n' "$*"; exit 1; }
apk_() { apk --interactive=no --progress=no "$@"; }

[ "$(id -u)" = 0 ] || stop "run it as root"
mkdir -p "$W" || stop "cannot make $W"
# without the names of the packages MyeOS builds itself, nothing would guard them
[ -s "$T/keep-origins" ] || stop "$T/keep-origins is missing: run this through upgrade.sh, which writes it"

# ------------------------------------------------------------------ what apk would do

sim() { # [apk options]: $W/sim.out as apk printed it, $W/sim.list as sorted "kind name old new" lines
	apk_ upgrade --simulate --cache-max-age $OLD "$@" > "$W/sim.out" 2>&1
	simrc=$?
	awk '
		{ sub(/^\( *[0-9]+\/[0-9]+\) /, "") }
		$1 ~ /^(Upgrading|Installing|Purging|Downgrading|Replacing|Reinstalling)$/ {
			old = "-"; new = "-"
			if ($4 == "->") { old = substr($3, 2); new = substr($5, 1, length($5) - 1) }
			else if ($1 == "Purging") old = substr($3, 2, length($3) - 2)
			else new = substr($3, 2, length($3) - 2)
			print $1, $2, old, new
		}' "$W/sim.out" | sort > "$W/sim.list"
	return $simrc
}

kept() { # the lines of sim.list that replace a package MyeOS builds itself (keep-origins, from the
	# repository) with anything but a build put in a folder repository on the phone, which is MyeOS's own
	awk '/^P:/ { p = substr($0, 3) } /^o:/ { print p, substr($0, 3) }' $DB > "$W/origins"
	echo "- -" > "$W/local"
	for d in $(grep '^/' /etc/apk/repositories); do
		tar -xzO -f "$d/$(apk --print-arch)/APKINDEX.tar.gz" APKINDEX 2> /dev/null |
			awk '/^P:/ { p = substr($0, 3) } /^V:/ { print p, substr($0, 3) }' >> "$W/local"
	done
	awk '
		FILENAME == ARGV[1] { keep[$1] = 1; next }
		FILENAME == ARGV[2] { origin[$1] = $2; next }
		FILENAME == ARGV[3] { own[$1 " " $2] = 1; next }
		(($2 in keep) || (($2 in origin) && (origin[$2] in keep))) && !(($2 " " $4) in own)
	' "$T/keep-origins" "$W/origins" "$W/local" "$W/sim.list"
}

to_download() { # "N packages, X MB", from sim.out and the package lists
	sed -n -E 's/^\( *[0-9]+\/[0-9]+\) Downloading (.*)$/\1/p' "$W/sim.out" > "$W/want"
	[ -s "$W/want" ] || { echo "nothing: every package is in apk's cache"; return; }
	for f in /var/cache/apk/APKINDEX.*.tar.gz; do
		tar -xzO -f "$f" APKINDEX 2> /dev/null
		echo
	done | awk -v want="$W/want" '
		BEGIN { while ((getline l < want) > 0) { w[l] = 1; all++ } }
		/^P:/ { p = substr($0, 3) } /^V:/ { v = substr($0, 3) } /^S:/ { s = substr($0, 3) }
		/^$/ { if ((p "-" v) in w) { t += s; delete w[p "-" v] } p = v = s = "" }
		END { printf "%d packages, %.0f MB\n", all, t / 1000000 }'
}

lists_date() {
	f=$(ls -t /var/cache/apk/APKINDEX.*.tar.gz 2> /dev/null | head -n 1)
	[ -n "$f" ] && date -r "$f" '+%-d %B %Y' || echo "no date"
}

route_dev() { ip route show default 2> /dev/null | awk 'NR == 1 { for (i = 1; i < NF; i++) if ($i == "dev") print $(i + 1) }'; }
on_wifi() { case "$(route_dev)" in wlan*) return 0 ;; esac; return 1; }

audit() { # the package files and the configuration changed on this phone, as apk sees them
	nice -n 19 apk audit --system 2> /dev/null > "$W/audit-system"
	nice -n 19 apk audit --backup 2> /dev/null > "$W/audit-backup"
}

copy_boot() { # DEST: /boot's files without its lost+found
	mkdir "$1" || return 1
	for f in /boot/* /boot/.[!.]*; do
		[ -e "$f" ] || continue
		[ "$f" = /boot/lost+found ] || cp -a "$f" "$1"/ || return 1
	done
}

# ------------------------------------------------------------------ plan

plan() {
	if [ "${1:-}" = --refresh ]; then
		say "== fetching the package lists"
		apk_ update 2>&1 | tail -n 8
	fi
	say "== the upgrade, by the package lists of $(lists_date)"
	if ! sim; then
		grep -vE '^\( *[0-9]+/' "$W/sim.out" | head -n 40
		stop "apk finds no way to upgrade (its words are above)"
	fi
	if [ ! -s "$W/sim.list" ]; then
		say "nothing to upgrade"
		rm -f "$B/plan.list"
		return 0
	fi
	awk '{ k[$1]++ } END { for (i in k) printf "%s %d   ", i, k[i]; print "" }' "$W/sim.list"
	say "to download: $(to_download)"
	blocks=0
	kept > "$W/kept"
	if [ -s "$W/kept" ]; then
		say "== STOP: the upgrade would replace packages MyeOS builds itself"
		sed 's/^/  /' "$W/kept"
		say "  (a repository now has a higher version than MyeOS's build: build MyeOS's anew or hold"
		say "  the package at its version, docs/UPGRADE.md)"
		blocks=1
	fi
	say "== files changed by hand on this phone (apk audit, about half a minute)"
	audit
	python3 "$T/report.py" at-risk $DB "$W/audit-system" "$W/audit-backup" "$W/sim.list" || blocks=1
	free=$(df -Pm / | awk 'NR == 2 { print $4 }')
	need=$(($(du -sxm /usr | cut -f1) * 2 + 2000))
	say "== room: $free MB free; a trial and the copy for the way back take about $need MB"
	if [ "$free" -le "$need" ]; then
		say "STOP: not enough room"
		blocks=1
	fi
	on_wifi || say "note: the phone's way out is '$(route_dev)', not Wi-Fi; a trial would download over it"
	cp "$W/sim.list" "$B/plan.list"
	if [ $blocks = 0 ]; then
		say "nothing stops a trial of this upgrade"
	else
		say "this upgrade is stopped by the points marked STOP"
		return 1
	fi
}

# ------------------------------------------------------------------ trial

mounted_under() { awk -v r="$1" '$2 == r || index($2, r "/") == 1 { print $2 }' /proc/mounts; }
trial_unmount() {
	for m in $(mounted_under "$R" | sort -r); do
		umount "$m" 2> /dev/null || umount -l "$m"
	done
}
trial_remove() {
	trial_unmount
	# apk's cache is mounted in the copy: deleting the copy with it still there would empty the cache
	[ -z "$(mounted_under "$R")" ] || stop "something is still mounted under $R; it is not deleted"
	rm -rf "$R"
}

trial() {
	keep=${1:-}
	[ -s "$B/plan.list" ] || stop "no plan: run plan first"
	sim || stop "apk finds no way to upgrade: run plan"
	cmp -s "$W/sim.list" "$B/plan.list" || stop "apk would not do what the plan says (the package lists changed): run plan again"
	kept > "$W/kept"
	[ ! -s "$W/kept" ] || stop "the plan is stopped: it would replace packages MyeOS builds itself (plan says which)"
	if grep -q ' Downloading ' "$W/sim.out"; then
		on_wifi || [ "${ANY_NETWORK:-}" = 1 ] ||
			stop "to download: $(to_download), and the phone's way out is '$(route_dev)', not Wi-Fi (ANY_NETWORK=1 goes on)"
		say "to download over $(route_dev): $(to_download)"
	fi
	rm -f "$B/trial.ok"
	[ ! -e "$R" ] || trial_remove
	trap trial_unmount EXIT INT TERM
	say "== copying /usr, /etc and /boot to $R"
	mkdir -p "$R" && cp -a /usr /etc "$R"/ && copy_boot "$R/boot" || stop "the copy failed"
	for l in bin sbin lib; do
		[ ! -L /$l ] || cp -a /$l "$R"/ || stop "the copy failed"
	done
	mkdir -p "$R/proc" "$R/dev" "$R/sys" "$R/run" "$R/tmp" "$R/root" "$R/home" "$R/mnt" "$R/opt" "$R/srv" \
		"$R/var/cache/apk" "$R/var/lib" "$R/var/log" "$R/var/tmp" || stop "the copy failed"
	chmod 1777 "$R/tmp" "$R/var/tmp"
	# What the packages' scripts see of the running phone: /proc read-only, a /dev with nothing of the
	# phone's in it, an empty /run (no way to reach systemd, udev or D-Bus), no /sys.
	mount --bind /proc "$R/proc" && mount -o remount,ro,bind "$R/proc" &&
		mount -t tmpfs -o mode=755,size=1m tmpfs "$R/dev" &&
		mount -t tmpfs -o mode=755,size=16m tmpfs "$R/run" &&
		mount --bind /var/cache/apk "$R/var/cache/apk" || stop "the copy's mounts failed"
	for n in "null 1 3" "zero 1 5" "full 1 7" "random 1 8" "urandom 1 9" "tty 5 0"; do
		# shellcheck disable=SC2086
		set -- $n
		mknod -m 666 "$R/dev/$1" c "$2" "$3" || stop "mknod"
	done
	ln -s /proc/self/fd "$R/dev/fd"
	# repositories that are folders on the phone (MyeOS's own packages), read-only
	for d in $(grep '^/' /etc/apk/repositories); do
		[ -d "$d" ] || continue
		mkdir -p "$R$d" && mount --bind "$d" "$R$d" && mount -o remount,ro,bind "$R$d" || stop "cannot mount $d in the copy"
	done
	say "== the upgrade, in the copy (apk's own words are in $B/trial.log)"
	apk_ --root "$R" upgrade --cache-max-age $OLD > "$B/trial.log" 2>&1
	rc=$?
	apk_ --root "$R" info -v 2> /dev/null | sort > "$W/trial.packages"
	trial_unmount
	trap - EXIT INT TERM
	tail -n 3 "$B/trial.log"
	# the packages the copy has now against the plan
	apk info -v 2> /dev/null | sort > "$W/live.packages"
	awk '
		FILENAME == ARGV[1] { if ($3 != "-") gone[$2 "-" $3] = 1; if ($4 != "-") come[$2 "-" $4] = 1; next }
		!($0 in gone) { print }
		END { for (p in come) print p }
	' "$B/plan.list" "$W/live.packages" | sort > "$W/planned.packages"
	asplanned=1
	if ! cmp -s "$W/planned.packages" "$W/trial.packages"; then
		asplanned=0
		say "== the copy does not have the packages the plan named:"
		diff "$W/planned.packages" "$W/trial.packages" | grep '^[<>]' | head -n 20
	fi
	[ -s "$W/audit-system" ] || audit
	say "== what the upgrade changed"
	python3 "$T/report.py" trial / "$R" $DB "$W/audit-system" "$B/trial.log" "$T/keep-origins" > "$B/trial-report.txt"
	rrc=$?
	cat "$B/trial-report.txt"
	[ "$keep" = --keep ] || trial_remove
	if [ $rc = 0 ] && [ $rrc = 0 ] && [ $asplanned = 1 ]; then
		cp "$B/plan.list" "$B/trial.ok"
		say "TRIAL PASSED: apk upgraded the copy without an error. Read the points marked LOOK AT, then apply."
	else
		say "TRIAL FAILED (apk exit $rc): the running system is as it was"
		return 1
	fi
}

# ------------------------------------------------------------------ apply

apply() {
	[ -s "$B/trial.ok" ] || stop "no trial has passed: run trial first"
	sim --network=no || stop "apk finds no way to upgrade from its cache: run plan and trial again"
	cmp -s "$W/sim.list" "$B/trial.ok" ||
		stop "apk would not install what the trial installed (the package lists changed since, or packages have left the cache): run plan and trial again"
	for p in /sys/class/power_supply/*; do
		[ "$(cat "$p/type" 2> /dev/null)" = Battery ] || continue
		level=$(cat "$p/capacity" 2> /dev/null || echo 100)
		[ "$level" -ge 30 ] || [ "$(cat "$p/status" 2> /dev/null)" = Charging ] || [ "${ANY_BATTERY:-}" = 1 ] ||
			stop "the battery is at $level % and not charging: plug it in first"
	done
	D=$B/before-$(date +%Y%m%d-%H%M)
	[ ! -e "$D" ] || stop "$D is there already: wait a minute"
	say "== the way back: copying /usr, /etc and /boot to $D"
	audit
	mkdir -p "$D" && cp -a /usr /etc "$D"/ && copy_boot "$D/boot" || stop "the copy failed; nothing was upgraded"
	apk info -v 2> /dev/null | sort > "$D/packages"
	cp "$W/audit-system" "$W/audit-backup" "$B/trial.ok" "$T/rollback.sh" "$D"/ || stop "the copy failed; nothing was upgraded"
	mv "$D/trial.ok" "$D/plan"
	sha256sum < /dev/disk/by-partlabel/boot_a | cut -d' ' -f1 > "$D/boot_a.sha256"
	date '+%-d %B %Y, %H:%M' > "$D/complete"
	ln -sfn "${D##*/}" "$B/before"
	sync
	say "== the upgrade (apk's own words are in $D/apply.log)"
	apk_ upgrade --network=no --cache-max-age $OLD > "$D/apply.log" 2>&1
	rc=$?
	echo $rc > "$D/applied"
	rm -f "$B/trial.ok" "$B/plan.list"
	grep -E '^(ERROR|WARNING)' "$D/apply.log" | head -n 30
	tail -n 2 "$D/apply.log"
	if python3 "$T/report.py" etc-changes "$D/etc" /etc > "$D/etc-changes.new" 2> /dev/null; then
		mv "$D/etc-changes.new" "$D/etc-changes"
		say "/etc: $(grep -c . "$D/etc-changes") files and folders differ from the copy"
	else
		rm -f "$D/etc-changes.new"
		say "note: no list of what changed in /etc could be made; a rollback would put all of /etc back"
	fi
	sync
	if [ $rc = 0 ]; then
		say "UPGRADED. The running programs are still the old ones: restart the phone, then run check."
	else
		say "APK FAILED (exit $rc): the system is part upgraded. Read $D/apply.log; the way back is rollback."
		return 1
	fi
}

# ------------------------------------------------------------------ check

check() {
	D=$(cd "$B/before" 2> /dev/null && pwd -P) || stop "no upgrade has been applied on this phone"
	[ -e "$D/applied" ] || stop "$D has no upgrade applied over it"
	if [ -e "$D/rolled-back" ]; then
		say "the last upgrade ($(cat "$D/complete")) was rolled back on $(cat "$D/rolled-back")"
	else
		say "upgrade over the copy of $(cat "$D/complete"): apk exit $(cat "$D/applied")"
		up=$(awk '{ print int($1) }' /proc/uptime)
		age=$(($(date +%s) - $(date -r "$D/applied" +%s)))
		if [ "$up" -lt "$age" ]; then say "restarted since: yes"; else say "restarted since: NO, the running programs are still the old ones"; fi
	fi
	say "== units that failed"
	systemctl --failed --no-legend --plain 2> /dev/null | awk '{ print "  " $1 } END { if (!NR) print "  none" }'
	say "== packages"
	say "  $(apk info 2> /dev/null | wc -l) installed, $(apk version -l '<' 2> /dev/null | grep -c ' < ') behind the package lists of $(lists_date)"
	apk info -v 2> /dev/null | sort > "$W/now.packages"
	awk '/^P:/ { p = substr($0, 3) } /^V:/ { v = substr($0, 3) } /^o:/ { print p "-" v, substr($0, 3) }' $DB > "$W/versions"
	awk '
		FILENAME == ARGV[1] { keep[$1] = 1; next }
		FILENAME == ARGV[2] { before[$1] = 1; next }
		FILENAME == ARGV[3] { planned[$2 "-" $4] = 1; next }
		($2 in keep) && !($1 in before) && ($1 in planned) { print "  " $1 ": MyeOS\047s own new build, as the plan had it"; next }
		($2 in keep) && !($1 in before) { print "  CHANGED, AND NOT IN THE PLAN: " $1; n++ }
		END { if (!n) print "  the other packages MyeOS builds itself are the ones from before" }
	' "$T/keep-origins" "$D/packages" "$D/plan" "$W/versions"
	say "== files changed by hand before the upgrade and no longer so (apk audit, about half a minute)"
	audit
	sort "$D/audit-system" > "$W/a"
	sort "$W/audit-system" > "$W/b"
	comm -23 "$W/a" "$W/b" | sed 's/^/  /' | head -n 40
	[ -n "$(comm -23 "$W/a" "$W/b")" ] || say "  none"
	say "== MyeOS's units"
	systemctl list-units 'myeos-*' --all --no-legend --plain 2> /dev/null | awk '{ print "  " $1, $3, $4 }'
	[ ! -e /var/lib/myeos-5g/attempts ] || say "  NOTE: /var/lib/myeos-5g/attempts is there: the guard is keeping the 5G modem off"
	say "== modem and network"
	mmcli -m any --output-keyvalue 2> /dev/null |
		awk -F ': *' '$1 ~ /^modem\.generic\.(state|access-technologies\.value\[[0-9]+\]) *$/ { print "  " $1 ": " $2; n++ } END { if (!n) print "  no modem answers" }'
	nmcli -t -f TYPE,STATE dev 2> /dev/null | grep -vE '^(loopback|wifi-p2p):' | sed 's/^/  /'
	say "== SSH"
	myeos-ssh status 2> /dev/null | sed -n '1,2s/^/  /p'
	say "== boot"
	if cmp -s /boot/initramfs "$D/boot/initramfs"; then
		say "  /boot/initramfs: as before the upgrade"
	else
		say "  /boot/initramfs: made anew. boot_a still starts with the old one, which is fine; to bring it"
		say "  up to date, build boot_a's image again (docs/UPGRADE.md, \"The boot image\")"
	fi
	if [ "$(sha256sum < /dev/disk/by-partlabel/boot_a | cut -d' ' -f1)" = "$(cat "$D/boot_a.sha256")" ]; then
		say "  boot_a: as before the upgrade"
	else
		say "  boot_a: written since the copy was made; a rollback does not put it back"
	fi
}

# ------------------------------------------------------------------ status, clean

sizes() { du -sxm "$@" 2> /dev/null | awk '{ printf "  %6d MB  %s\n", $1, $2 }'; }

since() { # COPY: the packages installed, changed or taken off after the upgrade made over that copy. A
	# rollback undoes these as well, because it puts /usr back whole. "After the upgrade" is the copy's
	# package list with the upgrade's plan applied to it.
	[ -s "$1/packages" ] && [ -e "$1/plan" ] || return 0
	apk info -v 2> /dev/null | sort > "$W/now.packages"
	awk '
		function name(p) { sub(/-[0-9][^-]*-r[0-9]+$/, "", p); return p }
		function version(p) { return substr(p, length(name(p)) + 2) }
		FILENAME == ARGV[1] { if ($3 != "-") gone[$2 "-" $3] = 1; if ($4 != "-") after[$2 "-" $4] = 1; next }
		FILENAME == ARGV[2] { copy[name($0)] = version($0); if (!($0 in gone)) after[$0] = 1; next }
		{ now[name($0)] = 1 }
		!($0 in after) {
			n = name($0)
			if (!(n in copy)) print "  " $0 ": installed since; a rollback takes it off"
			else if (copy[n] == version($0)) print "  " $0 ": as in the copy again"
			else print "  " $0 ": the copy has " copy[n] "; a rollback puts that back"
		}
		END {
			for (p in after) {
				n = name(p)
				if (n in now) continue
				if (n in copy) print "  " n ": taken off since; a rollback puts " copy[n] " back"
				else print "  " n ": came with the upgrade and was taken off since"
			}
		}
	' "$1/plan" "$1/packages" "$W/now.packages" | sort
}

status() {
	if [ -s "$B/plan.list" ]; then say "plan: $(grep -c . "$B/plan.list") packages, made $(date -r "$B/plan.list" '+%-d %B %H:%M')"; else say "plan: none"; fi
	if [ -s "$B/trial.ok" ]; then
		say "trial: passed $(date -r "$B/trial.ok" '+%-d %B %H:%M'); apply would install it"
	elif [ -e "$B/trial-report.txt" ]; then
		say "trial: none waiting to be applied (the last report is $B/trial-report.txt)"
	else
		say "trial: none"
	fi
	for s in trial apply; do
		[ ! -e "$B/run-$s.pid" ] || ! kill -0 "$(cat "$B/run-$s.pid")" 2> /dev/null || say "$s is running now"
	done
	if D=$(cd "$B/before" 2> /dev/null && pwd -P); then
		if [ -e "$D/rolled-back" ]; then say "last upgrade: over the copy of $(cat "$D/complete"), rolled back on $(cat "$D/rolled-back")"
		elif [ -e "$D/applied" ]; then
			say "last upgrade: over the copy of $(cat "$D/complete"), apk exit $(cat "$D/applied"); the way back is $D"
			say "packages installed or changed since that upgrade:"
			since "$D" > "$W/since"
			if [ -s "$W/since" ]; then cat "$W/since"; else say "  none"; fi
		else say "a copy of $(cat "$D/complete" 2> /dev/null || echo "an unfinished attempt") with no upgrade over it: $D"; fi
	else
		say "last upgrade: none made with this tool"
	fi
	say "kept in $B:"
	sizes "$B"/before-* "$B"/after-* "$R"
}

clean() {
	latest=$(cd "$B/before" 2> /dev/null && pwd -P)
	set --
	[ ! -e "$R" ] || set -- "$@" "$R"
	for d in "$B"/before-* "$B"/after-*; do
		[ -d "$d" ] || continue
		[ "$d" = "$latest" ] && [ ! -e "$d/rolled-back" ] && continue	# the way back of the last upgrade stays
		set -- "$@" "$d"
	done
	if [ $# = 0 ]; then
		say "nothing to delete"
		[ -z "$latest" ] || say "(the way back of the last upgrade stays: $latest; delete it by hand once it is not wanted)"
		return 0
	fi
	say "to delete:"
	sizes "$@"
	if [ "${CLEAN_YES:-}" != 1 ]; then
		say "nothing deleted: run clean --yes"
		return 0
	fi
	for d in "$@"; do
		if [ "$d" = "$R" ]; then trial_remove; else rm -rf "$d"; fi
	done
	say "deleted"
}

# ------------------------------------------------------------------ in the background

case "${1:-}" in
plan) shift; plan "$@" ;;
trial) shift; trial "$@" ;;
apply) apply ;;
check) check ;;
status) status ;;
clean) [ "${2:-}" != --yes ] || CLEAN_YES=1; clean ;;
start)
	[ $# -ge 2 ] || stop "start STEP"
	step=$2
	case "$step" in trial | apply | plan) ;; *) stop "start is for plan, trial and apply" ;; esac
	for s in trial apply; do
		[ ! -e "$B/run-$s.pid" ] || ! kill -0 "$(cat "$B/run-$s.pid")" 2> /dev/null || stop "$s is running already (follow $s shows it)"
	done
	shift 2
	rm -f "$B/run-$step.rc" "$B/run-$step.pid"
	: > "$B/run-$step.log"
	# As a unit of systemd's own: a process started from an SSH login is ended with that login.
	unit=myeos-upgrade-$step
	systemctl reset-failed "$unit.service" 2> /dev/null
	systemd-run --quiet --collect --unit "$unit" --setenv=MYEOS_UPGRADE_DIR="$B" \
		--setenv=ANY_NETWORK="${ANY_NETWORK:-}" --setenv=ANY_BATTERY="${ANY_BATTERY:-}" \
		sh "$T/on-phone.sh" in-background "$step" "$@" || stop "systemd-run did not start $step"
	i=0
	while [ ! -e "$B/run-$step.pid" ] && [ ! -e "$B/run-$step.rc" ] && [ $i -lt 50 ]; do
		sleep 0.1
		i=$((i + 1))
	done
	[ -e "$B/run-$step.pid" ] || [ -e "$B/run-$step.rc" ] || stop "$step did not start"
	;;
in-background)
	step=$2
	shift 2
	echo $$ > "$B/run-$step.pid"
	sh "$0" "$step" "$@" > "$B/run-$step.log" 2>&1
	echo $? > "$B/run-$step.rc.new"
	mv "$B/run-$step.rc.new" "$B/run-$step.rc"
	rm -f "$B/run-$step.pid"
	;;
follow)
	step=${2:-}
	[ -e "$B/run-$step.log" ] || stop "no $step has been started"
	tail -n "+${3:-1}" -f "$B/run-$step.log" &
	tp=$!
	while [ ! -e "$B/run-$step.rc" ]; do
		if [ ! -e "$B/run-$step.pid" ] || ! kill -0 "$(cat "$B/run-$step.pid" 2> /dev/null)" 2> /dev/null; then
			sleep 2
			[ -e "$B/run-$step.rc" ] || { kill $tp 2> /dev/null; stop "$step is not running and left no result (the phone restarted?)"; }
		fi
		sleep 1
	done
	sleep 1
	kill $tp 2> /dev/null
	exit "$(cat "$B/run-$step.rc")"
	;;
*)
	say "usage: on-phone.sh plan [--refresh] | trial [--keep] | apply | check | status | clean [--yes]"
	exit 2
	;;
esac
