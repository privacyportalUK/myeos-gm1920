#!/usr/bin/python3
"""Render MyeOS's launcher in an off-screen copy of the shell and capture it.

  dbus-run-session -- python3 shot.py LAUNCHER.js OUTDIR [STEPS]

Starts gnome-shell headless on a virtual monitor the size of the phone's
screen (1440x3120 at scale 3.75), with the launcher code taken from
LAUNCHER.js in place of the installed one, opens the overview and saves
screenshots through the shell's own screenshot service. Runs on a D-Bus
session of its own with settings kept in memory, so the phone's real session
and the user's settings are not touched.

Without STEPS it captures the top, the middle and the bottom of the list.
STEPS is a file with one step per line:

  shot NAME      save OUTDIR/NAME.png
  js CODE        run CODE in the shell; $L is the launcher
  print CODE     the same, and print what it gives
  sleep SECONDS

FAKE_APPS=1 adds an app with a name too long for the screen. SHELL_MODE picks
the shell's mode (user, classic), which decides its theme and extensions.
"""
import json
import os
import subprocess
import sys
import time

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

launcher, outdir = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
steps_file = sys.argv[3] if len(sys.argv) > 3 else None
os.makedirs(outdir, exist_ok=True)

# the launcher under test, plus two lines that let this script drive the shell
dev = os.path.join(outdir, ".textLauncher.dev.js")
with open(dev, "w") as f:
    f.write(open(launcher).read())
    f.write("\nif (GLib.getenv('MYEOS_LAUNCHER_DEV'))\n    global.context.unsafe_mode = true;\n")

env = dict(os.environ)
env.update({
    "GSETTINGS_BACKEND": "memory",
    "G_RESOURCE_OVERLAYS": "/org/gnome/shell/ui/textLauncher.js=" + dev,
    "MYEOS_LAUNCHER_DEV": "1",
})
if os.environ.get("FAKE_APPS") == "1":
    share = os.path.join(outdir, ".share")
    os.makedirs(os.path.join(share, "applications"), exist_ok=True)
    with open(os.path.join(share, "applications", "org.myeos.LongName.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Maps and Navigation for Long Walks in the Hills\n"
                "Exec=true\nIcon=application-x-executable\n")
    env["XDG_DATA_DIRS"] = share + ":" + env.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share")
log = open(os.path.join(outdir, "shell.log"), "w")
shell = subprocess.Popen(["gnome-shell", "--headless", "--no-x11", "--wayland-display=wayland-launcher-dev",
                          "--virtual-monitor", "1440x3120", "--mode=" + os.environ.get("SHELL_MODE", "user")],
                         env=env, stdout=log, stderr=log)
bus = Gio.bus_get_sync(Gio.BusType.SESSION)


def call(dest, path, iface, method, args=None, reply=None, timeout=20000):
    return bus.call_sync(dest, path, iface, method, args, reply, Gio.DBusCallFlags.NONE, timeout, None)


def js(code):
    ok, out = call("org.gnome.Shell", "/org/gnome/Shell", "org.gnome.Shell", "Eval",
                   GLib.Variant("(s)", (code,))).unpack()
    if not ok:
        raise RuntimeError("shell said: %s\n  for: %s" % (out, code))
    return json.loads(out) if out else None


def shot(name):
    path = os.path.join(outdir, name + ".png")
    call("org.gnome.Shell.Screenshot", "/org/gnome/Shell/Screenshot", "org.gnome.Shell.Screenshot", "Screenshot",
         GLib.Variant("(bbs)", (False, False, path)))
    print("saved", path)


try:
    for _ in range(100):
        try:
            js("1")
            break
        except Exception:
            if shell.poll() is not None:
                raise SystemExit("the shell stopped; see %s" % log.name)
            time.sleep(0.3)
    else:
        raise SystemExit("the shell did not come up; see %s" % log.name)

    # the phone's scale and the owner's text size
    serial, monitors, _logical, _props = call("org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig",
                                              "org.gnome.Mutter.DisplayConfig", "GetCurrentState").unpack()
    spec, modes, _mprops = monitors[0]
    mode = [m for m in modes if m[6].get("is-current")][0]
    call("org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig", "org.gnome.Mutter.DisplayConfig",
         "ApplyMonitorsConfig",
         GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})",
                      (serial, 1, [(0, 0, 3.75, 0, True, [(spec[0], mode[0], {})])], {})))
    js("new Gio.Settings({schema_id: 'org.gnome.desktop.interface'}).set_double('text-scaling-factor', 0.9)")
    js("new Gio.Settings({schema_id: 'org.gnome.desktop.interface'}).set_string('color-scheme', 'prefer-dark')")
    time.sleep(1.5)
    print("screen:", js("[global.stage.width, global.stage.height, global.display.get_monitor_scale(0)]"))

    L = "Main.overview._overview.controls._appDisplay"
    js("Main.overview.show()")
    time.sleep(1.5)
    js("Main.overview.showApps ? Main.overview.showApps() : null")
    time.sleep(2.0)
    print("launcher:", js(L + ".constructor.name"), "rows:", js(L + "._box.get_n_children()"))

    adj = L + "._scrollView.vadjustment"
    steps = [
        "shot top",
        "js %s.value = (%s.upper - %s.page_size) / 2" % (adj, adj, adj),
        "shot middle",
        "js %s.value = %s.upper" % (adj, adj),
        "shot bottom",
    ]
    if steps_file:
        steps = [l.strip() for l in open(steps_file) if l.strip() and not l.startswith("#")]
    for step in steps:
        what, _, arg = step.partition(" ")
        arg = arg.replace("$L", L)
        if what == "shot":
            time.sleep(0.6)
            shot(arg)
        elif what == "js":
            # what the code gives is not wanted, and may not be printable
            js(arg + "\n;null")
        elif what == "print":
            print(" ", arg[:60], "->", js(arg))
        elif what == "sleep":
            time.sleep(float(arg))
        else:
            raise SystemExit("unknown step: " + step)
finally:
    shell.terminate()
    try:
        shell.wait(10)
    except subprocess.TimeoutExpired:
        shell.kill()
