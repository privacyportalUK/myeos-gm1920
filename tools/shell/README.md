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
read after this one, and systemd keeps only the last assignment: until
7 December 2026 these patches were not loaded while it was on. Both now
install `merge-overlays.sh` on the phone, which writes a third drop-in,
`60-myeos-overlays.conf`, with the entries of every one that is on.)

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

## Profiling the start with perf (6 December 2026)

`perf` (7.3.7, Alpine's) is installed on the phone, with the debug packages
that match what is installed: `mutter-mobile-dbg`, `mesa-dbg`, `cairo-dbg`
and `pango-dbg`. GLib's, GJS's and musl's debug packages exist only for
newer builds than the phone has, and SpiderMonkey (`mozjs`) has none, so
those show only their exported functions.

    ./perf-boot.sh arm          # records the next boot, once
    # restart the phone
    ./perf-boot.sh fetch DIR    # the shell's samples and events, as text
    python3 perf-shell.py DIR   # where the main thread's time went

`arm` installs `myeos-perf-boot.service`, which records the whole system
from about 7 s after the kernel's start for 22 s: on-CPU samples with
frame-pointer call graphs, the scheduler's switches (with call graphs, so
a sleep shows what it waits in) and wake-ups, and CPU clock changes, all
timestamped like `journalctl -o short-monotonic`. It then disarms itself;
the recording stays in `/var/lib/myeos-perf/boot.data` (about 180 MB).
GLib, GIO, mutter, St and Mesa keep frame pointers, as does SpiderMonkey's
JIT code, so stacks walk through them; SpiderMonkey's own C++ does not.
DWARF unwinding stops at the first JIT frame, which is where most of the
shell's JavaScript runs while it starts.

What one recorded start showed, from systemd starting the shell (9.09 s) to
the lock (12.67 s; perf's own load made it about 0.3 s later than usual):

| Main thread | ms |
|---|---|
| running | 2203 |
| sleeping (waiting in a poll or on a lock) | 576 |
| waiting for the disk | 495 |
| runnable, waiting for a CPU | 305 |

- **The disk, 0.5 s:** files read for the first time in the boot, through
  `read()` (246 ms) and page faults (241 ms). The largest is libwacom's
  tablet database: mutter reads all 618 tablet description files (3.5 MB)
  in `meta_backend_initable_init()`, 0.17 s waiting for the disk and
  0.10 s parsing, on a phone with no tablet. Then the applications' desktop
  files for the app list (40 ms), GI typelibs (30 ms) and Mesa's driver and
  `drirc` (26 ms).
- **0.23 s waiting for mutter's input thread** to set up libinput: it reads
  udev's device data and compiles the XKB keymap from cold files, and for
  each touch device libwacom queries udev for a whole subsystem.
- **Slow cores:** 128 ms on the Cortex-A55 cores and about 400 ms on the
  A76 cores below their top clock. The shell already has the session's
  `uclamp.min` floor (307, which keeps a task off the A55 cores while the
  big ones have room) during its start: it loses it only later, about a
  minute into the boot. The A55 time comes from every core being busy as
  the rest of the session starts; see "The shell's start on the big cores"
  below.
- **Waiting for a CPU, 0.3 s:** kernel workers, a GJS program and
  `mmsdtng` started with the session, systemd, and the shell's own threads.
- **Synchronous D-Bus calls:** the accessibility bus's address (51 ms, the
  bus launcher is started on demand), logind (48 ms), polkit (33 ms); and
  29 ms for fontconfig's set-up just before the lock.
- **JavaScript:** 1.1 s on CPU in SpiderMonkey code that has no names on
  the phone, 0.14 s linking modules, 0.06 s in promise jobs. Not garbage
  collection: with `JS_GC_PROFILE=0` the start had no major collection and
  about 15 minor ones, some 10 ms together. Without SpiderMonkey's symbols
  or a JIT map, perf cannot say which JavaScript ran.

The shell's other threads: the GDBus worker 209 ms on CPU, the input thread
156 ms, a thread pool 83 ms, SpiderMonkey's helper thread 47 ms.

## The shell's files read in early: myeos-warm (6 December 2026)

The 0.5 s of disk waits above are now gone. `myeos-warm` (a second small
Rust program in `pmaports/main/myeos-boost`, with `myeos-warm.service`)
reads the files the shell needs into the page cache from about 5 s after
the kernel's start, about 4 s before the shell starts:

- **Recording**, on the first boot and whenever a system file in the list
  has changed (after an update; or after `myeos-warm again`): fanotify
  notes every file opened on the root file system until 15 s after the
  shell appears. Then `mincore()` gives which parts of the shell's files
  are in the page cache, which goes to `/var/lib/myeos-warm/shell.list`
  in the order the shell opened them. That came to 1,303 files and 190 MB:
  mostly libraries (LLVM 43 MB, Mesa 17 MB, SpiderMonkey 12 MB, GTK 9 MB),
  then typelibs, udev's hardware database, the wallpaper, ICU's data,
  libwacom's files and the shell's own state. 140 MB of it is first opened
  in the shell's first half-second, and nearly all of it before the lock.
- **Warming**, on every other boot: plain reads of those parts, one
  request at a time, at idle disk priority and `Nice=10`. The shell's
  state and caches in the home folder change at every start and are read
  as they are.

`POSIX_FADV_WILLNEED` and `readahead()` were tried first. Here they read
at most about 1.25 MB per call (the loop device's largest request), so
most of a large library was still read when the shell needed it. Reading
earlier also made systemd start the shell later, because the reads
competed with the rest of the boot; at idle priority they don't.

Over six restarts each, seconds after the kernel's start:

| | Lock screen | Shell unit started | Unit start to lock |
|---|---|---|---|
| Before (patches 0013 to 0017 only) | 12.38 (12.00 to 12.84) | 8.76 | 3.62 |
| `WILLNEED` from about 6.1 s (four restarts) | 11.78 | 8.96 | 2.82 |
| `WILLNEED` from about 5.2 s | 12.09 | 9.05 | 3.04 |
| Plain reads from about 5.2 s | 11.74 (11.50 to 12.10) | 8.94 | 2.80 |
| Plain reads, idle priority (kept) | **11.66** (11.27 to 12.08) | 8.79 | 2.87 |

The reads take until about 8.4 to 9.1 s at idle priority (about 1.5 s at
normal priority). In a boot recorded with perf, the shell's main thread
waited for the disk for 7 ms instead of 495 ms, and for mutter's input
thread for 132 ms instead of 231 ms. libwacom's tablet database cost
0.05 s instead of 0.28 s. From the shell's unit start to the lock took
2.74 s, against 3.58 s in the earlier recorded boot.

What is left in the shell's start, from that boot:
- 0.27 s on the A55 cores: done next, see below.
- 0.25 s waiting for a CPU.
- Synchronous D-Bus calls: logind 48 ms, the accessibility bus 54 ms, polkit 15 ms.
- The JavaScript itself, about 1.3 s.

`myeos-warm status` shows the list. The record boot is slower, because
every file open in the system passes through fanotify; it happens once
after each update.

## The shell's start on the big cores (6 December 2026)

In the boot recorded after `myeos-warm`, the shell's main thread ran on the
prime core until about 10.75 s, then 0.27 s on the A55 cores at 11.0 to
11.5 s. That is when the session's other parts start (the GNOME Settings
Daemon plugins, ibus, the welcome app, Chatty, the voicemail player,
WirePlumber, the shell's GJS D-Bus services): all eight cores were 75 to
90 % busy. The session floor does not help then: with no big core free,
the scheduler wakes a task on an idle little core rather than wait. The
floor itself was there all along. In all 167 boots in the phone's journal,
`myeos-boost` never had to put it back before 76 s into the boot.

`myeos-boost` now has a start boost. During the boot it watches for the
session shell's systemd unit (a directory listing every 20 ms, for 2
minutes at most) and sees the shell about 20 ms after systemd starts it.
From then until the main thread goes quiet (under 20 % of a CPU for 0.5 s,
about 1 s after the lock screen), the shell's threads may run only on CPUs
4 to 7, at nice -10. The threads the shell starts meanwhile inherit that.
The processes it starts (ibus and its helpers) are put back to normal as
they appear, and at the end every thread is. Threads that set their own
priority keep it: the KMS thread stays at nice -15 from rtkit. The settings
are `START_*` in `/etc/myeos/boost.conf`; `START_MS=0` turns it off.

Twelve restarts, the boost off and on in turn, lock screen in seconds
after the kernel's start:

| Start boost | Lock screen | Shell unit start to lock |
|---|---|---|
| Off (6 restarts) | 11.65 (11.48 to 11.98) | 2.92 |
| On (6 restarts) | **11.40** (11.22 to 11.75) | **2.57** |

Five of the six pairs were faster with it. In a boot recorded with perf and
the boost on, the main thread ran 0 ms on the A55 cores (270 ms before):
1.57 s on the prime core and 0.39 s on the other A76 cores. It waited for a
CPU 0.20 s (0.25 s before); its own GDBus thread, now at the same
priority, takes most of that.

`myeos-boost` logs the main thread's CPU time when the boost ends ("its
main thread 2.41 s on a CPU so far"). That is a steadier measure of the
shell's start than the lock time: it varies by about 0.02 s between boots,
the lock time by about 0.15 s.

## SpiderMonkey's Spectre protections: tried, not kept (6 December 2026)

SpiderMonkey 140 reads five `JIT_OPTION_spectre*` settings from the
environment (index masking, object, string and value mitigations, and the
JIT-to-C++ call guard). With all five off, hot JavaScript loops in `gjs` on
the phone ran 11 to 28 % faster (arrays 37 to 33 ms, objects 65 to 49 ms,
strings 31 to 23 ms). Calls into C++ were unchanged.

The shell's start barely changes, though. Over 22 restarts (six with the
settings set for the shell's unit, sixteen without), its main thread used
2.400 s against 2.412 s of CPU. In five alternating pairs it was 18 ms less,
and the lock time showed no difference beyond its noise. The start's
JavaScript is cold code that mostly runs once, where these protections cost
little.

Not kept: 20 ms is not worth turning off a security protection. It would
also need care to ship, because Firefox ESR's `libxul` reads the same five
settings, and the environment passes to every app the shell starts. The
shell would have to clear them from its own environment at once.

## The shell's synchronous D-Bus calls (6 December 2026)

In the boot recorded with the start boost, the shell's main thread slept
159 ms inside synchronous D-Bus calls before the lock screen. Each one,
from the recording's stacks:

| Call | Wait | Why |
|---|---|---|
| Accessibility bus address (`atspi_get_a11y_bus`, from `atk_bridge_adaptor_init`) | 50 ms | The bus is started on demand, by this call |
| logind's Manager object (`meta_dbus_login1_manager_proxy_new_for_bus_sync`, mutter's launcher) | 36-48 ms | The proxy loads every property, and logind takes about 57 ms to work out `OnExternalPower`: it walks sysfs one path component at a time, about 600 system calls |
| polkit agent registration (`shell_polkit_authentication_agent_register`) | 21-40 ms | polkitd is busy with the whole session's start at that moment |
| Mutter publishing its environment (`set_gnome_env`, four calls) | 13-18 ms | One round trip each |

polkitd was also busy because of polkit-gnome's authentication agent.
`postmarketos-ui-gnome-mobile` installs it, and its autostart entry asks not
to run in a GNOME session (`AutostartCondition=GNOME3 unless-session
gnome`). This gnome-session no longer reads that key, so it starts anyway:
0.24 s of CPU at 10.7 to 11.0 s, mid shell start, and then it fails
because the shell's agent is already registered.

Two changes, both in `myeos-boost`:

- The accessibility bus (`at-spi-dbus-bus.service`) starts with the
  session, through a `default.target.wants` link. It is up about 0.45 s
  before the shell starts, and it costs nothing there: the user manager's
  start to the shell's start took 0.43 s with it and 0.44 s without.
- polkit-gnome's agent is kept out of the session.
  `/usr/lib/environment.d/60-myeos-xdg-config.conf` puts
  `/usr/share/myeos/xdg` ahead of `/etc/xdg` in `XDG_CONFIG_DIRS`, and a
  copy of its autostart entry there says `Hidden=true`. polkit-gnome's own
  file is untouched. The other autostart entries (the welcome app, Chatty,
  the voicemail player) start as before.

Twelve restarts, without and with the two changes in turn:

| | Shell unit start to lock (s) | Main thread on CPU (s) |
|---|---|---|
| Without (6) | 2.565 | 2.410 |
| With (6) | **2.490** | 2.398 |

That is 75 ms less, and five of the six pairs were quicker. The lock time
itself varies too much from earlier in the boot (the user manager starts
anywhere from 8.0 to 8.85 s) to show it. In a boot recorded with perf, the
D-Bus waits came to 79 ms instead of 159 ms. The accessibility bus wait
dropped to 11 ms, polkit's proxy waits went away, and its registration took
16 ms instead of 21.

The logind and mutter environment waits (about 50 ms together) are mutter's
own calls. Fixing them means patching mutter: create the logind Manager
proxy without loading its properties, since mutter only calls one method on
it. MyeOS does not carry the mutter package; the phone uses postmarketOS's.

