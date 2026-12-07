#!/usr/bin/env python3
"""rescue-serial.py [--timeout SECONDS] [--port DEVICE] 'COMMAND'

Runs one shell command in MyeOS's rescue shell over its USB serial port and prints its output; exits with
the command's exit code. The shell shows the Mac a serial port beside its network (as
/dev/cu.usbmodempostmarketOS*); this is the way in when the network does not come up, as when the phone
entered the shell while the Mac's screen was locked (macOS then makes the serial port but no network
interface, even after it is unlocked). rescue.sh uses it by itself in that case.
"""
import glob, os, re, select, sys, termios, time


def main():
    args = sys.argv[1:]
    timeout, port = 15.0, None
    while args[:1] and args[0] in ('--timeout', '--port'):
        if args[0] == '--timeout':
            timeout = float(args[1])
        else:
            port = args[1]
        args = args[2:]
    if len(args) != 1:
        sys.exit(__doc__)
    cmd = args[0]
    if port is None:
        ports = sorted(glob.glob('/dev/cu.usbmodempostmarketOS*'))
        if not ports:
            sys.exit('no rescue shell serial port (/dev/cu.usbmodempostmarketOS*)')
        port = ports[0]

    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    a = termios.tcgetattr(fd)
    a[0] = a[1] = a[3] = 0                               # raw, no echo
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    a[4] = a[5] = termios.B115200
    termios.tcsetattr(fd, termios.TCSANOW, a)

    def read_for(seconds, until=None):
        buf, end = b'', time.time() + seconds
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], 0.2)
            if r:
                try:
                    buf += os.read(fd, 4096)
                except (BlockingIOError, OSError):
                    pass
                if until and re.search(until, buf):
                    break
        return buf

    # The shell is started on the port at the host's first byte; then wait until it answers.
    for _ in range(3):
        os.write(fd, b'\n')
        read_for(1.5)
        os.write(fd, b'echo __READY__$((40+2))\n')
        if b'__READY__42' in read_for(6, rb'__READY__42'):
            break
    else:
        sys.exit('the rescue shell did not answer on ' + port)
    os.write(fd, b'stty -echo 2> /dev/null\n')          # or the command comes back, wrapped at 80 columns
    read_for(0.7)
    # A newline before the end marker, so that a command ending in "&" stays valid
    os.write(fd, (cmd + '\necho "__RC=$?__"\n').encode())
    out = read_for(timeout, rb'__RC=\d+__')
    os.close(fd)
    text = out.decode(errors='replace').replace('\r', '')
    m = re.search(r'__RC=(\d+)__', text)
    first = cmd.split('\n')[0][:24]
    lines = [l for l in text.split('\n')
             if '__RC=' not in l and (not first or first not in l) and not re.match(r'^(~|/\S*) # ', l)]
    print('\n'.join(lines).strip('\n'))
    if not m:
        sys.exit(f'(no result within {timeout:.0f} s)')
    sys.exit(int(m.group(1)))


if __name__ == '__main__':
    main()
