# Faults in the logs: what each one is

Looked at on 7 December 2026. What there was to read: the 57 crash dumps
kept on the phone since 26 November, and the journal of 5 to 7 December (416
starts, saved to the computer before it was trimmed and put back in a folder
with `systemd-journal-remote` for this). `tools/logs/crashes.py` lists every
crash with how long the system had been up and whether it was stopping;
`tools/logs/iommu-faults.py` counts the IOMMU's fault lines by start.

| Fault | How often | Cause | State |
|---|---|---|---|
| `myeos-slot` aborted | 3 dumps | Ours: printing to a pipe nobody reads | Fixed |
| Programs dying as the session ends | most of the dumps | Things taken away under them at a stop | Harmless, left |
| `plymouthd` crash as the boot animation ends | 7 of 416 starts | Not known; inside plymouth | Open |
| `apk-polkit-server` crash | 4 of 416 starts | Inside libapk, at GNOME Software's first question | Open |
| Location service not starting | 2 of 68 starts | Not known | Open |
| IOMMU faults | 1 start in 3 | The display reading the bootloader's picture | Needs a kernel change |
| Regulator read errors | 170 lines at every start | Reads this chip's firmware never answers | Patch written, needs a kernel build |

## `myeos-slot` aborted when nobody read its output (fixed)

All three dumps (2, 3 and 7 December) are the same: Rust's `println!` panics
when the write fails, `myeos-slot` is built to abort on a panic, and the
write fails when stdout is a pipe whose reader has gone, as in
`myeos-slot status | head -1` or over an SSH connection that drops. `sudo`
then ends the same way, which is the second dump beside each.

For `status` that is only untidy. For `set-active` and `switch` it is not:
the program prints as it goes, and a reader that goes away after the last
"written and read back" line had it killed just before the step that
follows on the phone, setting the UFS boot LUN. That would leave slot B's
partition tables with slot A's boot LUN.

Fixed in `myeos-slot` 1.3.1-r3: its printing now writes and ignores the
result, for the whole file. The same in `myeos-boost` and `myeos-warm`
(1.0.0-r10), which print to the journal. `tools/slot/output-tests.py` runs a
slot change on copies of the partition tables with nobody reading, and with
a reader that leaves part way:

```
old program, nobody reads: killed by signal 6, 60 fields short of a finished change
old program, the reader leaves part way: killed by signal 6, finished
new program, nobody reads: exit 0, finished  PASS
new program, the reader leaves part way: exit 0, finished  PASS
```

A change finished by the old program and one finished by the new are the
same in every field. MyeOS Android's copy of the program is built from the
same file and gets the fix with its next build; until then, do not cut the
output of its `myeos-slot switch a` short.

## Programs dying as the session ends (harmless)

Most of the dumps fall within three seconds of a stop beginning, and most of
those in restart tests made half a minute after a start, while the session
was still loading:

- **PulseAudio**, 17 dumps: its Bluetooth module
  (`pa_bluetooth_discovery_hook`) crashes when the Bluetooth adapter is
  removed, which a stop does. Every one checked was at a stop, the one at
  368 s of uptime included (a session stop).
- **glycin-svg**, 6 dumps: the image loader aborts when the session is taken
  down while it is loading an icon.
- **gnome-shell**, once (6 December, 20:18), aborting 1.9 s into a stop.

Nothing is lost by them but a dump written at the stop. Ordering Bluetooth's
stop after the session's would cure the first, at the price of the session's
start waiting for Bluetooth; not done.

Two more gnome-shell dumps (5 December, 06:02 and 06:05) came from that
morning's shell tracing, which had the shell print a JavaScript backtrace;
not a standing fault.

## `plymouthd` crash as the boot animation ends (open)

Seven starts of 416, all since 6 December, 23:52: `plymouthd` gets a
segmentation fault about 30 ms after systemd starts "Terminate Plymouth Boot
Screen" (`plymouth quit`). No dump is kept: `plymouthd` is started in the
initramfs with a core size of nothing. The first one came hours after the
initramfs was made quicker on 6 December, which moved when plymouth starts
relative to the display and to its quit. Nothing is known to show on the
screen: the animation is being ended at that moment anyway.

To learn more: raise the core size where the initramfs starts `plymouthd`,
and wait for one.

## `apk-polkit-server` crash (open)

The helper GNOME Software uses to ask apk about packages gets a
segmentation fault inside `libapk.so.3.0.0`, 25 to 29 s after a start, when
GNOME Software asks for the details of its list of apps and the helper logs
"Waiting for repository lock". Nine dumps in all, four in the 416 starts of 5
to 7 December. GNOME Software's list fails that once; the helper starts
again when asked. Not ours, and not looked into further.

## Location service not starting (open)

`geoclue.service` timed out at start (90 s) in 2 of 68 starts on 7 December
and logged nothing of its own. It is started on demand and starts at the
next request.

## IOMMU faults (needs a kernel change)

```
arm-smmu 15000000.iommu: Unhandled context fault: fsr=0x402, iova=0x9c…, cbfrsynra=0x800, cb=12
```

In 136 of 403 starts (24 of the last 72), ten lines each, which is the
kernel's limit for them, all between 0.88 and 1.07 s after the kernel's
start. The streams, 0x800 and 0xc20, are the display controller's; the
addresses, all in 0x9c000000 to 0x9dffffff, are the memory the bootloader
drew its logo in (the reserved region at 0x9c000000).

So: the bootloader leaves the display showing its picture from that memory.
When the kernel's display driver attaches the controller to its own address
space, translation is switched on with nothing mapped, and until the driver
shows its first frame the controller's reads of the old picture fault. A
start whose timing lets the first frame in sooner has none. Mainline has the
same on other Qualcomm phones.

The cure is in the kernel: map that memory, one to one, for the display
until its first frame. It may show as a flicker about a second into a
start; that has not been confirmed by eye.

## Regulator read errors (patch written)

```
qcom-rpmh-regulator …: failed to read VOLTAGE ret = -95
```

About 170 lines at every start, of the 220 the whole system logs at error
priority. Kernel patch 0023 makes reads of RPMh resources fail at once on
this chip, whose firmware never answers them; the regulator driver takes
that as "state unknown", rightly, and logs each as an error. Patch 0053
keeps it quiet when the answer is "not supported". It is compiled against
7.4-rc1's file and applies to it; the driver is built into the kernel, so it
waits for the next kernel build.

## One-offs from the bring-up

ModemManager (3, on 2 December, during the carrier file work), `qmicli` (2),
`iio-sensor-proxy` (3, on 26 November), and one each of `mmsdtng`,
`81voltd`, `gnome-session-init-worker` and `time`. None since.

"gkr-pam: couldn't unlock the login keyring" is not a fault: every such line
comes from an SSH login by key, which has no password to unlock it with.
