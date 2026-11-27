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
