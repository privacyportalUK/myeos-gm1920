#!/usr/bin/env python3
"""switch-myeos-stop.py < JOURNAL-JSON: MyeOS's stop at a switch, from that start's journal (journalctl -b N -o json).

The journal ends when journald stops, near the end of the stop; switch-time.sh found a steady 6.7 s from there to
Android's kernel (the rest of the stop and the bootloader). Prints, after the switch command: when the user's service
manager (so the session), ModemManager and the modem's storage service (rmtfs, which stops the modem) had stopped, and
when the journal ends."""
import json, sys

rows = []
for line in sys.stdin:
    try:
        d = json.loads(line)
    except ValueError:
        continue
    m = d.get('MESSAGE')
    if isinstance(m, list):
        m = bytes(m).decode('utf-8', 'replace')
    rows.append((int(d['__MONOTONIC_TIMESTAMP']) / 1e6, m or ''))
t0 = next((t for t, m in rows if 'COMMAND=/usr/bin/myeos-slot switch b' in m), None)
if t0 is None:
    sys.exit('no switch command in this journal')


def at(text):
    return next((f'+{t - t0:.2f}' for t, m in rows if t >= t0 and text in m), '-')


print(f'myeos stop (up {t0:.0f} s at the switch): session (user manager) stopped {at("Stopped User Manager for UID")}, '
      f'ModemManager {at("Stopped Modem Manager")}, rmtfs {at("Stopped Qualcomm remotefs")}, '
      f'journal ends +{rows[-1][0] - t0:.2f} s')
