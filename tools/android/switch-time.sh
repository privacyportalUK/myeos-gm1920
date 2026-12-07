#!/bin/bash
# switch-time.sh OUTDIR: one round trip, MyeOS -> Android -> MyeOS, timed on the computer's clock, with
# Android's start logs saved in OUTDIR (times.txt, then getprop, events, logcat, the streamed log, dmesg).
#
# Needs MyeOS running with its session locked (it refuses otherwise), SSH to it as `myeos`, and adb
# authorised on Android with rooted debugging on (MyeOS Android is a userdebug build).
#
#   MyeOS -> Android   `myeos-slot switch b` over SSH, as the tile does. Android's kernel start is the
#                      computer's time when adb first answers, less Android's uptime then; Android's own
#                      milestones (boot_progress_*, the boot animation's end) are read from its event log.
#   Android -> MyeOS   the way back without the tile (docs/MYEOS-ANDROID.md): the slot request and
#                      `myeos-slot switch a`, then the restart as the tile does it (`svc power reboot`,
#                      or with REBOOT=adb `adb reboot`); MyeOS's kernel start from its uptime over SSH,
#                      its lock screen from its journal. Android's stop is streamed (stop-*.txt) until
#                      adbd goes, and the moment the phone leaves USB is noted.
#
# Android's log is streamed from the moment adb answers: its buffers lose the early lines during the start,
# and once Android sets its clock, `-v monotonic` times are off by a constant (switch-fixstream.py in the same
# directory takes it out). LOGD_SIZE=16M also enlarges Android's log buffers from the next start on.
set -u
OUT=$1; mkdir -p "$OUT"
A=~/.local/android-platform-tools/platform-tools/adb
now() { python3 -c 'import time; print(f"{time.time():.3f}")'; }
log() { echo "$*" | tee -a "$OUT/times.txt"; }
sub() { python3 -c "print(f'{$1 - $2:.2f}')"; }

# FROM=android: Android is already running (adb root done); only the way back is timed
if [ "${FROM:-myeos}" != android ]; then
# SETTLE=N: wait until MyeOS has been up N s before switching (a switch made just after a start meets
# start-up work still going on)
if [ -n "${SETTLE:-}" ]; then
	up0=$(ssh -o ConnectTimeout=5 myeos 'cut -d. -f1 /proc/uptime')
	[ "$up0" -lt "$SETTLE" ] && sleep $((SETTLE - up0))
	log "switching with MyeOS up $(ssh -o ConnectTimeout=5 myeos 'cut -d. -f1 /proc/uptime') s"
fi
lk=$(ssh -o ConnectTimeout=5 myeos 'loginctl show-session c1 -p LockedHint --value' 2>/dev/null)
[ "$lk" = yes ] || { echo "MyeOS session not locked ($lk): not switching"; exit 1; }

# --- MyeOS -> Android
# MyeOS's battery reading just before (to set Android's first readings against)
ssh -o ConnectTimeout=5 myeos 'for f in /sys/class/power_supply/*/capacity; do echo "$(basename $(dirname $f)) $(cat $f)%"; done | tr "\n" " "' > "$OUT/myeos-battery.txt" 2>/dev/null
t0=$(now)
ssh -o ConnectTimeout=5 myeos 'sync; sudo -n myeos-slot switch b' > "$OUT/switch-b.txt" 2>&1 &
# Android's adb
for i in $(seq 1 600); do
	[ "$($A get-state 2>/dev/null)" = device ] && break
	sleep 0.2
done
[ "$($A get-state 2>/dev/null)" = device ] || { log "no adb from Android after 120 s"; exit 1; }
ta=$(now); up=$($A shell 'cut -d" " -f1 /proc/uptime' 2>/dev/null | tr -d '\r')
ka=$(sub "$ta" "$up")
# the whole log, streamed from now on (Android's own buffers lose early lines during the start)
$A logcat -b all -v monotonic > "$OUT/stream.txt" 2>&1 &
STREAM=$!
log "adb up at $up s after Android's kernel"
log "android kernel start: $(sub "$ka" "$t0") s after the switch command"
for i in $(seq 1 300); do
	[ "$($A shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ] && break
	sleep 0.3
done
sleep 8
kill $STREAM 2>/dev/null
$A root > /dev/null 2>&1; $A wait-for-device; sleep 1
$A shell 'ls -la /data/misc/logd/ 2>&1 | head; getprop | grep -i logpersist' > "$OUT/logd.txt" 2>&1
$A shell getprop > "$OUT/getprop.txt"
$A logcat -b events -d -v monotonic > "$OUT/events.txt" 2>&1
$A logcat -b all -d -v monotonic > "$OUT/logcat.txt" 2>&1
$A shell dmesg > "$OUT/dmesg.txt" 2>&1
$A shell dumpsys battery > "$OUT/battery.txt" 2>&1
$A shell 'ls /data/misc/bootstat/ 2>/dev/null; cat /proc/uptime' > "$OUT/misc.txt" 2>&1
# bigger log buffers from the next start on, so that the early lines survive (put back afterwards)
[ -n "${LOGD_SIZE:-}" ] && $A shell "setprop persist.logd.size $LOGD_SIZE" && log "persist.logd.size set to $LOGD_SIZE"
# Android's milestones, seconds after its kernel's start
python3 - "$OUT" <<'PY' | tee -a "$OUT/times.txt"
import re, sys
d = sys.argv[1]
ev = {}
for l in open(d + '/events.txt', errors='replace'):
    m = re.match(r'\s*(-?\d+\.\d+)\s+\d+\s+\d+\s+\w\s+(\S+)\s*:\s*(\S*)', l)
    if m and m.group(2) not in ev:
        v = float(m.group(1))
        if m.group(2).startswith('boot_progress_') and m.group(3).isdigit():
            v = int(m.group(3)) / 1000
        ev[m.group(2)] = v
keys = ['boot_progress_start', 'boot_progress_preload_start', 'boot_progress_preload_end', 'boot_progress_system_run',
        'boot_progress_pms_start', 'boot_progress_pms_ready', 'boot_progress_ams_ready', 'boot_progress_enable_screen',
        'sf_stop_bootanim', 'wm_boot_animation_done']
print('android, s after its kernel: ' + '  '.join(f'{k.replace("boot_progress_", "")} {ev[k]:.2f}' for k in keys if k in ev))
PY

python3 "$(dirname "$0")/switch-fixstream.py" "$OUT/stream.txt" > "$OUT/fixed.txt"
a=$(grep -m1 -o "initialization done in [0-9.]* ms" "$OUT/fixed.txt"); s=$(grep -m1 -o "StartAudioService took to complete: [0-9]*ms" "$OUT/fixed.txt")
log "audioserver: ${a:-?}; system_server: ${s:-?}"
fi

# --- Android -> MyeOS
# REBOOT=svc (the default) restarts the way the tile does, through PowerManager (Android's orderly
# shutdown, with its animation); REBOOT=adb with `adb reboot`, which goes to init directly.
# Android's log and kernel log are streamed until adbd is stopped, and the Mac watches for the phone
# leaving USB (Android's USB device is "GM1920"), which is about when its kernel restarts.
REBOOT=${REBOOT:-svc}
$A logcat -b all -v monotonic > "$OUT/stop-logcat.txt" 2>&1 &
$A shell dmesg -w > "$OUT/stop-dmesg.txt" 2>&1 &
sleep 1
t1=$(now)
$A shell 'setprop sys.myeos.slot.request "a manual"; /vendor/bin/myeos-slot switch a' > "$OUT/switch-a.txt" 2>&1
t1b=$(now)
upr=$($A shell 'cut -d" " -f1 /proc/uptime' 2>/dev/null | tr -d '\r'); t1c=$(now)
# From the moment the shutdown is asked for (sys.shutdown.requested; sys.powerctl, set when system_server
# hands over to init, cannot be read), every 0.1 s: Android's uptime, whether system_server is still there,
# and the services still running. adbd and logd are kept until init's wait for the others is over.
$A shell 'while [ -z "$(getprop sys.shutdown.requested)" ]; do sleep 0.05; done
	while :; do echo "$(cut -d" " -f1 /proc/uptime) ss=$(pidof system_server) $(getprop | sed -nE "s/^\[init\.svc\.([^]]*)\]: \[(running|stopping|restarting)\]$/\1/p" | tr "\n" " ")"; sleep 0.1; done' > "$OUT/stop-services.txt" 2>&1 &
# BEFORE_REBOOT: a command run on Android as root just before the restart (for trying things)
[ -n "${BEFORE_REBOOT:-}" ] && $A shell "$BEFORE_REBOOT" > /dev/null 2>&1 && log "before the restart: $BEFORE_REBOOT"
if [ "$REBOOT" = adb ]; then $A reboot > /dev/null 2>&1 & else $A shell svc power reboot > /dev/null 2>&1 & fi
tgone=
for i in $(seq 1 1200); do
	ioreg -p IOUSB -w0 | grep -q "GM1920" || { tgone=$(now); break; }
	sleep 0.05
done
for i in $(seq 1 600); do
	ssh -o ConnectTimeout=2 -o BatchMode=yes myeos true 2>/dev/null && break
	sleep 0.3
done
tm=$(now); upm=$(ssh -o ConnectTimeout=5 myeos 'cut -d" " -f1 /proc/uptime')
km=$(sub "$tm" "$upm")
log "android's slot switch took $(sub "$t1b" "$t1") s; myeos kernel start: $(sub "$km" "$t1") s after it began"
# Android's last lines seen, on the Mac's clock (its uptime $upr at the Mac's $t1c)
last() { awk '{t=$1; gsub(/[\[\]]/, "", t); if (t ~ /^[0-9.]+$/ && t+0 < 1e6) l=t} END {print l}' "$1"; }
lk=$(sed -E 's/^\[ *//' "$OUT/stop-dmesg.txt" | last /dev/stdin)
python3 "$(dirname "$0")/switch-fixstream.py" "$OUT/stop-logcat.txt" > "$OUT/stop-fixed.txt" 2>/dev/null
ll=$(last "$OUT/stop-fixed.txt")
rel() { [ -n "$1" ] && python3 -c "print(f'{$1 - $upr:.2f}')" || echo "?"; }
# the services init was still waiting for, and until when (Android's uptime less the restart's moment)
python3 - "$OUT/stop-services.txt" "$upr" <<'PY' | tee -a "$OUT/times.txt"
import sys
up = float(sys.argv[2]); take = None; seen = {}; n0 = 0
for l in open(sys.argv[1], errors='replace'):
    f = l.split()
    if len(f) < 2 or not f[0].replace('.', '').isdigit() or not f[1].startswith('ss='): continue
    t = float(f[0]) - up
    if take is None and f[1] == 'ss=':
        take, n0 = t, len(f) - 2
    if take is not None:
        for s in f[2:]: seen[s] = t
if take is not None:
    late = sorted(((t, s) for s, t in seen.items() if t > take + 0.5), reverse=True)
    print(f"system_server gone (init takes over) at +{take:.2f} s with {n0} services running; still running after +{take + 0.5:.2f} s: " +
          (", ".join(f"{s} (to +{t:.2f})" for t, s in late[:10]) or "none"))
else:
    print("stop-services.txt: system_server never seen gone")
PY
log "stop ($REBOOT): last kernel line seen +$(rel "$lk") s, last log line +$(rel "$ll") s, off USB +$([ -n "$tgone" ] && sub "$tgone" "$t1c" || echo "?") s, myeos kernel +$(sub "$km" "$t1c") s (all after the reboot was asked)"
for i in $(seq 1 100); do
	r=$(ssh -o ConnectTimeout=3 myeos 'journalctl -b -q -o short-monotonic | grep -m1 "autolock@myeos: locked" | cut -c2-13' 2>/dev/null)
	[ -n "$r" ] && break
	sleep 1
done
log "myeos lock screen: $r s after its kernel; whole switch $(sub "$km + $r" "$t1") s"
ssh myeos 'python3 /home/user/marks.py 0 | tail -2; journalctl -b -1 -q -o short-monotonic --no-pager | tail -1 | cut -c1-14' >> "$OUT/times.txt"
# MyeOS's stop at the start of this round trip, from that start's journal (it ends when journald stops)
[ "${FROM:-myeos}" != android ] && ssh myeos 'journalctl -b -1 -q -o json --no-pager --output-fields=MESSAGE' 2>/dev/null |
	python3 "$(dirname "$0")/switch-myeos-stop.py" | tee -a "$OUT/times.txt"
