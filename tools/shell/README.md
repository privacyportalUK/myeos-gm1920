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

## gnome-shell patches 0013 to 0017 (5 December 2026, later)

What the breakdown above found in the shell's own code is patched in
`pmaports/extra-repos/systemd/gnome-shell-mobile` (pkgrel 20), all in its
JavaScript:

| Patch | Before the lock screen, until now | Now |
|---|---|---|
| 0013 calendar | every change of the event source destroyed and rebuilt all 42 day buttons (twice while starting, 0.1 to 0.2 s each) | the days' event marks are updated in place |
| 0014 search | the remote search providers were reloaded when the search was built and again on the parental controls' first app filter (0.05 to 0.16 s) | reloaded once, at `startup-complete` |
| 0015 keyboard | the on-screen keyboard was built inside `_initializeUI()` (0.25 s) | built at `startup-complete` (0.14 to 0.16 s then), or as soon as the input method asks for it; `KeyboardManager.whenKeyboardBuilt()` for code that needs it |
| 0016 extensionSystem | extensions loaded in the order the file system lists their folders: `autolock@myeos` third, behind a 1 s import | loaded in the order of `enabled-extensions`: `autolock@myeos` first |
| 0017 components | the autorun and automount components asked GVfs's volume monitors whether they are supported, synchronously (0.25 to 0.35 s even with the monitors started early) | enabled at `startup-complete`, or at the first unlock when the session starts locked |

The shell package is built on another machine, so until a build with them
is installed, `fixes.sh install` runs them on the phone: it copies the five
files out of the installed shell, applies the patches on the Mac (the phone
has no `patch`), installs the results in `/usr/local/share/myeos/shell-fixes`
and adds `~/.config/systemd/user/org.gnome.Shell@.service.d/40-myeos-shell-fixes.conf`,
which loads them through `G_RESOURCE_OVERLAYS` from the shell's next start.
A guard there switches it off if the shell crashes or fails within a minute
of its start. `fixes.sh remove` takes it all away; do that once the package
is installed. (`launcher.sh try` sets `G_RESOURCE_OVERLAYS` too, in a drop-in
read after this one: while it is on, these patches are not loaded.)

With the timing overlay on top of the patches (one start each), the shell's
UI build took 0.54 s instead of 0.77 s, `autolock@myeos` was enabled at
11.30 s after the kernel's start instead of after every other extension
(13.6 to 13.8 s), and the stage was shown at 11.99 to 12.06 s instead of
13.64 to 13.87 s.

Without it, over six restarts against the nine with GVfs started early: the
lock screen came at 12.38 s after the kernel's start on average (12.00 to
12.84 s) instead of 12.73 s (12.29 to 13.23 s). Measured from mutter's
"Running GNOME Shell" line, which comes before any of the shell's
JavaScript and so leaves out how soon systemd and mutter got there, the
shell took 3.33 s on average to the lock (median 3.19 s, 3.15 to 3.83 s)
instead of 3.48 s (median 3.46 s, 3.33 to 3.65 s).

That is less than the work taken out of the start, because the main loop
stays busy until about the same time with the rest of the shell's start-up:
blocks of 50 to 150 ms in which no timed callback, signal handler or
synchronous call was slow, most likely the continuations of its
asynchronous set-up (`await` of D-Bus proxies, NetworkManager's client and
the like), which these log lines cannot see. The stage is shown within
40 ms of the last extension being enabled. Going further needs a sampling
profiler (`perf`, with debug symbols for mutter, GJS and SpiderMonkey),
which the phone does not have.
