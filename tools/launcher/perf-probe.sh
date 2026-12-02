#!/bin/sh
# Measure app launches and shell smoothness in the phone's real session, from
# the Mac, with perf-probe.js (see there). The phone must be unlocked with the
# screen on: nothing is drawn otherwise.
#
#   perf-probe.sh in              load the probe into the running shell
#   perf-probe.sh launch ID...    time launching these apps (desktop ids),
#                                 closing each again; prints the results
#   perf-probe.sh overview [N]    time opening the overview N times
#   perf-probe.sh out             take the probe out again
#
# "in" adds the probe to cellular@myeos's installed copy and reloads the
# shell's extensions (by toggling disable-extension-version-validation,
# which reloads every extension from disk); "out" puts the installed copy
# back as the repository has it and reloads again. No login needed.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
PHONE=${PHONE:-myeos}
EXT=/usr/share/gnome-shell/extensions/cellular@myeos
SRC=$HERE/../../pmaports/main/myeos-modem/cellular-extension.js
RUN=/run/user/10000/myeos-perf
SESSION="export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/10000/bus"

reload() {
	ssh "$PHONE" "$SESSION; v=\$(gsettings get org.gnome.shell disable-extension-version-validation);
		gsettings set org.gnome.shell disable-extension-version-validation true; sleep 2;
		gsettings set org.gnome.shell disable-extension-version-validation \$v; sleep 2"
}

send() {
	ssh "$PHONE" "printf '%s\n' '$1' > $RUN/cmd"
}

results() {
	# wait for N new lines in the log
	want=$1
	n=0
	while [ $n -lt 60 ]; do
		got=$(ssh "$PHONE" "wc -l < $RUN/log 2>/dev/null || echo 0")
		[ "$got" -ge "$want" ] && break
		n=$((n + 1)); sleep 1
	done
}

case "${1:-}" in
in)
	tmp=$(mktemp)
	python3 - "$SRC" "$tmp" <<'EOF'
import sys
s = open(sys.argv[1]).read()
s = s.replace("    enable() {\n        this._indicator = new CellularIndicator();\n",
              "    enable() {\n        import('./perf.js').then(m => { this._perf = m; m.start(); }).catch(e => logError(e));\n"
              "        this._indicator = new CellularIndicator();\n", 1)
s = s.replace("    disable() {\n", "    disable() {\n        this._perf?.stop();\n        this._perf = null;\n", 1)
assert "perf.js" in s and "_perf?.stop" in s
open(sys.argv[2], "w").write(s)
EOF
	scp -q "$tmp" "$PHONE:/tmp/cellular-probe.js"
	scp -q "$HERE/perf-probe.js" "$PHONE:/tmp/perf.js"
	rm -f "$tmp"
	ssh "$PHONE" "sudo install -m644 /tmp/cellular-probe.js $EXT/extension.js && sudo install -m644 /tmp/perf.js $EXT/perf.js && rm -f $RUN/log"
	reload
	ssh "$PHONE" "cat $RUN/log 2>/dev/null || echo 'probe did not start'"
	;;
launch)
	shift
	for id in "$@"; do
		before=$(ssh "$PHONE" "wc -l < $RUN/log")
		send "launch $id"
		results $((before + 1))
		ssh "$PHONE" "tail -1 $RUN/log"
		send "close $id"
		sleep 3
	done
	;;
overview)
	for i in $(seq 1 "${2:-3}"); do
		before=$(ssh "$PHONE" "wc -l < $RUN/log")
		send "overview"
		results $((before + 1))
		ssh "$PHONE" "tail -1 $RUN/log"
		sleep 1
	done
	;;
out)
	scp -q "$SRC" "$PHONE:/tmp/cellular-extension.js"
	ssh "$PHONE" "sudo install -m644 /tmp/cellular-extension.js $EXT/extension.js && sudo rm -f $EXT/perf.js"
	reload
	echo "probe out; cellular@myeos is as in the repository again"
	;;
*)
	echo "usage: $0 in | launch ID... | overview [N] | out" >&2
	exit 2
	;;
esac
