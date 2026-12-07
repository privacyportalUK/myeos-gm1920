# Performance audit (26 November 2026)

OnePlus 7 Pro 5G, kernel 7.4-rc1 with this repository's patches, GNOME Shell
Mobile 48 on freedreno. Every number below was measured on the phone; the
scripts are simple enough to redo (a virtual touchscreen drags a panel while
frame-done interrupts, shell CPU time and GPU frequency residency are sampled;
app launch is the time from `exec` to the first committed Wayland buffer).

## What was slow, and what fixed it

| Finding | Before | After | Change |
|---|---|---|---|
| Display ran at 60 Hz; the panel does 90 | 60.2 frames/s during a drag | 89.8 frames/s | Kernel patch 0037: the 90 Hz mode is one panel register bit and a different transfer window |
| CPU frequency ramps too slowly for short bursts | Warm launch: Files 1.00 s, Console 0.57 s, Calculator 0.70 s | 0.65 s, 0.42 s, 0.58 s | `CONFIG_UCLAMP_TASK`, `RT_GROUP_SCHED` off, and a 30 % utilization floor for the user session |
| mutter could not boost itself | `sched_setattr failed` logged on every attempt | No failures | Same kernel options |
| GPU faulted, was reset, and lost textures (square corners, missing round buttons) | 4 to 20 translation faults in a login, lock and swipe test | 0, also over a longer soak | Kernel patch 0039: the Adreno 640 reads colour buffers in 64K blocks from the block holding the first byte, so a buffer not starting on a 64K boundary was read from below its start. GPU addresses are now 64K-aligned |
| Nothing voted for CX on behalf of the GPU clock controller | CX had no vote from Linux after `sync_state` | Held at nominal | Device tree (patch 0038). A real gap, but not the cause of the faults |
| UFS link idled in HS-G1 | 1 900 random 4k reads/s | 8 100 | Clock scaling off. This did **not** change app launch times measurably |
| Debug logging left on | About 50 journal lines/s, synced to flash every 2 s | Normal | Debug drop-ins removed |
| Shell animations feel long | Stock durations | 0.75 of stock | `GNOME_SHELL_SLOWDOWN_FACTOR` |

With the governor pinned to `performance` the same launches took 0.63 s, 0.45 s
and 0.55 s, so the 30 % floor recovers almost all of what CPU frequency can
give. A 60 % floor was not measurably better than 30 %.

## Rewriting parts in Rust

The request was to look at rewriting parts of the system in Rust, with C++ and
Python bindings, for a fivefold speed-up. The measurements do not support that,
and it is better to say so than to start a rewrite:

- **Frames.** The shell already delivers every frame the display asks for
  (60 of 60, now 90 of 90). What limited smoothness was the display mode. At
  90 Hz the shell uses about 85 % of one core and the GPU sits at its top
  frequency, so there is little headroom, but the time goes into Clutter and
  Cogl (C) and GPU work, not into an interpreter that a rewrite would remove.
- **App launches.** Warm launches are CPU-bound and were held back by the
  scheduler, not by the language of anything. A third of the time came back
  from a scheduler setting.
- **A fivefold gain** would need something that is five times too slow today.
  Nothing measured is. The largest single factors found were 1.5x (refresh
  rate) and 1.5x (launch time).

Where Rust is the right tool here:

- **New system services written for MyeOS.** Anything long-running that this
  project adds (a camera pipeline service, an Android container manager, a
  modem helper) should be written in Rust rather than Python or shell: small
  resident memory, no interpreter start-up, memory safety at a trust boundary.
- **Replacing interpreted daemons that run all the time.** `tuned` and
  `tuned-ppd` are Python and cost about 2 s of boot and tens of MB resident;
  `power-profiles-daemon` (C) does the same job. That is a swap, not a rewrite.
- **Not the shell.** GNOME Shell is JavaScript on a C toolkit. A Rust shell is
  a different product (for example a Smithay-based compositor), not a faster
  build of this one, and would discard the phone work already done in it.

## Still open, in order of expected benefit

1. **GPU headroom at 90 Hz.** The GPU is at 585 MHz for most of a drag. The
   panel is 1440x3120; rendering the shell at a lower internal resolution, or
   cutting blur passes, would give headroom. Not measured yet.
2. **Sequential storage speed.** Large reads top out near 180 MB/s, far below
   what this UFS 3.0 part does on Android. Random reads are fine. Cause unknown
   (gear, interconnect votes or inline crypto are the candidates).
3. **Two shells stay resident.** The login screen's shell and its helpers stay
   in memory after login (about 1 GB with the session's own).
4. **Boot.** 16 s (6 s kernel, 10 s userspace); `fwupd` alone takes 11 s of
   wall time in parallel, `msm-modem-uim-selection` 4.5 s.
5. **Services a phone does not need** are running: `fwupd`, `avahi-daemon`,
   `colord`, `udisks2`, GNOME Software in the background. Printing (`cups`)
   was switched off.
6. **Cold launches** (1.1 to 1.7 s) are dominated by reading and linking GTK;
   a preload of the common libraries at login is the usual answer.
7. **Power cost of these changes** has not been measured: 90 Hz, the UFS link
   at full speed, the CX vote and the CPU floor all cost battery, and suspend
   is still disabled.

## Second look, 2 December 2026

The owner found apps slow to open again, and the phone laggy after
unlocking, and suspected the GPU drivers and the launcher.

### What is not slow

| | Measured |
|---|---|
| GPU | GNOME Shell renders on it (GBM renderer, high-priority EGL context); firmware loads (`a630_sqe.fw`, `a640_gmu.bin`); its clock runs from 257 to 585 MHz. GTK's renderer makes no difference (Vulkan, new GL, old GL within noise) |
| Display | 90 Hz (frames 11–13 ms apart); no frame-done or vblank timeouts |
| CPU | all eight cores; schedutil reaches each cluster's top; 1.7 % busy at rest |
| Storage | 611 MB/s reading from a cold cache, up from the 180 MB/s above |
| Caches | icon theme caches current, fontconfig cache present |

Apps reach their first frame in 0.6–1.1 s warm and 0.9–1.7 s cold.
D-Bus activation, as the shell starts many apps, takes 0.3–0.65 s. In the
real session (`tools/launcher/perf-probe.sh`), from the launcher's request:

| App | Window | Launcher gone | First frame |
|---|---|---|---|
| Console | 0.40 s | 0.59 s | 0.60 s |
| Text Editor | 0.51 s | 0.68 s | 0.71 s |
| Calculator | 0.71 s | 0.89 s | 1.03 s |
| Files | 0.81 s | 1.00 s | 1.01 s |
| Settings | 1.19 s | 1.36 s | 1.40 s |

The launcher starts hiding (0.18 s) as soon as the window exists. The
app's first frame mostly lands as that ends, so waiting for it first would
make every launch longer; the launcher is unchanged.

The GPU drivers are the kernel's msm driver and Mesa's freedreno, both open
source, and the time does not go there. The section above on Rust still
holds.

### What was slow, and what changed

**1. The session's CPU floor had gone from GNOME Shell.** The 30 % floor
(uclamp.min 307) is still set on the session's systemd and inherited by
nearly everything. But mutter resets its own main thread to 0 as it starts.
So the shell's UI thread, and every app it starts from the launcher, ran
without the floor. Measured, three runs each:

| App | No floor (as it was) | 30 % floor | Touch boost |
|---|---|---|---|
| Calculator | 0.67 s | 0.58 s | 0.53 s |
| Console | 0.49 s | 0.46 s | 0.44 s |
| Text Editor | 0.64 s | 0.61 s | 0.55 s |

**2. A touch boost, new: `myeos-boost`.** On Android this phone lifts its
clocks the moment the screen is touched; mainline has nothing like it. A
small Rust daemon (standard library only, about 1 MB of memory):
- it reads the touchscreen and the power key;
- on the first event it raises each cluster's clock floor to its maximum
  and the GPU's to 427 MHz, never above the current maximum, so Low Power
  Mode's caps hold;
- 1.5 s after the last touch it puts them back;
- it also puts the 30 % floor back on GNOME Shell's main thread (checked
  every 10 s, not while Low Power Mode is on).

Against no boost, the same launches started 11–19 % sooner (table above).
With the floors at 1.2/1.6/1.6 GHz instead of the maximum, only 1–3 %.
Settings are in `/etc/myeos/boost.conf`. `/run/myeos-boost.sock` boosts as
a touch would; `/run/myeos-boost.state` counts boosts.

**3. Package work at every login, at full priority.** At each login GNOME
Software asks `apk-polkit-server` for the details of hundreds of packages
and wakes fwupd. Both ran at normal priority: 32 s and 11 s of CPU just as
the phone is being used. A drop-in (myeos-power, `background-idle.conf`)
now runs them, and GNOME Software, at nice 19 with idle CPU and disk
scheduling. The file indexer already ran that way. In the 150 s after the
next login all eight cores were 5.8 % busy.

### Seen, not changed

- `iio-sensor-proxy` streams the accelerometer at 26 Hz all the time, for
  rotation: about 2 % of a core.
- The login screen's shell is still resident (item 3 above).
- The 5G modem's start-up (16 s to 51 s after power-on) is not a CPU load:
  its firmware loader used 0.5 s of CPU, and it waits on the modem.
- Whether the shell draws more smoothly during a launch with the boost is
  not settled. Apps that stay alive after their window closes made those
  runs uneven.

New tools: `tools/launcher/app-launch-time.py` (start to first frame, from
the Wayland protocol log); `tools/launcher/perf-probe.sh` and
`perf-probe.js` (in the real session: launches the launcher's way, the
shell's frames for three minutes after a login). The probe loads at a
login, because GNOME Shell keeps an extension's first code until the
session ends.

## Start-up, 4 December 2026

Work on switching between MyeOS and MyeOS Android also made MyeOS start
sooner. Two parts are in `myeos-boost`:

- `99-zz-myeos-partitions.rules`: systemd no longer tracks the 114
  partitions MyeOS does not use (1,324 device units down to 417). About 3 s
  sooner to the login screen.
- `initramfs-functions.sh`: MyeOS's own versions of three of
  postmarketOS's initramfs steps (the key check's one-second sleep, and
  three full `blkid` scans of all 145 block devices). The initramfs takes
  2.6 s instead of 6.05 s, and the login screen's shell was ready at 14.3 s
  after the kernel's start instead of 17.8 s.

The measurements, what is still slow and how `boot_a` is built are in
`docs/MYEOS-ANDROID.md`, "How long a switch takes".

Later the same day the kernel's 1.1 s wait at start-up for the 5G modem's
PCIe link went too (`tools/5g/pcie1-test-image.py --no-link-wait`, in
`boot_a`): `/init` at 0.75 s after the kernel's start instead of 1.79 s,
and the login screen's shell ready at 13.25 s instead of 14.3 s.

On 5 December three more stalls went from MyeOS's start (all in
`myeos-boost`): systemd still received every Android partition's events,
because a udev tag stays once set; the sensor DSP's 3,630-line log flood
kept systemd waiting on journald; and the PMIC clock driver set the clock to
1970 in mid-start, so journald rotated its journal. The login screen's shell
is now ready 11.7 s after the kernel's start (15.3 s that morning).

Later on 5 December: udev's coldplug replays devices only (0.4 s), and the
phone starts straight into the owner's session behind its lock screen
(`docs/SECURITY.md`, "Automatic login, started locked"). The lock screen
then shows at 13.5 to 14.3 s and the desktop is there at once after the
PIN. The session's GNOME Shell needs about 2.3 s more than the login
screen's before it shows anything; that is the next thing to look at.

Profiling the session's GNOME Shell (5 December, `strace` and `/proc`
sampling; GJS here has no profiler): it blocked for 0.25 to 1 s while
libpulse autospawned PulseAudio. `myeos-pulseaudio.service` starts
PulseAudio with the session; the lock screen shows at 13.0 to 13.2 s
instead of 13.5 to 14.3 s.

## GNOME Shell's start, 5 December 2026 (evening)

Timed from inside the shell, without a profiler: its JavaScript copied out
of `libshell`, changed copies with timestamped log lines loaded through
`G_RESOURCE_OVERLAYS`, a heartbeat that logs when the main loop stands
still, and `dbus-monitor` on both buses (`tools/shell/README.md`, with the
full breakdown). The lock screen comes when the shell's main loop first goes
idle after its start, and in the last 1.3 s before that it stood still for
0.1 to 0.6 s at a time.

The largest single stall was `Gio.VolumeMonitor.get()`, called by the
shell's autorun component: 0.37 s, because GIO asks each of GVfs's five
volume monitors whether it is supported, synchronously, and D-Bus started
each one only then, one after another. `myeos-gvfs-early.service` (in
`myeos-boost`) starts them with the session, as `myeos-pulseaudio.service`
does PulseAudio; the call then takes 0.13 s. Over three restarts each, the
shell's own start (its unit to the lock screen) went from 4.26 to 4.56 s to
3.69 to 3.93 s; over nine restarts with it, the lock screen came at 12.73 s
after the kernel's start on average, against 13.44 s.

Looked at and left: the autostart applications and the file indexer (all
off, the shell's start took the same 3.70 s), the image loaders (glycin's
sandboxed loaders are reused), synchronous D-Bus from the shell's
JavaScript (two calls over 10 ms). Still in the shell's own code: the date
menu's calendar rebuilding on its first event change (0.15 to 0.3 s), the
search reloading on the parental controls' first app filter (0.05 to
0.16 s), building the lock screen (0.12 to 0.29 s), and about 1 s of mutter
and GJS before the shell's first JavaScript; changing those means patching
gnome-shell itself.

While measuring, a diagnostic preloaded into the shell made it crash at two
shutdowns, and GNOME then switched all extensions off
(`disable-user-extensions`), so for about 25 minutes the phone ran without
MyeOS's extensions (it still locked at start, through
`myeos-lock-check`). Restored the same evening; the tools' README says to
check it after any such experiment.

## gnome-shell patches for its start, 5 December 2026 (night)

The stalls in the shell's own code that the evening's breakdown found are
now patched in `gnome-shell-mobile` (pkgrel 20, patches 0013 to 0017, all
JavaScript; `tools/shell/README.md` has the table):

- 0013: the date menu's calendar updates its days' event marks in place
  when the events change, instead of rebuilding all 42 day buttons (twice
  during every start, 0.1 to 0.2 s each).
- 0014: the search reloads its remote providers once, at
  `startup-complete`, instead of while the shell starts (0.05 to 0.16 s).
- 0015: the on-screen keyboard is built at `startup-complete` (or as soon
  as the input method asks for it) instead of inside `_initializeUI()`
  (0.25 s). The shell's UI build went from 0.77 s to 0.54 s.
- 0016: extensions load in the order of `enabled-extensions` instead of the
  file system's, so `autolock@myeos` is enabled first (11.3 s after the
  kernel's start instead of after all the others, 13.6 to 13.8 s).
- 0017: the autorun and automount components, which ask GVfs's volume
  monitors synchronously (0.25 to 0.35 s even with the monitors started
  early), are enabled at `startup-complete`, or at the first unlock when
  the session starts locked.

The shell package is built on the Windows PC, so `tools/shell/fixes.sh`
runs the five patched files on the phone through `G_RESOURCE_OVERLAYS`
until it is rebuilt (with a guard that switches them off if the shell
crashes soon after starting). Over six restarts the lock screen came at
12.38 s after the kernel's start on average (12.00 to 12.84 s), against
12.73 s over the nine before; from mutter's "Running GNOME Shell" line to
the lock, 3.33 s on average (median 3.19 s) instead of 3.48 s (median
3.46 s). Less than the work taken out: the main loop stays busy until
about the same time with the rest of the shell's asynchronous set-up,
which the logging method cannot attribute. A sampling profiler (`perf`
and debug symbols, not on the phone) is the next tool for it.

## perf profile of the shell's start, 6 December 2026

`perf` and the matching debug packages (mutter, Mesa, cairo, pango) are on
the phone; `tools/shell/perf-boot.sh` records one boot and
`tools/shell/perf-shell.py` breaks down the session shell's main thread
(`tools/shell/README.md` has the method and the full list). One recorded
start, from systemd starting the shell to the lock, 3.58 s: running 2.20 s,
sleeping 0.58 s, waiting for the disk 0.50 s, waiting for a CPU 0.31 s.

What can still come out of it:

- About 0.5 s of disk waits on the main thread, plus part of the 0.23 s it
  waits for mutter's input thread: files read cold. libwacom's tablet
  database alone costs 0.27 s (618 files read and parsed by mutter, on a
  phone without a tablet).
- About 0.5 s of the running time on the A55 cores or on A76 cores below
  their top clock: the session's CPU floor reaches the shell only after
  its start.
- About 0.15 s of synchronous D-Bus calls to services that are slow to
  answer at that point (the accessibility bus launcher, logind, polkit).

Garbage collection is not a factor (about 10 ms); the 1.1 s of
SpiderMonkey time cannot be broken down further without its symbols.

## The shell's start-up files read in early, 6 December 2026

`myeos-warm` (in `myeos-boost`, with `myeos-warm.service`) records once
which files GNOME Shell reads at its start, and which parts of them (about
1,300 files, 190 MB, mostly libraries). On every later boot it reads them
in from about 5 s after the kernel's start, at idle disk priority, ahead of
the shell's start at about 8.8 s. Over six restarts the lock screen came at
11.66 s after the kernel's start on average, against 12.38 s with the
gnome-shell patches alone. In a boot recorded with perf, the shell's disk
waits went from 495 ms to 7 ms.

`POSIX_FADV_WILLNEED` was not enough: on this kernel it reads at most about
1.25 MB per call. Reading at normal priority made systemd start the shell
about 0.2 s later, because the reads competed with the rest of the boot.
`tools/shell/README.md` has the measurements. Next on the list: the shell
still spends 0.27 s of its start on the A55 cores.

## The shell's start on the big cores, 6 December 2026

A correction to the perf profile above: the session's CPU floor does reach
GNOME Shell before its start, and keeps it through the start. In all 167
boots in the phone's journal, `myeos-boost` never had to put it back before
76 s into the boot. The shell's 0.27 s on the A55 cores came from the
cores all being busy: at 11 to 12 s the rest of the session starts beside
the shell, and all eight cores were 75 to 90 % busy. With no big core free,
the scheduler wakes a task on an idle little core, floor or not.

`myeos-boost` now gives the shell the big cores while it starts. It sees
the shell about 20 ms after systemd starts it. Until the shell goes quiet,
about 1 s after the lock screen, the shell's threads may run only on CPUs 4
to 7, at nice -10. Then everything is put back, and so is ibus, which the
shell starts meanwhile. The settings are `START_*` in
`/etc/myeos/boost.conf`.

Over twelve restarts, the boost off and on in turn, the lock screen came at
11.40 s after the kernel's start with it and 11.65 s without (2.57 s and
2.92 s from the shell's unit start). In a boot recorded with perf, the
shell's main thread spent no time on the A55 cores. `tools/shell/README.md`
has the details.

## SpiderMonkey's Spectre protections, 6 December 2026: not kept

SpiderMonkey's five Spectre protections can be turned off through
`JIT_OPTION_spectre*` environment settings. That made hot loops in `gjs`
11 to 28 % faster, but GNOME Shell's start used only about 20 ms less CPU
(2.40 s against 2.41 s over 22 restarts), with no change in the lock time
beyond its noise. The start runs cold code. Not worth turning off a
protection, and Firefox reads the same settings from the environment, which
the shell passes to the apps it starts. Details in `tools/shell/README.md`.
`myeos-boost` now logs the shell's main-thread CPU time at the end of its
start boost, a steadier measure than the lock time.

## The shell's synchronous D-Bus calls, 6 December 2026

GNOME Shell's main thread slept about 160 ms in synchronous D-Bus calls
during its start. Two changes in `myeos-boost` halve that:
- The accessibility bus starts with the session, instead of on demand when
  the shell first asks for its address (a 50 ms wait).
- polkit-gnome's authentication agent is kept out of the session. This
  gnome-session no longer honours its "not in GNOME" condition, so it ran,
  took 0.24 s of CPU mid shell start, kept polkitd busy as the shell
  registered its own agent, and then failed. It is hidden through a MyeOS
  XDG config directory ahead of `/etc/xdg`.

Over twelve restarts, the shell's unit start to the lock took 2.49 s with
the changes and 2.57 s without. The rest of the wait is mutter's own: about
40 ms because loading logind's properties makes logind walk sysfs for
`OnExternalPower`, and about 15 ms publishing its environment. Those need a
mutter patch; MyeOS does not carry that package. `tools/shell/README.md`
has the details.

## The start before the session shell, 6 December 2026

`tools/boot/trace-boot.sh` traces one boot with the kernel's own tracing from
the moment the root filesystem's `/sbin/init` runs, before systemd. In an
ordinary boot GNOME Shell's unit started 8.7 s after the kernel's start: the
initramfs 2.6 s, systemd's own start 1.4 s, then the units. Three waits on
the way were needless:
- systemd waited 0.22 s, before running anything else, for Flatpak's
  environment generator, and the user manager 50 ms for its user one. Both are
  masked; a line in `environment.d` sets the same data directories.
- `systemd-user-sessions`, which GDM waits for, waited for NetworkManager's
  start (0.35 s) only to remove `/run/nologin`.
- The core dump service (0.32 s) held up sysinit.target.

A systemd generator in `myeos-boost`, `myeos-unit-order`, writes copies of
those units without the two orderings. Over twelve restarts, off and on in
turn, the shell's unit started at 8.32 s instead of 8.84 s and the lock screen
showed at 11.05 s instead of 11.50 s. Still open: udev's replay of the devices
at start, about 6 s of CPU while everything else starts, and systemd's unit
loading. `tools/boot/README.md` has the details.

## systemd's mount rate limit, 6 December 2026

systemd handles at most five changes of the mount table per second and starts
no mount unit while past that; its own mounts at the start pass it within a
quarter of a second, so `/tmp`, `/boot` and systemd-machined's (absent)
container image each waited about a second, and local-fs.target with them.
Found with systemd's debug log for one boot ("held back, waiting for:
var-lib-machines.mount"). `myeos-unit-order` now writes `tmp.mount` without
its wait for the swap, so `/tmp` is mounted before the limit applies, and
masks `var-lib-machines.mount` when there is no image; `/boot` has `nofail`
in `/etc/fstab`. Over twelve restarts local-fs.target came at 4.84 s instead
of 5.80 s, the shell's unit started at 8.02 s instead of 8.24 s and the lock
screen showed at 10.82 s instead of 11.10 s. The rest of the gain is lost to
the CPU, full with udev's replay of the devices from 5.3 s to 7.4 s.
`tools/boot/README.md` has the details.

## udev's replay of the devices, 6 December 2026

At each start udev replays every device through its rules (its "coldplug").
perf put its workers at 6.1 s of CPU from 5 s to 8 s, while everything else
starts: the rules themselves (attribute reads and parent-device walks), and
0.73 s looking up module aliases for devices that already had a driver. Of
the 1,024 devices replayed, 384 are now left out: classes whose devices came
out of `udevadm test` with no effect at all (regulator, power domains, dma,
bdi, thermal, hwmon and others), the amba devices (only the unused CoreSight
modules), and the 32 legacy ptys. MyeOS's copy of `80-drivers.rules` skips
the module lookup for a device that already has a driver; for every such
device the alias named only its own driver or a built-in one. udev's CPU in
the first 42 s went from 9.4 s to 8.1 s; over twelve restarts the shell's
unit started at 8.05 s instead of 8.29 s and the lock screen showed at
10.91 s instead of 11.12 s, both with half the spread. `tools/boot/README.md`
has the details.

## The unused partitions out of udev's replay, 6 December 2026

`tools/boot/udev-events.sh` records every device event of a boot: 1,196 in
the first minute. The rules' own matching turned out to be the small part.
Skipping the 29 rules files that can only act on USB devices, for every
other device, took udev's CPU in a boot from 7.9 s to 7.2 s with every
device's result unchanged, but the lock screen came no sooner (10.83 s
against 10.84 s over twelve restarts), so it was not kept.

The dearest events were the 114 partitions MyeOS does not use: 19 ms of
udev CPU each, 2.1 s together, at every start, though the initramfs's udev
had already set each one up with the same storage rules. And through udev's
watch on them, fwupd, which opens every partition for writing as it starts,
had udev probe all of them again some seconds after the lock screen. They
are no longer replayed: whole disks, the four partitions MyeOS uses and any
block device not on the UFS drive's six units are, in a command of their
own. All 118 partitions keep the same links and properties. Over twelve
restarts udev's CPU in a boot went from 8.1 s to 4.3 s, the shell's unit
started at 7.69 s instead of 7.91 s and the lock screen showed at 10.54 s
instead of 10.72 s. `tools/boot/README.md` has the details.

## fwupd no longer starts with the session, 6 December 2026

GNOME Software's fwupd plugin started the firmware update daemon about 2 s
into every session. fwupd took 8 to 12 s to start at its idle priority and
about 9 s of CPU, a few seconds after the lock screen, to list one device,
the UFS drive, with no update for it. At the owner's choice GNOME Software
now runs without that plugin (a drop-in in `myeos-boost` sets
`GNOME_SOFTWARE_PLUGINS_BLOCKLIST=fwupd` for its unit) and loses its firmware
updates; `fwupdmgr` still starts fwupd on demand. Over a restart fwupd had
not started 75 s into the boot. Nothing changes before the lock screen; the
half minute after it is about 9 s of CPU lighter.

## The initramfs, 6 December 2026

The initramfs took 2.67 s. It replayed all 1,357 devices through udev and
waited for the last one before doing anything else (`udevadm trigger` alone
took 0.9 s, most of it listing the devices), then waited 0.55 s for plymouthd
to put "Loading" on the splash, with most cores idle throughout. Now udev
replays the keys and the screen first and the rest beside the boot; a hook
waits for udev just before the switch to the root filesystem (it never had
to wait more than 0.04 s); the message is sent beside the boot; and the
screen's step waits for the display driver proper, without which one start
in four lost a second. Over twelve starts from memory, the old image and the
new in turn, the initramfs took 1.30 s, GNOME Shell's unit started at 6.31 s
instead of 7.70 s and the lock screen showed at 9.16 s instead of 10.51 s.
Written to `boot_a`, eight ordinary restarts gave 9.22 s on average. Every
device has the same udev properties and links as before; the charge hold
was tried with a pretend 2 % battery. Not tried: the rescue shell with a key
held, and the screen was not looked at. `tools/boot/README.md` has the
details.

## systemd's own start, 7 December 2026

From the switch to the root filesystem to its first job, systemd took 1.05 s:
0.77 s of CPU (0.46 s loading about 470 units, half of it looking for
drop-ins; 0.12 s loading BPF programs to probe for features) and about
0.37 s waiting for the disk for its own program, libraries and unit files,
which it reads one at a time. The initramfs now reads those 506 files
(18 MB) into memory the moment the root filesystem is mounted, just before
it starts systemd. Over sixteen starts from memory, four images in turn,
systemd's first job came 0.49 s after the switch instead of 1.05 s and the
lock screen at 8.68 s instead of 9.24 s; written to `boot_a`, six ordinary
restarts gave 8.54 s on average. Turning the kernel's BPF security module
off gained nothing (what it saves before the first units is lost after),
and neither did taking away the device units of the RAM disks and whole
disks; neither was kept. `tools/boot/README.md` has the details.

## The services' files and the journal's move, 7 December 2026

The same reader now goes on from systemd's files to what the services and
the session open on the way to the shell (a second recorded list, about 2,400
files and 360 MB) and then to the shell's own, in order, one file at a time.
A traced start and four rounds of restarts, each variant in turn, settled its
shape: systemd's files first with no check of the lists in front of them
(the check, 3,700 inodes, cost systemd 0.25 s); one reader, since three had
everything in memory 1.4 s sooner and the lock screen came no sooner (from
about 3 s the boot is short of CPU, six to seven of eight cores busy); and
the shell's list read by it too, since the unit's idle-priority reads were
otherwise held back until it had finished.

The trace also showed journald waiting 0.57 s for the disk: its move of the
early log into the journal file in `/var`, which follows chains all over the
file. It takes 0.07 s just after the file is rotated and 0.6 s shortly
before, more while other files are being read, and sysinit.target waited for
it through `systemd-tmpfiles-setup`. That order is there for a journal
directory that has just been made; `myeos-unit-order` now takes it out once
this machine's journal exists, and the move runs beside the start.

Over five ordinary restarts each, before and after in turn, GNOME Shell's
unit started 3.42 s after the switch to the root filesystem instead of
3.63 s and the lock screen showed 6.35 s after it instead of 6.45 s (8.52 s
after the kernel's start instead of 8.65 s). Half of what is saved before
the shell is lost in the shell's own start, which then runs beside more of
the services' start. The difference at the lock screen is within the spread
of one round; the rounds of four restarts before it gave 0.12 s for the
reader alone and 0.22 s with the journal's order.

One restart that night came up without its USB network link to a locked
Mac. The kernel had registered the USB controller a moment after the
initramfs looked for it (its PHY's probe at 0.79 s, `/init` at 0.73 s), which
the wait for udev, removed on 6 December, used to cover; postmarketOS then
skips the USB network, and the root filesystem's link came up under a random
address. The initramfs now waits for the controller beside the boot and sets
the network up when it comes; a start from a test image that showed the
controller 0.3 s late had the link up, fixed address and all, with the Mac
locked. `tools/boot/README.md` has the details.

## The file indexer after each start, 7 December 2026

GNOME's file indexer (LocalSearch) indexes the whole home folder by default
(`index-recursive-directories` is `$HOME`), and at every start it rechecks
what it has indexed. On the development phone that was 97,934 files and
6,528 folders, 109,647 entries of them in `~/kbuild`, the phone's 2.5 GB
kernel build tree (where the out-of-tree modules are built: `docs/WARP.md`,
`tools/5g`); the owner's own folders held 13 pictures. Rechecking them took
17.7 s of processor time in the indexer's first 30 s, from just after the lock
screen. `~/kbuild` now has a `.trackerignore` (a folder holding one is left
out, `ignored-directories-with-content`); dropping its entries from the index
took 146 s of processor time once. Now 351 files and 80 folders are indexed;
in the first 30 s after a restart of the indexer it uses 1.2 to 1.5 s, and
over four restarts of the phone 1.5 to 1.7 s by 42 s after the kernel's start,
with all eight cores 12 to 14 % busy from 12 to 42 s. The lock screen
(8.41 s on average against 8.52 s) and GNOME Shell's quiet (9.40 s against
9.51 s) hardly moved: the indexer starts just after the lock screen. What it
gains is the processor, and the battery, in the first half-minute of use.

A user's phone has no such tree. A build tree or other bulk data kept in the
home folder of a development phone should hold a `.trackerignore` too.

## The shell's overlays were off from 6 December, 20:18

On 7 December the owner found no apps in MyeOS: the overview's launcher list was empty. The trial
launcher (`tools/launcher/launcher.sh try`) and the shell start-up fixes 0013 to 0017
(`tools/shell/fixes.sh`) are drop-ins that load JavaScript over the installed shell's until the shell
package with them is built, and each has a guard that switches its drop-in off when the shell stops soon
after its start, so that a bad file cannot lock anyone out. On 6 December at 20:18, in a restart made
seconds after a start for these measurements, the shell dumped core as it was stopped, and the fixes'
guard switched the fixes off; the launcher's guard switches its drop-in off at any stop within 30 s of
the shell's start, and the same restarts did that. The installed shell has no text launcher yet, so the
overview had nothing to show.

Both drop-ins are back on, and both guards now leave them alone while the whole system is stopping
(`systemctl is-system-running` says "stopping"). A second fault came to light: both drop-ins set
`G_RESOURCE_OVERLAYS`, and systemd keeps only the last assignment, so with both on, the launcher's
replaced the fixes' and the fixes were not loaded. `tools/shell/merge-overlays.sh` (installed as
`/usr/local/share/myeos/merge-overlays`, run by both tools and both guards) writes a third drop-in,
`60-myeos-overlays.conf`, with every active drop-in's entries in one list.

So every start measured from 6 December 20:18 on, the comparisons of 7 December included, ran without
fixes 0013 to 0017 and with the shell's own start. The comparisons hold (both sides of each ran the same
way); the absolute times will be somewhat lower with the fixes in.

## Leftovers cleared and the journal kept small, 7 December 2026

The root filesystem held 51.0 GB, 31 GB of it left over from the work of the days before. Removed, after
every boot image and the whole journal had been copied to the Mac and checked there: six superseded MyeOS
Android builds in `/var/tmp/myeos-android` (29.5 GB; the installed one, compared byte for byte with slot
B, and the one before it stay), eight older `boot_a` backups (`tools/boot/README.md` lists where they are
now), the animation files from before 3 December, the 178 MB profiling recording of 6 December and the
package cache's files for versions no longer installed. 19.7 GB used afterwards.

The journal was at postmarketOS's 1 GB limit with two and a half days in it. `journald-size.conf`
(`myeos-boost`, installed by hand as `/usr/lib/systemd/journald.conf.d/50-myeos-size.conf`) keeps it to
200 MB: 189 MB and 108 starts were left after the first trim. Start-up times measured before this ran with
the larger journal; journald's move of the early log into it, which grows with the file, has not been
timed again.