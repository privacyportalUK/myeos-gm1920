# The start before the session shell

Tools to see what MyeOS does between the kernel's start and GNOME Shell's
start, the part of a switch from MyeOS Android back to MyeOS that comes after
the bootloader. `tools/shell/` covers the shell's own start.

## Tools

- `trace-boot.sh arm`, restart the phone, then `trace-boot.sh fetch DIR`:
  records one boot with the kernel's own tracing (tracefs) from the moment the
  root filesystem's `/sbin/init` runs, before systemd: every scheduler switch
  and wake-up, process start and exit, disk request and CPU clock change, and
  the kernel stack of every wait for the disk. For that boot `/sbin/init` is a
  short shell script that first puts the real `/sbin/init` back (so the next
  boot is normal whatever happens), turns tracing on and runs systemd. Turning
  it on costs a few milliseconds; `perf-boot.sh` in `tools/shell` starts only
  once the local filesystems are up and itself takes about a second to start.
  `arm perf` also runs perf for 10 s from that moment, for call stacks of
  where the CPU time goes.
- `boot-trace.py DIR summary|task|execs|disk`: CPU use per 250 ms on the
  little and big cores and the busiest tasks; one task's runs and waits, who
  woke it and what it waited for on the disk; every program started; disk
  reads by task.
- `udev-events.sh arm|fetch` and `udev-events.py FILE`: every device event of
  a boot, as the kernel sent it and when udev was done with it; counts per
  subsystem and action, events per half second, devices with several events.
- Markers per boot from the journal (the times the kernel and systemd logged
  before journald ran are taken from `_SOURCE_MONOTONIC_TIMESTAMP`, not from
  when journald received them, which `journalctl -o short-monotonic` shows).

## Where the time went (6 December 2026)

Median of eleven ordinary boots, seconds after the kernel's start:

| step | at | took |
|---|---|---|
| kernel starts `/init` (initramfs) | 0.79 | 0.8 |
| initramfs switches to the root filesystem | 3.44 | 2.6 |
| systemd's first message | 3.79 | 0.35 |
| systemd queues its start jobs | 4.91 | 1.1 |
| local filesystems (waits for `/boot`'s device from udev) | 6.13 | 1.2 |
| sysinit.target, basic.target | 6.52, 6.61 | 0.5 |
| GDM starts (after NetworkManager) | 7.13 | 0.5 |
| session c1 (GDM, accountsservice, PAM) | 7.62 | 0.5 |
| user manager ready | 8.32 | 0.7 |
| GNOME Shell's unit starts | 8.74 | 0.4 |

From one traced boot:

- **systemd's own start, 1.4 s from the switch.** PID 1 ran for 0.75 s,
  waited 0.3 s for the disk (cold reads of its libraries and unit files) and
  slept 0.26 s, of which 0.22 s was waiting for Flatpak's environment
  generator (`flatpak --print-updated-env --print-system-only`), which runs on
  its own before the other generators. Replayed in systemd's test mode, loading
  the units takes about 0.4 s of CPU even with everything cached: the time goes
  on looking for drop-ins of every unit in every unit directory.
- **The CPU is full from 5.8 s to 7.4 s**, mostly with udev's replay of the
  devices at start: about 30 udev workers at 0.2 s each, `udevadm` 0.63 s and
  `udevd` 0.54 s, about 6 s of CPU for about a thousand devices, while every
  service starts. The workers run almost no programs (34 `v4l_id`), so it is
  the rules themselves.
- **The chain to the session in that boot:** `/boot`'s loop partition reached
  systemd at 6.41 s, local-fs.target followed; then `systemd-coredumpd`
  (0.32 s, most of it its requirements check) held up sysinit.target; then
  `systemd-user-sessions`, which GDM waits for, waited for network.target,
  that is for NetworkManager's start (0.35 s), only to remove `/run/nologin`.
- **GDM to the session, 0.5 s:** accountsservice starts on demand when GDM
  asks for it; GDM's session worker and GDM then sleep about 0.17 s until a
  timer in accountsservice fires.
- **The user manager, 0.58 s:** the same unit loading as PID 1 (about 0.3 s),
  Flatpak's user environment generator (50 ms), its D-Bus broker.
- **Session to shell, 0.42 s:** many small steps (a login shell reading
  `/etc/profile`, gnome-session's init worker, MyeOS's start-locked, the
  session manager).

## Changed (6 December 2026)

In `myeos-boost` (pkgrel 9, not yet built; installed by hand on the phone):

- `myeos-unit-order`, a systemd generator, writes copies of three of
  systemd's units with one ordering each taken out, into the generator
  directory, where they take the place of the units in `/usr/lib`:
  `systemd-user-sessions.service` no longer waits for network.target, and the
  core dump service no longer comes before sysinit.target (it still starts
  with the system; a crash in the first moments of the start leaves no core
  dump). The copies are made from the installed units at every start, so they
  follow systemd's updates.
- Flatpak's two environment generators are masked
  (`/etc/systemd/*-environment-generators/60-flatpak*` linked to `/dev/null`)
  and `61-myeos-flatpak.conf` in `environment.d` sets the same
  `XDG_DATA_DIRS`. No Flatpak app is installed; their export folders stay in
  the session's data directories, so one installed later still shows.

Over twelve restarts, the changes off and on in turn:

| | without | with |
|---|---|---|
| systemd queues its jobs | 5.01 s | 4.70 s |
| sysinit.target | 6.66 s | 6.21 s |
| GDM starts | 7.25 s | 6.58 s |
| GNOME Shell's unit starts | 8.84 s | 8.32 s |
| lock screen | 11.50 s | 11.05 s |

No unit failed in any of them; GDM now starts before NetworkManager is up, and
mobile data and Wi-Fi came up as before.

## systemd's mount rate limit (6 December 2026)

A boot with systemd's debug log (`--log-level=debug`, from the one-boot init
script) showed local-fs.target "held back, waiting for:
var-lib-machines.mount", until "mount-monitor-dispatch left rate limit
state". systemd handles at most five changes of the mount table per second;
past that it stops starting mount units until the second is over. Its own
mounts at the start (binfmt_misc's automount, hugepages, mqueue, debugfs,
tracefs, FUSE's control filesystem, the remount of `/`, credential
directories) pass five within a quarter of a second, so every mount unit due
in that second waited about a second:

- `/tmp`, which waited for the zram swap and so came just after;
- `/boot`, whose loop partition udev reports in that second;
- `var-lib-machines.mount`, systemd-machined's container image, wanted by
  machines.target, whose condition (`/var/lib/machines.raw` exists) would fail
  at once, but systemd checks the rate limit first.

local-fs.target waited for all three, and sysinit.target, basic.target and
GDM for it. Mounting `/tmp` and `/boot` before systemd (in the one-boot init
script, as the initramfs could) did not help alone, which is how
`var-lib-machines.mount` came up. Now:

- `myeos-unit-order` also writes `tmp.mount` without its wait for the swap, so
  `/tmp` is mounted in the same pass as the API filesystems, before the limit
  applies, and masks `var-lib-machines.mount` when there is no
  `/var/lib/machines.raw`.
- `/boot` has `nofail` in `/etc/fstab` (added by `myeos-boost`'s install
  scripts), so local-fs.target does not wait for it; it is mounted as soon as
  the limit allows, about a second later. Nothing in the start uses it.

Over twelve restarts, against the changes above:

| | before | after |
|---|---|---|
| local-fs.target | 5.80 s | 4.84 s |
| sysinit.target | 6.02 s | 5.67 s |
| GDM starts | 6.42 s | 6.08 s |
| GNOME Shell's unit starts | 8.24 s | 8.02 s |
| lock screen | 11.10 s | 10.82 s |

The gain shrinks along the chain: from 5.3 s to 7.4 s every core is busy,
mostly with udev's replay of the devices.

## udev's replay of the devices (6 December 2026)

perf during a boot (`trace-boot.sh arm perf`) put udev's workers at 6.1 s of
CPU between 5 s and 8 s: reading sysfs attributes and walking up parent
devices for rule matches (1.6 to 1.9 s), looking each device's module alias
up in the module index (0.73 s) before loading any module, loading modules
(0.27 s), blkid (0.29 s). They ran 34 programs in all, so the cost is the
rules themselves: about 130 rules files, among them about 30 with parent
matches no subsystem test guards (ModemManager's USB modem files, udisks2,
libfido2's YubiKey rule), which every device pays once per event.

Two changes, both in `myeos-boost`:

- **384 of the 1,024 replayed devices left out.** Of each device class, every
  device was run through the rules with `udevadm test`: regulator, power
  domains, dma, bdi, thermal, hwmon, workqueue, wakeup, coresight, scsi_device,
  clock events and fourteen smaller classes came out with no database entry,
  link, tag, program or attribute write, and have no module alias, so their
  replay had no effect. The amba devices' only effect was loading the CoreSight
  trace modules, which nothing uses. The 32 legacy BSD ptys are used by
  nothing; their replay made 32 systemd device units and marked each as a
  candidate port for ModemManager. vtconsole stays: its rule restarts
  `systemd-vconsole-setup`. Re-adding these classes at runtime cost 1 to 7 ms
  of udev CPU per device.
- **No module lookup for a device that already has a driver.** MyeOS's copy
  of `80-drivers.rules` (written by `myeos-udev-systemd-rules`, like its copy of
  `99-systemd.rules`) adds `DRIVER!="?*"` to the `kmod load` line. For all 206
  bound devices with an alias, every module the alias names is the device's
  own driver or built into the kernel, so the lookup loaded nothing. A device
  without a driver, as at a real hot-plug, gets its modules as before.

Checked after a restart: the udev database, `/dev` and systemd's device units
differ only by the CoreSight modules and their `cs_etm` device, the 32 pty
units, and numbering that changes from boot to boot. ModemManager found the
modem; mobile data came up at 59 s after the known "Multiple PDN connection"
race at the start, through `myeos-carrier-config`'s reconnect
(`docs/CELLULAR.md`).

udev's CPU in the first 42 s of a boot (its cgroup, workers included): 9.4 s
before, 8.1 s after (two and three boots). Over twelve restarts:

| | before | after |
|---|---|---|
| GDM starts | 6.46 s | 6.28 s |
| GNOME Shell's unit starts | 8.29 s ± 0.25 | 8.05 s ± 0.11 |
| lock screen | 11.12 s ± 0.33 | 10.91 s ± 0.10 |

## What a device event costs, and which ones (6 December 2026)

`udev-events.sh arm`, a restart, then `udev-events.sh fetch` records every
device event of a boot (`udevadm monitor` from just before the replay);
`udev-events.py` counts them. One boot had 1,196 events in its first minute,
953 of them between 5.0 and 6.5 s: 152 block devices added, 149 platform
devices, 97 modules, 71 ttys; and at 19.5 s a second burst, a "change" for
each of the 120 partitions.

**The rules' own matching: measured, and a change not kept.** Re-sending "add"
for 260 devices that no rule acts on (regulators, thermal zones and the like)
costs udev 470 ms of CPU; 130 ms with every rules file masked. No single file
stands out (the dearest, libfido2's YubiKey rule, 37 ms). The 29 files that can
only act on a device on USB (ModemManager's modem tables, libfido2's and
libfprint's lists: about 1,900 rules) cost 110 ms together. Copies of them with
one line at the top, skipping the file for a device with no USB hub above it,
gave every device the same result (`udevadm test` on all 1,329) and took udev's
CPU in a boot from 7.9 s to 7.2 s, but the lock screen came no sooner (10.83 s
against 10.84 s over twelve restarts). Not kept: 29 generated copies of other
packages' rules for nothing one can see.

**The unused partitions were the dearest events.** Of the 151 block devices,
114 are partitions MyeOS does not use (Android's and the bootloader's).
Re-adding them costs udev 19 ms of CPU each, 2.1 s together: blkid, eight to
twelve links each, the device's database entry. The initramfs's udev has
already done all of that, with the same storage rules, and its database and
links carry over to the root filesystem; the rules there added only MyeOS's
own "untracked" mark and udev's watch on the device. And through that watch,
fwupd, which opens every partition for writing as it starts, had udev do all
of them again some seconds after the lock screen (the burst at 19.5 s:
restarting fwupd by hand gives the same 120 events and 3 s of udev CPU).

`udev-trigger-devices.conf` now replays the block devices in a command of
their own: whole disks, the four partitions MyeOS uses (`myeos`, `persist`,
`modem_a`, `modem_b`, by the kernel's partition name) and anything not on
`sda` to `sdf`. The 114 others are left as the initramfs set them up.

Checked after a restart: all 118 partitions on the UFS drive have the same
links and the same properties as before, but for the "untracked" mark; every
other device is the same up to numbering that changes from boot to boot; no
broken link in `/dev/disk`; the modem, Wi-Fi and mobile data came up. A boot
now has 966 events, 6 of them block changes. Over twelve restarts:

| | before | after |
|---|---|---|
| udev's CPU in the first 45 s | 8.1 s | 4.3 s |
| GDM starts | 6.13 s | 5.94 s |
| GNOME Shell's unit starts | 7.91 s ± 0.27 | 7.69 s ± 0.12 |
| lock screen | 10.72 s ± 0.31 | 10.54 s ± 0.13 |

One consequence: udev no longer notices by itself when one of those
partitions is written (it had no use for the news: MyeOS's tools that write
them read the partition directly with `blkid`). `udevadm trigger` on the
partition does it by hand.

## fwupd no longer starts with the session (6 December 2026)

GNOME Software's fwupd plugin asked for the firmware update daemon as GNOME
Software started, about 2 s into the session. fwupd then took 8 to 12 s to
start at its idle priority and about 9 s of CPU, a few seconds after the lock
screen, to list one device, the UFS drive, with no update for it (its
catalogue from LVFS had never been fetched on this phone). The owner chose to
stop it. A drop-in for GNOME Software's user unit
(`gnome-software.service.d/60-myeos-no-fwupd.conf` in `myeos-boost`) sets
`GNOME_SOFTWARE_PLUGINS_BLOCKLIST=fwupd`; the unit is also what D-Bus starts
GNOME Software through. fwupd itself is untouched: `fwupdmgr`, or anything
else that asks for it, still starts it. GNOME Software loses its firmware
updates.

Checked: with GNOME Software restarted by hand, and then over a restart of the
phone, fwupd had not started 75 s into the boot; GNOME Software was running,
no unit had failed. It changes nothing before the lock screen; it takes about
9 s of CPU and fwupd's 24 MB out of the first half minute after it.

## The initramfs (6 December 2026)

The trace tools above start with systemd; for the initramfs, a test image
with marks in the kernel log and `udevadm monitor` writing to `/run` (which
the root filesystem keeps) was started from memory with `fastboot boot`.
From `/init` at 0.71 s to the switch at 3.48 s:

| step | took |
|---|---|
| udevd, then `udevadm trigger` for every device | 0.93 s |
| `udevadm settle` | 0.35 s |
| USB network, framebuffer mode | 0.26 s |
| plymouthd and its first message | 0.55 s |
| charge hold, key check, the MyeOS disk's loop device | 0.19 s |
| filesystem check and mount | 0.39 s |

`udevadm trigger` listed the 1,357 devices for 0.65 s before it sent the first
event; udev then handled 1,390 events (the block devices twice in that boot:
the UFS drive's units appeared just after udevd started, and were replayed
again). The other steps waited for all of it and for plymouthd's answer, with
most cores idle.

`initramfs-functions.sh` (`myeos-boost`) now has its own `setup_udev`,
`setup_framebuffer` and `splash_set_message`:

- udev replays the input devices and the screen first (the key check reads
  the keys' event nodes, which need the evdev module); the block devices and
  the platform, i2c and spmi buses (whose devices load the touchscreen's and
  the PMIC clock's modules) are replayed beside the boot.
- `hooks-cleanup/90-myeos-udev-settle.sh` waits for udev just before udevd is
  stopped for the switch, and logs how long: 0.00 to 0.04 s in twenty starts.
  If the replay never finished it replays everything, as postmarketOS does.
  As a second net, the root filesystem's udev step replays any block device
  udev has not set up (`--initialized-nomatch`; none so far).
- The splash's message is sent beside the boot. The charge hold's hook
  (`myeos-power`) waits for it to land before showing its own.
- The screen's step waits until `fb0` is no longer the kernel's simple
  framebuffer. Without that, one start in four lost about a second: the step
  came just before the display driver took the screen over (about 0.95 s).

Twelve starts from memory, the old image and the new in turn:

| | before | after |
|---|---|---|
| `/init` to the switch to systemd | 2.67 s ± 0.08 | 1.30 s ± 0.05 |
| GNOME Shell's unit starts | 7.70 s ± 0.08 | 6.31 s ± 0.04 |
| lock screen | 10.51 s ± 0.09 | 9.16 s ± 0.07 |

Then written to `boot_a`; eight ordinary restarts: the lock screen at 9.22 s on
average (8.95 to 9.59), no unit failed, 119 partition labels each time. Every
device's udev properties and links are as before (151 block devices and 960
others compared). The charge hold was tried with a pretend 2 % battery
(`/etc/myeos/charge-hold.test` in a test image): it held from 1.2 s, showed
its message after "Loading", and went on after the test's 4 s.

The key check for the rescue shell now comes about 1.3 s after the kernel's
start instead of 3 s, and the owner's Volume Up was missed. The shell now
opens on a restart in the bootloader's recovery mode (`myeos-rescue` on the
phone, `tools/slot/rescue.sh enter` from the computer), with `linux` in it to
go on into MyeOS: `docs/MYEOS-ANDROID.md`, "Getting into the rescue shell".
The screen was not looked at during these starts.

## systemd's own start (7 December 2026)

From the switch to the root filesystem to systemd's first job took 1.05 s.
With perf recording before systemd started (`trace-boot.sh arm perf` holds
systemd back until perf is ready), PID 1 used 0.77 s of CPU in it:

| what | CPU |
|---|---|
| dynamic linking, mounts, module set-up, before its first message | 0.10 s |
| loading BPF programs to probe for features (60 ms of it reading the kernel's type information) | 0.12 s |
| reading `/proc/PID/stat` of every kernel thread as it sets its control groups up | 0.06 s |
| loading about 470 units: parsing them (0.21 s), and looking for drop-ins of each under every unit directory (0.22 s) | 0.46 s |

and waited for the disk for about 0.37 s (the earlier trace): 0.19 s for its
own program and libraries to be read in, 0.16 s for the unit files, the rest
directories. The user manager is the same in small: 0.39 s of CPU and 0.6 s
in all, 0.16 s of it loading units.

**Reading systemd's files ahead.** The initramfs now starts reading them into
memory the moment the root filesystem is mounted, just before the switch
(`hooks-cleanup/80-myeos-warm-init.sh`): systemd's program, the libraries it
has mapped, its generators and every unit file, 506 files and 18 MB, from the
list `/var/lib/myeos-warm/init.list` that `myeos-warm-init-list` writes (at
install, and whenever `/usr/lib/systemd/system` changes). systemd reads them
one by one and waited at each; the reader gets them in one pass.

Sixteen starts from memory, four images in turn:

| | as before | BPF module off | files read ahead | both |
|---|---|---|---|---|
| switch to first job | 1.05 s | 1.06 s | 0.49 s | 0.49 s |
| GNOME Shell's unit | 6.37 s | 6.45 s | 5.84 s | 5.69 s |
| lock screen | 9.24 s | 9.30 s | 8.68 s | 8.49 s |

Written to `boot_a`; six ordinary restarts: first job 0.48 s after the switch,
the shell's unit at 5.71 s, the lock screen at 8.54 s on average (8.43 to
8.80), no unit failed.

**Tried and not kept:**

- The kernel's BPF security module off (`lsm=capability` on the kernel's
  command line). systemd sees the module listed, loads its
  filesystem-restricting program and fails to attach it ("Not supported": this
  arm64 kernel has no BPF trampolines). Off, the 0.07 s it saves before the
  first units is lost again after: no gain in any of the eight starts with it.
- systemd's units for the sixteen RAM disks and the six UFS units as whole
  disks (61 of its 160 device units) taken away by marking them untracked: the
  shell's unit at 6.25 s against 6.26 s over twelve restarts.

## The services' files, the journal's move and the USB controller (7 December 2026)

**Reading on from systemd's files.** `myeos-warm record` now writes a second
list beside the shell's, `boot.list`: every file opened on the root filesystem
before the shell's first open, with the parts of each that were in memory once
the shell had started (about 2,400 files and 360 MB; the journal and the lists
themselves are left out). The initramfs hook now starts `myeos-warm early`
inside the root filesystem (`chroot`) in place of its `xargs cat`: it reads
systemd's 506 files, then the boot list's parts, then the shell list's, in
order, as one reader at normal priority, and leaves alone what is already in
memory. On a start that records, the two recorded lists are not read. The unit
still reads what is missing of the shell's list at idle priority and looks at
both lists for files an update has changed (the next start then records
again). Without the program, the hook reads the first list as before.

A traced start, and comparisons of four ordinary restarts each, in turn
(`boot_a` rewritten for each; times after the switch to the root filesystem,
which itself came between 2.0 and 2.6 s after the kernel's start):

- **systemd's files first, with nothing before them.** A first version looked
  at every listed file before reading any, to leave everything alone if an
  update had changed one. That is 3,700 inodes read one at a time, 0.4 s, and
  systemd's own files came after it: its first job at 0.73 s instead of
  0.48 s. Now a changed file is found as it is opened, at no cost.
- **One reader.** Three at once had everything in memory by about 4.2 s after
  the kernel's start instead of 5.6 s, and the lock screen came no sooner
  (6.30 s against 6.21 s). From about 3 s to the shell the boot is short of
  CPU, not of disk: mostly six to seven of the eight cores were busy in the
  trace. And journald's move of the early log (below) took half as long again
  beside three readers.
- **The shell's list too.** When `early` left it to the unit, the unit's
  reads, at idle priority, were held back behind `early`'s until it had
  finished; in one start of ten they ended 1.4 s after the shell had started
  and the lock screen came 0.5 s later.

**journald's move of the early log.** `systemd-journal-flush.service`
(`journalctl --flush`) has journald copy what it has logged so far from
`/run/log/journal` into the journal file in `/var`, about 1,100 entries. For
each field of each entry it follows chains through the file, so it waits for
the disk at pages all over it (0.42 s of page-fault waits in the traced start),
the more the larger the file: 0.07 to 0.14 s just after the file is rotated,
0.55 to 0.63 s shortly before (it rotates at about 60 MB), and a third more
while the reader is reading. The unit is ordered before
`systemd-tmpfiles-setup.service`, and so before sysinit.target, so that
tmpfiles sets the modes and ACLs of a journal directory journald has just
made. `myeos-unit-order` now takes that order out once this machine's journal
is there (the directory's default ACLs give a new journal file the same
access, and tmpfiles goes over them at each start); on a first start the order
is kept. In one start the move ran from 2.89 to 3.68 s while tmpfiles-setup
finished at 2.95 s and sysinit.target was reached at 3.39 s, as soon as udev's
replay and the two units it starts last (the backlight's and the console's)
were done. Compared alone over two restarts each, with the journal large
(the move 0.46 to 0.63 s): the lock screen at 6.32 and 6.50 s against 6.46
and 6.60 s.
journald answers nothing for as long as the move takes; what is logged
meanwhile waits in its sockets.

**The USB controller, a moment late.** In one of the day's restarts the phone
came up without its USB network link to a Mac whose screen was locked. The
kernel registers the USB controller on its own, usually before `/init` starts;
in that start its deferred probing of the USB PHY ran at 0.79 s, after `/init`
(0.73 s). postmarketOS sets the USB network up straight after `setup_udev` and
leaves it out for the whole start when the controller is not there. While
`setup_udev` waited for udev, the controller always was; since 6 December it
no longer waits. Without the initramfs's gadget, `myeos-usb-fixed-mac.service`
had nothing to give the fixed address to, usb-signaller made a gadget of its
own under a new random address, and a locked Mac does not connect a network
device it has not seen. `setup_usb_network` (in `initramfs-functions.sh`) now
waits for the controller beside the boot when it is not there yet, sets the
network up then and says so in the kernel log ("myeos: the USB controller
came ... ms after the USB network's step"); the rescue shell waits for that.
Checked by `test-initramfs-functions.sh` and with a start from a test image
that showed the controller 0.3 s late: the gadget was made at 1.18 s, the
fixed address was given and the link came up with the Mac locked. In the 22
ordinary restarts since, the controller was there in time.

Five ordinary restarts each, the state before (with the USB network's wait)
and the final one in turn:

| after the switch to the root filesystem | before | now |
|---|---|---|
| session c1 to the user manager ready | 0.67 s | 0.61 s |
| GNOME Shell's unit starts | 3.63 s (3.52 to 3.71) | 3.42 s (3.33 to 3.52) |
| from there to the lock screen | 2.82 s | 2.92 s |
| lock screen | 6.45 s (6.35 to 6.53) | 6.35 s (6.14 to 6.49) |

After the kernel's start the lock screen came at 8.52 s on average instead of
8.65 s (the journal had just been rotated, so its move was short in both). The
shell's unit starts 0.2 s sooner and half of that is lost again in the shell's
own start, which then runs beside more of the services' start. The difference
at the lock screen is within the spread of one such round; the rounds of four
before it gave 0.12 s for the reader alone, twice, and 0.22 s for the reader
with the journal's order. No unit failed in any of the 54 restarts. Written
to `boot_a`; the image from before is
`/var/lib/boot_a-before-read-ahead.img` (and, beside the repository,
`myeos-boot-images/boot_a-2026-12-07-before-read-ahead.img`).

**Leaving the rescue shell could hang (found and fixed the same night).**
After the commit, `rescue.sh enter` worked, but `linux` left the phone off
USB with the shell still on its screen until the owner forced a restart. The
cause is in postmarketOS's way out of its debug shell, not in this image:
it takes the shell's USB serial port out of the gadget (which takes the
phone off the bus), then removes the port's function, and the kernel waits
until nothing has the port open before it lets the function go (tried on the
running phone with a spare port: the removal waited four minutes, until the
process holding it was stopped). postmarketOS runs a login prompt on that
port, first waiting for the computer to open it; it is started again the
moment it ends, so it could have the port open again by the time of the
removal, and then the wait never ends. It had worked three times that day by
luck of timing.

`linux` (written by `myeos_rescue_shell` in `initramfs-functions.sh`) now
stops whatever has the port open, until it has stayed free for half a
second, before it calls `pmos_continue_boot`; it does that apart from the
shell it was typed in, which may be one of those processes. And if 30 s
later the start is still in the shell's clean-up (`myeos_rescue_shell` marks
its end), the phone restarts as usual (`reboot -f`, then the kernel's own
restart), which ends in MyeOS too. `test-initramfs-functions.sh` checks the
stopping, with a holder that is started again. On the phone, with
`boot_a` rewritten (the image before is `/var/lib/boot_a-before-rescue-linux.img`):

- into the shell and `rescue.sh linux` over telnet: one process had the port
  (the login prompt waiting for the Mac), stopped; MyeOS back in 9 s;
- the serial console in use, `linux` typed on it: two processes stopped
  (the prompt and its shell); MyeOS back in 11 s;
- `pmos_continue_boot` broken on purpose in the shell: the phone restarted
  by itself after the 30 s and was in MyeOS 49 s after `linux`, an ordinary
  start.

No unit failed in any of them.

`boot-trace.py summary` no longer hangs when a task's run ends exactly on the
edge of one of its 250 ms steps.

## Still open

- udev still uses about 4.3 s of CPU in a boot: the 526 devices it replays
  and the devices that appear as modules load.
- In the initramfs (1.3 s): the filesystem check and mount (0.4 to 0.7 s
  beside udev), the framebuffer's mode and the wait for the display driver.
- The kernel reaches `/init` at 0.72 s in most starts and at 1.1 to 1.2 s in
  some.
- systemd's unit loading is now CPU only: about 0.46 s for PID 1 and 0.16 s
  for the user manager, the price of some 470 units and a dozen unit
  directories. Fewer units would be the way (systemd 262 starts about twenty
  sockets for services a phone has no use for).
- From about 3 s after the kernel's start to the shell the boot is short of
  CPU: six to seven of the eight cores are busy, and what is saved before the
  shell is partly lost in the shell's own start. Less to start is what would
  help now.
- sysinit.target waits for udev's replay of the devices (0.7 s) and for the
  two units it starts last, the backlight's and the console's.
- journald's move of the early log no longer holds the start up, but takes
  0.1 to 0.6 s of journald's time, the more the larger the journal file (it
  rotated at about 60 MB under `SystemMaxUse=1G`). Since 7 December the
  journal is kept to 200 MB (`journald-size.conf`), which also makes each
  file smaller; the move has not been timed again since.
- The programs that start before `myeos-warm`'s recording does (journald's and
  udevd's own) are in neither list.
- accountsservice's timer before GDM's session.

## Where the boot images from before are

Each time `boot_a` was rewritten, the partition's contents from before were
kept on the phone as `/var/lib/boot_a-before-<what>.img`. A backup on the
phone is no use when the phone does not start, so on 7 December 2026 all ten
were copied to the Mac, beside the repository, in
`myeos-boot-images/from-the-phone/`, with the phone's checksums
(`SHA256SUMS.phone`, each file checked against it). The phone keeps the two
newest, `boot_a-before-read-ahead.img` and `boot_a-before-rescue-linux.img`;
the eight older ones were removed from it:

| Image | From before |
|---|---|
| `boot_a-before-charge-hold.img` | the charge hold for a flat battery (28 November) |
| `boot_a-before-5g.img` | the 5G device tree changes (2 December) |
| `boot_a-before-initramfs-quick.img` | the quicker initramfs (4 December) |
| `boot_a-before-pcie-wait.img` | the PCIe link wait skipped (4 December) |
| `boot_a-before-rtc-initramfs.img` | the clock driver loaded in the initramfs (5 December) |
| `boot_a-before-initramfs-udev.img` | udev's replay in the initramfs trimmed (6 December) |
| `boot_a-before-rescue-mode.img` | the rescue shell by recovery mode (6 December) |
| `boot_a-before-warm-init.img` | systemd's files read ahead (7 December) |
| `boot_a-before-read-ahead.img` | the services' read-ahead (7 December) |
| `boot_a-before-rescue-linux.img` | the rescue shell's `linux` fix (7 December) |
| `boot_a-before-upgrade-initramfs.img` | the initramfs of the upgraded packages (8 December; `docs/UPGRADE.md`). On the phone too |

The current image is `myeos-boot-images/boot_a-2026-12-07.img` (the same
bytes as the start of the phone's `boot_a`, compared on 7 December). To go
back to one, start it from memory first (`fastboot boot IMAGE`) and write it
only once it has started.
