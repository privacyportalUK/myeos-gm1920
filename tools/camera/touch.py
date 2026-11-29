#!/usr/bin/python3
"""Send touches to the phone's screen through a virtual touchscreen (uinput), the
same path a finger takes. Run as root on the phone.

  touch.py tap X Y              one tap
  touch.py pinch X Y FROM TO    two fingers around X,Y, FROM px apart to TO px apart
Coordinates are screen pixels (1440 x 3120)."""
import fcntl, os, struct, sys, time

W, H = 1440, 3120
EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
BTN_TOUCH = 0x14A
ABS_MT_SLOT, ABS_MT_POSITION_X, ABS_MT_POSITION_Y, ABS_MT_TRACKING_ID = 0x2F, 0x35, 0x36, 0x39
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_ABSBIT, UI_SET_PROPBIT = 0x40045564, 0x40045565, 0x40045567, 0x4004556E
UI_DEV_SETUP, UI_ABS_SETUP, UI_DEV_CREATE, UI_DEV_DESTROY = 0x405C5503, 0x401C5504, 0x5501, 0x5502

fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
for bit in (EV_SYN, EV_KEY, EV_ABS):
    fcntl.ioctl(fd, UI_SET_EVBIT, bit)
fcntl.ioctl(fd, UI_SET_KEYBIT, BTN_TOUCH)
fcntl.ioctl(fd, UI_SET_PROPBIT, 1)  # INPUT_PROP_DIRECT: a touchscreen
for code, top in ((ABS_MT_SLOT, 9), (ABS_MT_TRACKING_ID, 65535), (ABS_MT_POSITION_X, W - 1), (ABS_MT_POSITION_Y, H - 1)):
    fcntl.ioctl(fd, UI_SET_ABSBIT, code)
    fcntl.ioctl(fd, UI_ABS_SETUP, struct.pack("HHiiiiii", code, 0, 0, 0, top, 0, 0, 0))
fcntl.ioctl(fd, UI_DEV_SETUP, struct.pack("HHHH80sI", 0x06, 0x1234, 0x5678, 1, b"myeos-test-touch", 0))
fcntl.ioctl(fd, UI_DEV_CREATE)
time.sleep(1.5)  # the compositor needs a moment to adopt the device

def ev(t, c, v):
    os.write(fd, struct.pack("llHHi", 0, 0, t, c, v))

def syn():
    ev(EV_SYN, 0, 0); time.sleep(0.012)

def down(slot, ident, x, y):
    ev(EV_ABS, ABS_MT_SLOT, slot); ev(EV_ABS, ABS_MT_TRACKING_ID, ident)
    ev(EV_ABS, ABS_MT_POSITION_X, int(x)); ev(EV_ABS, ABS_MT_POSITION_Y, int(y))

def move(slot, x, y):
    ev(EV_ABS, ABS_MT_SLOT, slot); ev(EV_ABS, ABS_MT_POSITION_X, int(x)); ev(EV_ABS, ABS_MT_POSITION_Y, int(y))

def up(slot):
    ev(EV_ABS, ABS_MT_SLOT, slot); ev(EV_ABS, ABS_MT_TRACKING_ID, -1)

cmd = sys.argv[1]
if cmd == "tap":
    x, y = float(sys.argv[2]), float(sys.argv[3])
    down(0, 100, x, y); ev(EV_KEY, BTN_TOUCH, 1); syn()
    time.sleep(0.08)
    up(0); ev(EV_KEY, BTN_TOUCH, 0); syn()
elif cmd == "pinch":
    x, y, a, b = (float(v) for v in sys.argv[2:6])
    down(0, 200, x - a / 2, y); ev(EV_KEY, BTN_TOUCH, 1); syn()
    down(1, 201, x + a / 2, y); syn()
    for i in range(1, 31):
        d = a + (b - a) * i / 30
        move(0, x - d / 2, y); move(1, x + d / 2, y); syn(); time.sleep(0.01)
    time.sleep(0.1)
    up(1); syn(); up(0); ev(EV_KEY, BTN_TOUCH, 0); syn()
time.sleep(0.3)
fcntl.ioctl(fd, UI_DEV_DESTROY)
os.close(fd)
