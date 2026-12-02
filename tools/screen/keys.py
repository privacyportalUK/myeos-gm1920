#!/usr/bin/python3
"""Press keys on the phone through a virtual keyboard (uinput), as if typed.

  keys.py shift+print      GNOME's "take a screenshot now" (saved to
                           ~/Pictures/Screenshots, with its notice)
  keys.py print            GNOME's screenshot window

Run as root on the phone. Keys are pressed in the order given, then released
in reverse. Only a few named keys: shift, ctrl, alt, super, print, escape.
"""
import fcntl
import os
import struct
import sys
import time

EV_SYN, EV_KEY = 0, 1
UI_SET_EVBIT, UI_SET_KEYBIT = 0x40045564, 0x40045565
UI_DEV_SETUP, UI_DEV_CREATE, UI_DEV_DESTROY = 0x405C5503, 0x5501, 0x5502
KEYS = {"shift": 42, "ctrl": 29, "alt": 56, "super": 125, "print": 99, "escape": 1}

names = sys.argv[1].lower().split("+") if len(sys.argv) > 1 else []
if not names or any(n not in KEYS for n in names):
    sys.exit(__doc__)
if "alt" in names and "print" in names:
    sys.exit("alt+print is the kernel's SysRq key: not sent")

fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
for code in KEYS.values():
    fcntl.ioctl(fd, UI_SET_KEYBIT, code)
fcntl.ioctl(fd, UI_DEV_SETUP, struct.pack("HHHH80sI", 0x06, 0x1234, 0x5679, 1, b"myeos-test-keyboard", 0))
fcntl.ioctl(fd, UI_DEV_CREATE)
time.sleep(1.0)  # for the compositor to take the new keyboard in


def event(etype, code, value):
    t = time.time()
    os.write(fd, struct.pack("llHHi", int(t), int((t % 1) * 1e6), etype, code, value))


def key(code, down):
    event(EV_KEY, code, 1 if down else 0)
    event(EV_SYN, 0, 0)
    time.sleep(0.05)


for n in names:
    key(KEYS[n], True)
for n in reversed(names):
    key(KEYS[n], False)
time.sleep(0.5)
fcntl.ioctl(fd, UI_DEV_DESTROY)
os.close(fd)
