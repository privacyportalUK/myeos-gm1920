#!/usr/bin/env python3
# Runs one shell command in the initramfs rescue shell (telnet to 172.16.42.1, a root shell with no
# password) and prints its output; exits with the command's exit code. Python 3.9-3.12 (telnetlib).
#
#   rescue-run.py [--timeout SECONDS] 'COMMAND'
#
# Long jobs (the shrink) should be started detached on the phone (setsid ... &) with their output in a
# file, and read back with further short commands: a dropped connection must not stop them halfway.
import re, sys, time, telnetlib

HOST, PORT = '172.16.42.1', 23
args = sys.argv[1:]
timeout = 120.0
if args[:1] == ['--timeout']:
    timeout, args = float(args[1]), args[2:]
if len(args) != 1:
    sys.exit('usage: rescue-run.py [--timeout SECONDS] COMMAND')
cmd = args[0]

t = telnetlib.Telnet(HOST, PORT, timeout=10)
# The login prints the README and loads init_functions.sh; wait until the shell answers
t.write(b'echo __READY__$((40+2))\n')
t.read_until(b'__READY__42', timeout=20) or sys.exit('rescue shell did not answer')
t.read_very_eager()
# The command's own echo carries "$?" literally, so only the real result matches the digits
t.write(('{ ' + cmd + '\n} 2>&1; echo "__RC=$?__"\n').encode())
buf, end = b'', time.time() + timeout
rx = re.compile(rb'__RC=(\d+)__')
while time.time() < end:
    try:
        buf += t.read_some()
    except EOFError:
        break
    if rx.search(buf):
        break
t.close()
text = buf.decode(errors='replace').replace('\r', '')
m = rx.search(buf)
lines = text.split('\n')
# drop the echoed command lines and the end marker
out = [l for l in lines if '__RC=' not in l and not l.startswith(('{ ', '> '))]
print('\n'.join(out).strip('\n'))
if not m:
    sys.exit(f'(no result within {timeout:.0f} s)')
sys.exit(int(m.group(1)))
