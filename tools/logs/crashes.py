#!/usr/bin/env python3
"""crashes.py [JOURNAL_DIR]: one line for each crash the journal knows of (systemd-coredump's records).

For each: when, the program, the signal, how long the system had been up, whether it fell during a stop
of the system or the session (most do: a program that dies while everything around it is being taken
down), and the top of its stack by library. Run as root on the phone. With no directory it reads the
live journal; a journal saved with `journalctl -o export` can be put back in a folder with
`systemd-journal-remote -o DIR/x.journal -` and read from there. docs/FAULTS.md has what it found.
"""
import json, subprocess, re, sys, datetime
D = sys.argv[1] if len(sys.argv) > 1 else None
def j(*args):
    where = ["--directory", D] if D else []
    out = subprocess.run(["journalctl", "-q", *where, "--no-pager", "-o", "json", *args], capture_output=True, text=True).stdout
    return [json.loads(l) for l in out.splitlines() if l.startswith("{")]
dumps = j("MESSAGE_ID=fc2e22bc6ee647b6b90729ab34a250b1")
# when each boot began to stop: logind's request, or systemd's first stop of the session
stops = {}
for e in j("-g", "reboot requested|poweroff requested|System is rebooting|System is powering down|Reached target System (Reboot|Shutdown)|Stopping User Manager for UID|Stopped target GNOME Session|myeos-slot.*switch"):
    b = e["_BOOT_ID"]; t = int(e["__MONOTONIC_TIMESTAMP"])
    stops[b] = min(stops.get(b, t), t)
for e in dumps:
    b = e["_BOOT_ID"]; t = int(e["__MONOTONIC_TIMESTAMP"]) / 1e6
    comm = e.get("COREDUMP_COMM", "?"); sig = e.get("COREDUMP_SIGNAL_NAME", "?")
    when = datetime.datetime.fromtimestamp(int(e["__REALTIME_TIMESTAMP"]) / 1e6, datetime.timezone.utc).strftime("%d %b %H:%M")
    s = stops.get(b)
    rel = "no stop seen in that boot" if s is None else ("%.1f s after the stop began" % (t - s / 1e6) if t >= s / 1e6 else "%.0f s before any stop" % (s / 1e6 - t))
    msg = e.get("MESSAGE", "")
    if isinstance(msg, list): msg = bytes(msg).decode("utf8", "replace")
    frames = re.findall(r"#\d+\s+0x[0-9a-f]+ (\S+) \(([^)]*)\)", msg)
    mods = []
    for fn, mod in frames[:7]:
        m = mod.split(" + ")[0]
        label = (fn + "@" if fn != "n/a" else "") + m
        if not mods or mods[-1] != label: mods.append(label)
    print("%s  %-16s %-7s up %6.0f s  %-32s | %s" % (when, comm, sig, t, rel, " < ".join(mods)[:150]))
