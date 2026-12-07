#!/usr/bin/env python3
# switch-fixstream.py STREAM > FIXED: streamed `logcat -v monotonic` lines after Android sets its clock carry a
# constant offset; it is found from boot_progress events, whose value is ms since boot.
import re, sys
lines = open(sys.argv[1], errors='replace').read().splitlines()
off = None
for l in lines:
    m = re.match(r'\s*(-?\d+\.\d+)\s+\d+\s+\d+\s+\w\s+(boot_progress_\w+)\s*:\s*(\d+)', l)
    if m and float(m.group(1)) > 1e6:
        off = float(m.group(1)) - int(m.group(3)) / 1000
        break
for l in lines:
    m = re.match(r'(\s*)(-?\d+\.\d+)(\s.*)', l)
    if m and off is not None and float(m.group(2)) > 1e6:
        l = f'{float(m.group(2)) - off:10.3f}{m.group(3)}'
    print(l)
