#!/usr/bin/env python3
"""One TCP connection that leaves the phone over mobile data, with its two
directions on standard input and output.

Made to be ssh's ProxyCommand on the computer, so that an ssh session from
the computer to a server of our own crosses the phone's mobile data and
both ends of the connection can be watched:

    ssh -o ProxyCommand='ssh myeos sudo python3 via-mobile.py %h %p LOG' \
        root@SERVER 'head -c 100000000 /dev/urandom' | wc -c

LOG gets a line every half second in which bytes moved (seconds on the
kernel's clock, bytes from the far end so far, bytes to it so far) and, at
the end, how the connection ended: the far end closed it (a FIN), it was
reset, or this end was closed first.

Run as root on the phone (binding a socket to an interface needs it):
    via-mobile.py HOST PORT [LOG]
"""
import os
import select
import signal
import socket
import subprocess
import sys
import time

CHUNK = 256 * 1024
EVERY = 0.5


def mobile_interface():
    out = subprocess.run(["nmcli", "-g", "GENERAL.IP-IFACE", "device", "show", "qrtr0"],
                         capture_output=True, text=True).stdout.strip()
    if not out:
        sys.exit("via-mobile: no mobile data")
    return out


def write_all(fd, data):
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    host, port = sys.argv[1], int(sys.argv[2])
    log = open(sys.argv[3], "w", buffering=1) if len(sys.argv) > 3 else None

    def note(text):
        if log:
            log.write(f"{time.monotonic():.2f} {text}\n")

    # The ssh session that carries this ends the moment the computer has its
    # last byte; wait out the far end's own close all the same, so the log
    # says how the connection ended.
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)

    dev = mobile_interface()
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, dev.encode())
    s.settimeout(20)
    s.connect((host, port))
    s.settimeout(None)
    note(f"connected over {dev}")

    rx = tx = 0
    said = (0, 0)
    last = time.monotonic()
    watch = [0, s]
    end = "this end was closed first"
    closed_at = 0
    try:
        while True:
            ready, _, _ = select.select(watch, [], [], EVERY)
            if 0 not in watch and time.monotonic() - closed_at > 5:
                end = "this end was closed first; the far end did not close within 5 s"
                break
            if s in ready:
                data = s.recv(CHUNK)
                if not data:
                    end = ("the far end closed it (FIN)" if 0 in watch
                           else "this end was closed first, then the far end (FIN)")
                    break
                rx += len(data)
                if 0 in watch:
                    write_all(1, data)
            if 0 in ready:
                data = os.read(0, CHUNK)
                if data:
                    s.sendall(data)
                    tx += len(data)
                else:
                    watch.remove(0)
                    closed_at = time.monotonic()
                    s.shutdown(socket.SHUT_WR)
                    note("this end has no more to send")
            now = time.monotonic()
            if now - last >= EVERY and (rx, tx) != said:
                note(f"{rx} {tx}")
                said, last = (rx, tx), now
    except ConnectionResetError:
        end = "reset"
    except BrokenPipeError:
        end = "this end was closed first"
    note(f"{rx} {tx}")
    note(f"end: {end}")


if __name__ == "__main__":
    main()
