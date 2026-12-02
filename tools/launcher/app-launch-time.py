#!/usr/bin/python3
"""Time apps from start to their first frame, from the Wayland protocol log.

  app-launch-time.py [RUNS] CMD...      e.g. gnome-calculator kgx

For each app: start it in the user's session with WAYLAND_DEBUG=1 and note
  connect: its first Wayland message (libraries loaded, toolkit started)
  frame:   its first commit of a buffer to a mapped toplevel (first frame)
then close it. Times are from the moment it was started. Run as the user.
"""
import os, re, subprocess, sys, time, signal
runs = int(sys.argv[1]) if sys.argv[1].isdigit() else 1
cmds = sys.argv[2:] if sys.argv[1].isdigit() else sys.argv[1:]
env = dict(os.environ, WAYLAND_DEBUG="1", XDG_RUNTIME_DIR="/run/user/10000", WAYLAND_DISPLAY="wayland-0",
           DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/10000/bus", GDK_BACKEND="wayland")
for cmd in cmds:
    for r in range(runs):
        t0 = time.monotonic()
        p = subprocess.Popen(cmd.split(), env=env, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True, bufsize=1)
        first = frame = None; attached = False; toplevel = False
        deadline = t0 + 25
        os.set_blocking(p.stderr.fileno(), False)
        buf = ""
        while time.monotonic() < deadline and frame is None:
            try:
                chunk = p.stderr.read()
            except Exception:
                chunk = None
            if chunk:
                buf += chunk
                lines = buf.split("\n"); buf = lines[-1]
                for l in lines[:-1]:
                    now = time.monotonic() - t0
                    if first is None and ("->" in l or "wl_display" in l):
                        first = now
                    if "xdg_wm_base" in l and "get_xdg_surface" in l or "xdg_surface" in l and "get_toplevel" in l:
                        toplevel = True
                    if toplevel and ".attach(" in l and "wl_buffer" in l:
                        attached = True
                    if attached and ".commit()" in l:
                        frame = now; break
            else:
                if p.poll() is not None: break
                time.sleep(0.005)
        p.send_signal(signal.SIGTERM)
        try: p.wait(3)
        except Exception: p.kill()
        print("%-22s run %d: connect %s s, first frame %s s" % (cmd.split()[0], r + 1,
              "%.2f" % first if first is not None else "-", "%.2f" % frame if frame is not None else "none in 25 s"), flush=True)
        time.sleep(1.5)
