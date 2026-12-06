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

## Still open

- udev's replay of the devices at start (about 6 s of CPU across the cores);
  the initramfs replays them too (its udev settle, 1.2 s).
- systemd's and the user manager's unit loading (about 0.55 s and 0.3 s).
- accountsservice's timer before GDM's session.
