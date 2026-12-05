# Timing GNOME Shell's start without a profiler

GJS on the phone is built without its profiler, and neither perf nor Sysprof
is installed. These scripts time the session shell's start from inside, by
loading changed copies of its JavaScript instead of rebuilding it.

1. **Copy the shell's JavaScript out** of the resources in `libshell`:

       python3 extract-js.py /home/user/shell-js

2. **Make an overlay with log lines** at the start-up steps (and the
   heartbeat and slow-handler logging described in the script):

       python3 shell-trace.py /home/user/shell-js /home/user/shell-overlay

   `gjs -m FILE` on each changed file checks it: an `ImportError` means it
   parsed (the imports cannot resolve outside the shell); a `SyntaxError`
   does not.

3. **Point the session's shell at it.** The session's shell is the user unit
   `org.gnome.Shell@user.service` (mode "user"; not `@wayland`):

       mkdir -p ~/.config/systemd/user/org.gnome.Shell@user.service.d
       printf '[Service]\nEnvironment=G_RESOURCE_OVERLAYS=/org/gnome/shell=/home/user/shell-overlay/org/gnome/shell\n' \
           > ~/.config/systemd/user/org.gnome.Shell@user.service.d/50-myeos-trace.conf
       systemctl --user daemon-reload

   GLib then reads any file present in the overlay in place of the built-in
   one ("Opened file ... as a resource overlay" in the journal). Restart and
   read `journalctl -b -o short-monotonic | grep myeos-t`. Delete the drop-in
   to go back.

4. **Afterwards, check that extensions are still on:**

       gsettings get org.gnome.shell disable-user-extensions    # must be false

   If the shell crashes at a start or a stop, GNOME's
   `org.gnome.Shell-disable-extensions.service` sets it to true, and all of
   MyeOS's extensions (the lock at start, the tiles) silently stop. That
   happened on 5 December 2026 with a diagnostic preloaded into the shell
   (calling `gjs_dumpstack` from a worker thread crashed it at shutdown);
   `gsettings set org.gnome.shell disable-user-extensions false` restores it.

For what lies outside the shell's JavaScript, other tools that worked: the
`sched_process_exec` tracepoint (`/sys/kernel/tracing`, `trace_clock` set
to `mono`) lists every program started during boot; `dbus-monitor --profile`
on both buses, started with the shell, times its D-Bus calls; `strace -k`
prints C stacks (it stops at stripped libraries).

## What it found (5 December 2026)

With MyeOS starting locked, the lock screen comes at `startup-prepared`,
when the shell's main loop first goes idle after its start. Seconds after
the kernel's start, on one start:

| | |
|---|---|
| 8.7 | systemd starts the shell |
| 9.2 to 10.2 | mutter, the display and GJS (before the shell's first JavaScript) |
| 10.2 to 10.7 | the shell's modules load |
| 10.7 to 11.5 | its UI is built (the on-screen keyboard 0.27 s, the panel 0.1 s) |
| 11.5 to 12.8 | MyeOS's extensions load, behind other start-up work |
| 12.9 to 13.1 | the stage is shown, the background drawn, the screen locked |

The main loop stood still for 0.1 to 0.6 s at a time in the last part:

- **0.37 s in `Gio.VolumeMonitor.get()`**, called by the shell's autorun
  component: GIO asks each of GVfs's five volume monitors whether it is
  supported, synchronously, and D-Bus starts each one only then, one after
  another. `myeos-gvfs-early.service` (in `myeos-boost`) starts them with
  the session; the call then takes 0.13 s.
- 0.15 to 0.3 s in the date menu's calendar, rebuilding on its event
  source's first change; 0.05 to 0.16 s in the search, reloading on the
  parental controls' first app filter; 0.12 to 0.29 s in the lock itself.
- NetworkManager answered the shell's first calls only after 0.8 to 0.9 s
  (it is busy starting), and the shell then reads its whole state at once.

Not slow: synchronous D-Bus calls from the shell's JavaScript (two over
10 ms); the image loaders (glycin's sandboxed loaders are reused, three
started); the autostart applications (the welcome app, voicemail, the
second polkit agent, `mpris-proxy`) and the file indexer: with all of them
off, the shell's own start took the same 3.70 s.
