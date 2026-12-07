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
#   Android -> MyeOS   the way back without the tile (docs/MYEOS-ANDROID.md): the slot request, then
#                      `myeos-slot switch a` and `adb reboot`; MyeOS's kernel start from its uptime over
#                      SSH, its lock screen from its journal.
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

lk=$(ssh -o ConnectTimeout=5 myeos 'loginctl show-session c1 -p LockedHint --value' 2>/dev/null)
[ "$lk" = yes ] || { echo "MyeOS session not locked ($lk): not switching"; exit 1; }

# --- MyeOS -> Android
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

# --- Android -> MyeOS
t1=$(now)
$A shell 'setprop sys.myeos.slot.request "a manual"; /vendor/bin/myeos-slot switch a' > "$OUT/switch-a.txt" 2>&1
t1b=$(now)
$A reboot > /dev/null 2>&1 &
for i in $(seq 1 600); do
	ssh -o ConnectTimeout=2 -o BatchMode=yes myeos true 2>/dev/null && break
	sleep 0.3
done
tm=$(now); upm=$(ssh -o ConnectTimeout=5 myeos 'cut -d" " -f1 /proc/uptime')
km=$(sub "$tm" "$upm")
log "android's slot switch took $(sub "$t1b" "$t1") s; myeos kernel start: $(sub "$km" "$t1") s after it began"
for i in $(seq 1 100); do
	r=$(ssh -o ConnectTimeout=3 myeos 'journalctl -b -q -o short-monotonic | grep -m1 "autolock@myeos: locked" | cut -c2-13' 2>/dev/null)
	[ -n "$r" ] && break
	sleep 1
done
log "myeos lock screen: $r s after its kernel; whole switch $(sub "$km + $r" "$t1") s"
ssh myeos 'python3 /home/user/marks.py 0 | tail -2; journalctl -b -1 -q -o short-monotonic --no-pager | tail -1 | cut -c1-14' >> "$OUT/times.txt"
