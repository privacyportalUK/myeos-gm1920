# MyeOS Android: a second system on slot B

Not to be confused with [ANDROID.md](ANDROID.md), which is Android apps in a
container inside MyeOS Linux.

The aim: MyeOS Linux on slot A and MyeOS Android on slot B, a full Android
(LineageOS, no Google software) on the same phone. Switching is a restart from
a tile on either side, about a minute to start with, made quicker later.
Android has two modes: persistent, and ghost, which is wiped every time it is
left or the phone is switched off.

## Base

- **LineageOS 24.0** (Android 17, `android-17.0.0_r1`, December 2026 security
  patches). It is LineageOS's default branch, and the OnePlus 7 Pro
  (`guacamole`) gets official weekly builds on it.
- **The 5G model (`guacamoleg`) has never been supported by LineageOS.** An
  unofficial tree by Kyriakos ([memphisx/android_device_oneplus_guacamoleg](https://github.com/memphisx/android_device_oneplus_guacamoleg))
  builds on `guacamole` and changes only what differs: the device name, the 5G
  model's own firmware (from OxygenOS 10.0.15, made locally by its
  `extract-radio.sh`, never redistributed), the SDX50M's loader, the esoc
  driver, the 5G model's dtbo overlay and the project number for old
  bootloaders. Its README reports boot, touch, display, VoLTE calls, SMS,
  mobile data, Wi-Fi, audio, camera and all 38 sensors working on a GM1920
  (EEA). The SDX50M starts and Settings offers 5G, but it has not connected to
  5G yet. Bluetooth pairing and the fingerprint sensor are untested.
  It is used here pinned to the commit that was read (`0dd0e58`, 19 November
  2026), from `tools/android/local_manifests/myeos-guacamoleg.xml`.
- What [5G.md](5G.md) found on the Linux side holds here too. Indoors, O2's
  n78 is too weak for a 5G leg at home, whichever system runs.

## What each slot has, and what the two systems share

| Per slot (`_a` is MyeOS, `_b` is Android) | Shared by both |
|---|---|
| boot, dtbo, vbmeta, system, vendor, odm | no data storage: since 3 December 2026 MyeOS has `myeos` (sda20) and Android `userdata` (sda21), 121.4 GB each |
| firmware: abl, xbl, xbl_config, tz, hyp, aop, devcfg, keymaster, cmnlib, cmnlib64, qupfw, storsec, modem, dsp, bluetooth, LOGO | persist, modemst1, modemst2, fsg (the modem's settings and calibration) |
| | metadata, misc |

What follows from that:

1. **userdata held MyeOS's root filesystem** (a disk image inside it, as
   `loop0p2`), so Android could not have it. It was split on 3 December 2026:
   a partition renamed `myeos` for MyeOS, and a new `userdata` for Android,
   whose fstab and recovery expect that name. MyeOS finds its root by UUID,
   not by partition name. The MyeOS image was backed up first; the
   64-partition stock backup does not include userdata.
2. **LineageOS's updater writes the other slot**, which here is MyeOS. It
   comes out of the build, and `update_engine` and the boot HAL refuse slot A
   (below, "Keeping Android off slot A"). Android updates are written to slot
   B's partitions only, by our own updater, from MyeOS.
3. **The modem's settings (modemst, fsg, persist) are shared.** The two slots
   already run different builds of the same modem firmware (MPSS
   1.5.3.c1-00017; slot A build .251110, slot B the newer .299167), as on any
   A/B phone across an update, so sharing them is normal. What to avoid is
   giving slot B an older modem build than it has now.
4. **Switching slots.** `qbootctl` cannot be used. Its "mark unbootable"
   commits a disk it has not loaded yet (the `gpt_disk_commit: Invalid args`
   seen here), and its fixed list misses half of this phone's A/B pairs. The
   MyeOS side has its own tool, `myeos-slot` (below). Android's boot control
   HAL would move the eight pairs that must stay on slot B, so the Android side
   runs the same `myeos-slot`, built for its vendor partition (below, "The
   switch tile").
5. **Slot B is marked unbootable** (2 December 2026) until it has MyeOS
   Android on it. Before that it was a working fallback: had slot A run out of
   tries, the bootloader would have started whatever was on B, with MyeOS's
   data in `userdata`.

## The slot tool, `myeos-slot`

`pmaports/main/myeos-slot`: Rust, standard library only, installed by hand
on the phone at `/usr/sbin/myeos-slot` with `/etc/myeos/slot.conf`.

```
myeos-slot status              slots, attributes, where each pair loads from, the UFS boot LUN
myeos-slot unbootable a|b      refused for the running or active slot
myeos-slot bootable a|b
myeos-slot successful [a|b]    default the running slot
myeos-slot set-active a|b      refused for a slot marked unbootable, or without a boot image and a vbmeta
myeos-slot switch a|b          set-active to the other slot, then restart (what the tile starts)
myeos-slot state               writes /run/myeos/slot.state for the tile (every change also does)
myeos-slot boot                at each start: marks the running slot successful, writes the state
myeos-slot lun                 reads the boot LUN with a UFS query (writes nothing)
myeos-slot split-userdata ...  the one-time userdata split (below)
options: --dry-run, --force, --config FILE; for tests --images DIR, --current a|b
```

What the bootloader reads, as found on this phone (six LUNs, every GPT with
both copies valid and identical):

- **Byte 6 of each entry's attributes.** Priority (bits 0–1), active (2),
  tries left (3–5), successful (6), unbootable (7). The slot is chosen by
  `boot_a`'s and `boot_b`'s. Before any change, `boot_a` was 0x7f (priority 3,
  active, 7 tries, successful) and `boot_b` 0x7a (priority 2, successful,
  bootable). Since 2 December `boot_b` is 0xfa.
- **Type GUIDs.** The early bootloader finds its images by type GUID. One copy
  of each pair has the real type, the other Qualcomm's inactive type
  (`77036cd4-…`). Of the 30 pairs, 22 load from slot A. Eight load from slot B
  even with A active: `LOGO`, `fw_ufs1`–`5`, `storsec`, `uefisecapp`. That mix
  was left by an earlier switch, and their A and B copies are different
  versions. Since it is the mix slot A is known to boot with, `slot.conf`
  keeps those eight on B (`stay_on_b`) and `set-active` moves only the others.
- **Which `xbl` starts first** is the UFS device's `bBootLunEn`: 1 is `xbl_a`'s
  LUN, 2 is `xbl_b`'s. It is 1. The kernel has the UFS query device but
  `/dev/bsg/ufs-bsg0` is missing, so the tool makes a private node from
  sysfs's device number (241:3). Reading the LUN that way gives 1, as sysfs
  does.

How the commands change things:
- `unbootable`, `bootable` and `successful` change only the slot's boot entry.
  An earlier version changed every entry. It was not its own inverse, because
  `multiimgoem` already had bit 7 set on both slots.
- `set-active` follows the bootloader's own set_active. The new boot entry gets
  0x3f (priority 3, active, 7 tries, success cleared). The other loses active
  and drops to priority 2. Every other pair gets the active bit by slot. The
  real types move, then the boot LUN changes.

Each LUN's tables are checked first: signatures, both CRCs, and the two copies
identical. If any disk fails, nothing is written. Writes go backup first, then
primary. The device's cache is dropped and the tables are read back and
compared.

**A slot marked unbootable has nothing installed.** `set-active` refuses
it. This matters: slot B still holds YAAP's old boot image, which would
start with MyeOS's data in `userdata`. The installer marks slot B bootable
once MyeOS Android is on it.

After a switch the new slot has 7 tries, so MyeOS must mark itself
successful. `myeos-slot-boot.service` (enabled) does that at each start,
after `multi-user.target`. It does nothing to the disks when the slot is
already successful, as slot A is. It also writes `/run/myeos/slot.state`.

**Tests** (`tools/slot/`):
- `gpt-read.py` dumps every LUN's GPT and saves the raw regions.
- `gpt-check.py` rebuilds full-size sparse images from them and checks them
  with its own parser.
- `slot-tests.sh` runs the tool on the images. It checks the refusals, a dry
  run, unbootable then bootable (no change left), a switch to B and back (type
  GUIDs exactly as at the start), successful, and a corrupted table (refused,
  nothing written). All pass.

On the phone, the only write so far is `unbootable b`. The independent
read-back shows one changed byte (`boot_b` 0x7a → 0xfa) and every table
valid. The GPTs from before it are kept with the stock backup
(`gpt-before-slot-tool/`), off the repository.

A restart afterwards started slot A as before. `androidboot.slot_suffix=_a`.
`boot_a` kept 0x7f, with no try used, since it is marked successful.
`boot_b` stayed 0xfa and the boot LUN 1. The system reached running in 52 s
with no failed services, and every table was still valid.

## The switch tile

`slot-switch@myeos` (in `myeos-slot`), in quick settings. The tile is
**Android**; "MyeOS Android" does not fit, and the menu header says it in
full. Tapping it opens a menu with "Restart into MyeOS Android". That asks
first ("Open apps close and the phone restarts into Android. Anything
unsaved is lost."), then starts `myeos-switch-slot@b.service` over D-Bus,
which runs `myeos-slot switch b`.

- **Who may start it.** A polkit rule (`50-myeos-slot.rules`) lets the user
  at the phone start `myeos-switch-slot@a` or `@b` without a password: a
  local, active session in `wheel`. An SSH session as the same user gets
  "needs authentication", and the rule covers no other unit.
- **What it shows.** It reads `/run/myeos/slot.state`. While slot B has
  nothing installed the tile says "Not installed", the item is off, and
  under it: "MyeOS Android is not installed on this phone yet." If a
  switch is refused or fails, `myeos-slot` adds the reason to the state
  file and the tile shows it as a notification.
- **Checked (2 December 2026).**
  - In the off-screen shell: the tile and its menu as on the phone now; the
    installed look (only that shell's tile was changed); the confirmation
    opened and closed without starting anything.
  - On the phone: `myeos-switch-slot@b.service` started as root was
    refused with "slot B has nothing installed". The reason reached the
    state file, nothing on disk changed, and the phone kept running.
- **Checked (3 December 2026), in the real session after a new login.**
  - The shell runs `slot-switch@myeos` (state active, no errors), next to
    the other three MyeOS extensions. A shell started before the tile was
    installed does not see it: unlocking is not enough, it needs a new
    login.
  - polkit, asked with `pkcheck` about the phone's `gnome-shell`: starting
    `myeos-switch-slot@a` or `@b` is allowed with no password; stopping
    one, or starting another unit such as `ssh.service`, needs
    authentication. Asked about an SSH shell as the same user, starting
    `@b` needs authentication.
- **Not checked yet.** A real switch (needs MyeOS Android on slot B).
- **The choice of ghost or persistent mode** at the restart into Android is
  to come.

### On the Android side

The **MyeOS** tile in Android's quick settings ("Restart into Linux") asks
first ("Restart into MyeOS? Open apps close and the phone restarts into MyeOS
Linux. Anything unsaved is lost."), then has `myeos-slot` make slot A active
and restarts the phone. It is in `tools/android/vendor-extra`, which
`build.sh` copies to `vendor/extra` (LineageOS inherits
`vendor/extra/product.mk`):

- **`myeos-slot` for the vendor partition** (`myeos-slot/Android.bp`, a
  `rust_binary`). It is the same `main.rs` (a link to
  `pmaports/main/myeos-slot`, 1.3.1); what differs is behind
  `cfg(target_os = "android")`:
  - disks are `/dev/block/sd?`, sized by ioctl (it does not read sysfs);
  - the config is `/vendor/etc/myeos/slot.conf`;
  - the running slot comes from `ro.boot.slot_suffix`;
  - the lock is taken on `sda`, and there is no state file;
  - the page cache is dropped with `fadvise` (`BLKFLSBUF` needs
    `CAP_SYS_ADMIN`);
  - the boot LUN goes through the downstream kernel's UFS query ioctl
    (`UFS_IOCTL_QUERY` on `sda`), as Qualcomm's boot HAL does it on this
    phone (`USE_BSG_FRAMEWORK` is off for sm8150; kernel 4.14 has no UFS BSG
    node). The kernel accepts only 1 or 2 for `bBootLunEn`.
  The boot LUN is set last, after the partition tables, so since 1.3.1 a
  switch (on either side) first reads it and changes nothing if it cannot.
  The Linux tests (`slot-tests.sh`) pass unchanged with 1.3.0 and 1.3.1, and
  both builds type-check with the tree's Rust 1.93.1.
- **How the tile reaches it.** A vendor service may write the disks, an app
  may not; and an app may not set vendor properties, only read them. So the
  tile (the platform-signed MyeOS app, `platform_app`) sets the system
  property `sys.myeos.slot.request` to `a NONCE` (a random number), and init
  (`myeos-slot.rc`, on any value) starts `myeos-slot switch a` as
  `vendor.myeos-slot-switch`. It reads the request, switches, and answers
  `ok NONCE` or `error NONCE: …` in the vendor property
  `vendor.myeos.slot.result`. The nonce tells the tile the answer is to its
  own request, since it cannot clear an old one. Only after `ok` does the
  tile restart the phone, so Android shuts down cleanly; otherwise it shows
  the error. A property holds at most 91 bytes, so a long error loses its
  end. On a locked phone Android asks for the PIN before any tile runs: a
  tap on the lock screen without unlocking does nothing.
- **SELinux** (`sepolicy/`, through `BoardConfigExtra.mk`, which a MyeOS
  patch to the device tree includes):
  - `vendor_myeos_slot`, the service's domain: read and write on the six
    whole disks, `slot.conf`, reading the request and setting the answer. No
    `sys_rawio`: only a few platform domains may have it on a user build, and
    the UFS query on a whole disk needs none;
  - `sdd` and `sdf` get a label of their own, because unlabelled disks are
    `block_device`, which nothing but the kernel, init and recovery may open;
  - the request is a `system_public_prop` (system_ext), which the app may
    set; the answer a `vendor_restricted_prop`, which the app may read (as
    LineageOS's own policy lets a system app read a vendor property);
  - `vendor_init` may read the request. In a vendor `.rc` init keeps a
    trigger on a system property only if `vendor_init` may read it
    (`IsActionableProperty` in `system/core/init/action_parser.cpp`);
    otherwise it drops the trigger at boot, with nothing on the screen;
  - block-device ioctls are allowed by command: every domain gets only
    `BLKGETSIZE64` and `BLKSSZGET`, so the UFS query (0x5388) is added, on
    `sda` only. `BLKFLSBUF` stays denied (it needs `CAP_SYS_ADMIN`), quietly.
  The first module build stopped at the platform's `neverallow` check on
  two points (an app setting a vendor property, and `sys_rawio`), which is
  how they were found. The last two were found on the phone: the policy
  builds without them, and only the first switch from Android showed them
  (below).

## The userdata split

`userdata` (sda20, the last partition on LUN 0, 242.8 GB) held the MyeOS
disk: a GPT of its own with boot (`p1`, 480 MB, ext2) and root (`p2`, ext4),
which the initramfs sets up as `loop0` with 4096-byte sectors. It was split in
half on 3 December 2026 (the owner's choice). Changing the split later wipes
Android's data, which comes after MyeOS's.

| Partition | Blocks (4 KiB) | Size | |
|---|---|---|---|
| `myeos` (sda20, was `userdata`) | 2125192–31767551 | 121.4 GB | the MyeOS disk; same unique GUID; Linux data type |
| `userdata` (sda21, new) | 31767552–61409274 | 121.4 GB | MyeOS Android; the old userdata type; a new unique GUID |

Inside the MyeOS disk, root ends at block 29642354 (120.9 GB), with the
disk's backup GPT after it. The root filesystem is shrunk to 29517427 blocks
to fit.

- **The rename is safe.** The initramfs looks for the MyeOS disk in
  `userdata` and `system*` first, then in every partition. Any partition with
  two partitions inside is tried, and kept if it holds the root UUID from the
  kernel command line. Nothing else on the phone has two (`system_a` is
  empty). Android's fstab and recovery want `userdata`. Android formats it at
  its first start (`formattable`; its keys are in the shared `metadata`).
- **Why the rescue shell.** ext4 shrinks only when unmounted, and at every
  start the initramfs grows root back to fill its partition
  (`resize_root_partition`, then `resize2fs`). So the shrink and both table
  changes happen with root unmounted, followed by a restart. The rescue shell
  gives that: hold Volume Up while the phone starts, then
  `telnet 172.16.42.1`. The boot image is not changed: the rescue shell is
  already in it. (This said there was no fastboot on the Mac; there is,
  Google's platform-tools 37.0.3 since 28 November 2026, outside the PATH.)
- **Getting into the rescue shell.** Since 6 December 2026 no key has to be
  timed. A restart in the bootloader's recovery mode opens it: the
  bootloader then starts MyeOS's own boot image with
  `androidboot.mode=recovery` on the kernel's command line (and without
  `skip_initramfs`), and MyeOS's initramfs opens the shell before anything
  is mounted (`check_keys` in `myeos-boost`'s `initramfs-functions.sh`).
  Three ways to ask for it:
  - on the phone, `myeos-rescue` (it runs
    `systemctl reboot --reboot-argument=recovery`);
  - from the computer, `tools/slot/rescue.sh enter`, which does the same
    over SSH; or, with the phone in the bootloader because MyeOS does not
    start, `tools/slot/rescue.sh enter BOOT_A.IMG`, which starts a copy of
    the boot image from memory with the request on its command line
    (`rescue-image.py`; this bootloader does not take
    `fastboot reboot recovery`). A copy of the image written on 6 December is
    beside the repository, in `myeos-boot-images/`;
  - by hand, "Recovery mode" in the bootloader's own menu (not tried).

  The phone buzzes three times; `telnet 172.16.42.1` over USB gives a root
  shell, and the phone's screen shows a console with an on-screen keyboard.
  `tools/slot/rescue.sh run 'COMMAND'` (`rescue-run.py`) runs one command
  there from the Mac and returns its exit code; start long jobs detached
  (`setsid … &`) with their output in a file, and read it back.
  **`linux` in the shell goes on with the start into MyeOS**
  (`tools/slot/rescue.sh linux` from the computer); `reboot -f` restarts.
  Tried on 6 December from the running MyeOS and from the bootloader:
  the shell was open 1.2 s after the kernel's start with nothing mounted,
  and after `linux` MyeOS started with no telnet server or shell left
  behind. In the shell the phone shows the computer a different USB device
  from MyeOS's (a serial port added, another network address), and a Mac
  whose screen is locked when the phone enters the shell never brings that
  device's network up, not even once unlocked: on 7 December the phone sat
  in the shell for 25 minutes out of reach of telnet. The serial port does
  come up (`/dev/cu.usbmodempostmarketOS*`), and `rescue.sh` uses it when
  there is no network (`rescue-serial.py`; `RESCUE_SERIAL=1` to choose it);
  `rescue.sh enter` says so when the Mac's screen is locked. `linux` typed
  on the phone's own on-screen keyboard works whatever the computer does.
  On 7 December `linux` once left the phone off USB with the shell on its
  screen: postmarketOS removes the shell's USB serial port on the way out
  and the kernel waits until nothing has it open, while postmarketOS's own
  login prompt on that port is started again the moment it ends. `linux`
  now stops whatever has the port open first, and if the start is still in
  the shell's clean-up 30 s later it restarts the phone as usual, which
  ends in MyeOS too (all three tried: `tools/boot/README.md`).

  The volume keys still work, but the key check now comes about 1.3 s after
  the kernel's start (it was about 3 s before the initramfs stopped waiting
  for udev), which is hard to hit: on 6 December the owner held Volume Up
  and the phone simply started. The keys are now watched from the moment
  their event nodes exist (about 0.9 s) until the check, and either key
  opens the same shell (Volume Up three buzzes, Volume Down two), from which
  `linux` goes on; postmarketOS stopped for good after Volume Up. Not tried
  with a key since. Held during the bootloader's own key check, a key may
  give fastboot instead (choose Start; not seen so far).
- **`myeos-slot split-userdata`** (1.2.0) changes the tables. It refuses
  unless all of these hold:
  - the root filesystem (its UUID, clean state and size, read from its
    superblock) already fits the new root partition;
  - the userdata device is exactly the table's entry, with nothing holding it;
  - the split is on a 1 MiB boundary.

  It writes the MyeOS disk's GPT first: the backup at the new end, then the
  primary, then the protective MBR's size. Then it writes sda's GPT, backup
  first, then the primary. Each is read back. A restart between the steps
  still leaves a working phone, because until sda's table changes the
  initramfs grows root back.
- **`tools/slot/split-rescue.sh`** runs it in the rescue shell: `check`,
  `shrink` (e2fsck -f, resize2fs, e2fsck -n), `write`, then `reboot -f`. It
  ran from `/boot/myeos-split/` with a static `myeos-slot` (removed after the
  split). `write` stops if a partition of the MyeOS disk is mounted. On a busy loop device
  `losetup -d` does not fail: it only marks the device to go when released.
- **Tested (3 December 2026)** with `tools/slot/split-tests.sh`, on a sparse
  243 GB copy of userdata. The copy has the MyeOS disk's real GPT and a test
  ext4, grown as the phone's was, with files spread over the whole disk.
  - It refuses a filesystem that is too big, a wrong UUID, a bad split point,
    a device of the wrong size and a mounted root.
  - The shrink moved about 470,000 blocks and 750 inodes in 3 s.
  - An independent parser (`split-check.py`) found exactly the planned
    changes and nothing else.
  - At its new size the copy shows two partitions and no free space for the
    initramfs to grow into. The filesystem is clean, every file is the same,
    and `resize2fs` has nothing to do.
  - The system's `e2fsck` and `resize2fs` are the same files as the
    initramfs's, and the A/B tests still pass.
- **Backup** (3 December 2026, on the Mac, not in the repo):
  - the root as GNU tar, with owners, ACLs and extended attributes (3.7 GB;
    it lists in full on the phone);
  - the boot partition;
  - the MyeOS disk's GPT regions;
  - all six LUNs' GPTs before the split.
- **Done (3 December 2026)**, in the rescue shell on the second try:
  - `check`: the plan above, refused only for the filesystem's size.
  - `shrink`: `e2fsck -f -p` exit 0, `resize2fs` to 29517427 blocks, then
    `e2fsck -f -n` exit 0, all in under a minute. 188,581 files before and
    after. The 21 "extent tree could be narrower" notes are optimisations
    the check leaves alone, the same before and after.
  - `write`: both tables written and read back, the loop device detached
    first.
  - Read-only before the restart, at the new size: two partitions (as the
    initramfs's `fdisk` counts them), no free space after root for `parted`,
    `e2fsck -n` clean.
  - First start: MyeOS up 19 s after the restart. sda20 is `myeos`
    (29642360 blocks), sda21 `userdata` (29641723 blocks), no warnings in the
    kernel log. Root stayed at 29517427 blocks (109 GiB in `df`, 9.8 GiB
    used), so the initramfs did not grow it. `myeos-slot status` reads the
    slots as before.
  - sda21 was then discarded (`blkdiscard`, after checking its number, name,
    start, size and that nothing held it): it reads as zeros and has no
    filesystem, ready for Android to format.

## Installing MyeOS Android

From MyeOS Linux, with `tools/slot/install-android.sh`, so the phone needs no
bootloader mode and nothing on slot A is touched. The Mac's fastboot (Google's
platform-tools 37.0.3) is the way back if slot B ever fails to start:
`fastboot --set-active=a` from the bootloader.

- **The images** come from the build's target files, not the OTA zip: `boot`,
  `dtbo`, `vbmeta`, `system` and `vendor` (unsparsed with `simg2img`), and the
  16 firmware images. `avbtool verify_image` checks them against `vbmeta`'s
  signed descriptors first. There are no dynamic partitions on this phone:
  each image goes to its own `_b` partition. The fstab has no `odm`, so
  `odm_b` (still YAAP's) is not used. `system` (3,640,655,872 bytes) is
  smaller than `system_b`; `vbmeta` carries its descriptor, as with an OTA.
- **They reach the phone** packed with their sums (1.4 GB, zstd), downloaded
  to the Mac and copied over USB, never over mobile data. The Mac keeps the
  package (`myeos-android-builds/`, off the repository).
- **`install-android.sh DIR`** checks and prints the plan;
  `install-android.sh DIR --write` writes. It stops unless MyeOS runs on slot
  A and slot B is still marked unbootable (it marks it bootable only at the
  end, so a run that stopped can run again), every image matches its sum,
  has exactly one `_b` partition of its name, fits it and the partition is
  not in use. Firmware the same as slot B's copy is skipped; a different one
  is written, except for the eight pairs slot A loads from slot B, where it
  stops. Each write is read back. `metadata` is saved, then zeroed (Android
  keeps its userdata keys there and formats it at its first start), and
  finally `myeos-slot bootable b`. It writes nothing named `_a`, nor
  `userdata`.
- **`install-android.sh DIR --update [--write]`** puts a new build over an
  Android that has run, keeping its data: `metadata` and `userdata` are not
  touched. Slot A must be active. Slot B is marked unbootable before
  anything is written, so a half-written slot B can never start, and
  bootable again at the end; a run that stopped is run again with
  `--update`. A first install (without `--update`) now also stops if
  `userdata` holds anything: Android's metadata encryption makes the whole
  partition read as random data once it has started, and it was zeros
  before, so that is how the script knows. Zeroing `metadata` then would
  leave that data unreadable. Tried without `--write` on 3 December 2026:
  the first-install run refused, the `--update` run passed its checks and
  planned only the five Android images (the firmware the same).
- **Run on 3 December 2026.** All 16 firmware images were byte for byte the
  same as slot B's (`LOGO` and `storsec` too), so none was written: slot B
  keeps its own modem build. `boot_b`, `dtbo_b`, `vbmeta_b`, `system_b`
  (59 s) and `vendor_b` (18 s) were written and read back; `metadata` was
  saved (to the Mac, `myeos-recovered/metadata-before-android-2026-12-03`,
  off the repository) and zeroed; `boot_b` went from 0xfa to 0x7a, slot A
  stayed active and the boot LUN 1. The switch tile's state now says
  `can_switch=yes`. What was on slot B before (YAAP 13) is in the stock
  backup of 2 December.
- **Updated on 3 December 2026** with `--update` (the build with the
  first start's fixes, package `myeos-android-20261203-2`): slot B was
  marked unbootable, `boot_b`, `dtbo_b`, `vbmeta_b`, `system_b` (63 s) and
  `vendor_b` (17 s) written and read back, the 16 firmware images skipped
  (the same), `metadata` and `userdata` left alone, and slot B marked
  bootable again (`boot_b` 0x7a), in about two minutes. Slot A stayed
  active, the boot LUN 1, the eight pairs on slot B; the switch tile says
  `can_switch=yes`. `boot_b` keeps its "successful" bit, which a switch
  clears (it writes 0x3f), so a build that does not start still falls back
  to slot A.
- **Run it as a service** (`systemd-run`), not detached by hand from an SSH
  session: a first try started with `sudo setsid … &` died with that session,
  while still checking the sums, before anything was written.

## The first start of MyeOS Android (3 December 2026)

Through the MyeOS tile (`myeos-switch-slot@b.service`), which worked.

- **The first try ended in Qualcomm's crashdump screen**, when the 5G modem
  (SDX50M) failed. sm8150-common sets subsystems 0 to 8 to restart on their
  own (`restart_level` RELATED), the OnePlus 7 Pro's list. The 5G model's
  SDX50M (`esoc0`) is `subsys9`, so it kept the kernel's default (SYSTEM:
  reset the phone). `vendor-extra/init/myeos-ssr.rc` now sets every
  subsystem past 8 to RELATED, on early boot, and stops ramdumps; on the
  first start it was set by hand over adb.
- **The second try started**: LineageOS 24.0, `boot_b` marked successful,
  all 30 pairs loaded from slot B (the boot LUN 2), LTE calls and data in
  service, the MyeOS app and both overlays installed, no Updater. Android's
  `myeos-slot status` reads the slots and the boot LUN.
- **A switch from MyeOS ended in crashdump** (the first start, and again
  with the fixed build), while the start after it, out of crashdump, always
  worked. MyeOS restarts with a warm reset, which keeps the PMIC's lines as
  they are, so the 5G modem MyeOS started keeps running through the
  restart. MyeOS's own start copes (`x50-up` holds it off for 2 s), but
  Android's driver sends only a short reset pulse: the modem comes up in its
  memory-dump mode instead of asking for firmware, and after three tries
  `esoc-mdm-drv.c` panics the kernel on purpose ("Panic requested on
  external modem boot failure"), whatever the restart level. The way out
  of crashdump is a full reset, which cuts the modem's power. Fix (MyeOS,
  `myeos-5g` package): `myeos-5g-off`, a systemd-shutdown hook, takes the
  modem off PCIe and holds it in reset as the very last step of every
  shutdown, so it stays off through the restart. The next switch (3
  December 2026, 20:23) started Android first time, the 5G modem coming up
  at 12 s as after a cold start.
- **The SDX50M on Android** (with RELATED set): `ks` sends all nine images
  it asks for (34, 25, 23, 16, 17, 99, 31, 8, 6), the SDX50M comes up and
  syncs its storage, then within a second asks to shut down and goes
  offline. Still to look into: `/odm/bin/oemnvbkdaemon`, which LineageOS
  does not ship (its helper's child fails to start), and SELinux refusing
  `vendor_mdm_helper` the read of `/sys/project_info/rf_id_v3`.
- **The quick settings tiles were not there**: LineageOS 24's SystemUI
  reads `quick_settings_tiles_default_split` (its internet tile split in
  Wi-Fi and mobile data), not `quick_settings_tiles_default`. The overlay
  now sets both, with MyeOS's two tiles first; on the phone they were put
  in with `cmd statusbar set-tiles` (a `settings put` is undone, and
  `add-tile` wants the bare component).
- **Back to MyeOS.** The MyeOS tile set its request, but init had dropped
  the trigger (`vendor_init` could not read the property, above), so
  nothing answered. Started by hand, the service switched the partition
  tables and then could not set the boot LUN (the ioctl rule, above), and
  its answer was cut at 91 bytes. `myeos-slot switch a` run again from
  adb's root shell (which can) set the LUN, and `adb reboot` started MyeOS
  on slot A: boot LUN 1, `boot_a` marked successful, the eight pairs still
  on slot B. The build with both rules (installed the same evening) fixed
  it: the tile's switch answered `ok` and Android restarted into MyeOS by
  itself (20:18). Without the tile, the way back from Android (USB debugging and rooted debugging on; `myeos-slot`
  switches only for a request that names the slot, and is safe to run
  again):

  ```
  adb root
  adb shell setprop sys.myeos.slot.request "a manual"
  adb shell /vendor/bin/myeos-slot switch a
  adb reboot
  ```

## How a switch looks

Both ways, a switch shows the same screens: MyeOS's animation while the
system stops, the bootloader's unlocked warning and the MyeOS logo, then
MyeOS's animation while the other system starts.

- **The animation** is MyeOS's Plymouth theme (`myeos-branding`, made by
  `branding/make-logo.py`): the "m" draws itself while two rings fade in,
  then the rings turn, with the name under the mark. The loop is a full
  turn of the rings, 200 frames (4 s at 50 a second). It was half a turn
  until 3 December 2026, which only the pale ring survives: the green one,
  tilted towards the viewer before it turns, came back tilted the other
  way, and jumped at every repeat (a step of 7526 against about 4300 for
  the others, by ImageMagick's RMSE; 4291 now).
- **MyeOS** shows it at start (in the initramfs) and when it stops
  (`plymouth-reboot.service`, from `reboot.target`; there is no text
  console behind it). The initramfs is in `boot_a`, which also carries the
  5G device tree, so a new theme goes in as: the theme files, `mkinitfs`,
  then `tools/5g/boot-a-image.sh` (on the computer, from `/boot/boot.img`;
  until 4 December `pcie1-test-image.py --uc-stream --mhi-region
  --modem-sid --release`) to `boot_a`. On 3 December 2026 that rebuilt the
  installed `boot_a` byte for byte before the change, and after it only the
  ramdisk differed (100 more frames, the script, and the module index,
  which now lists the 5G drivers in `updates`; none of the initramfs's four
  modules is shadowed by them). The image from before is on the Mac
  (the phone's `/var/lib/myeos-before-anim-loop/` was removed on 7 December).
- **MyeOS Android** shows the same frames
  (`branding/make-android-animation.sh` makes `bootanimation.zip` and
  `shutdownanimation.zip`, laid out as `myeos.script` lays them out):
  - starting, in place of LineageOS's (`TARGET_BOOTANIMATION`): the intro,
    then the loop until Android has started, fading out over half a second;
  - stopping, from the first moment of a plain restart or shutdown, in place
    of SystemUI's "Restarting…" screen: a MyeOS patch to `ShutdownThread`
    starts the animation service (a `system_server` rule allows it), and
    init plays the shutdown animation while the system goes down
    (`ro.init.shutdown_animation`). Restarts to recovery, and the power
    menu's own restarts, keep their screens.
- **The bootloader** shows its unlocked warning for 5 seconds. Its text is
  in the signed bootloader (ABL: "Software integrity cannot be guaranteed
  with a custom OS…", then "Wait for 5 seconds before proceeding"): a
  changed bootloader would not start, and relocking is not possible with
  MyeOS, so it stays. After it, the logo from the `LOGO` partition
  (XBL draws it; ABL only keeps a copy of the screen). `LOGO` is one of the
  pairs both slots load from slot B, so `LOGO_b` is the one shown.
- **The logo** is MyeOS's since 3 December 2026, in place of OnePlus's
  "1+" with "Powered by android": the mark and name as the animation
  ends, at 80 % and centred where the animation stands
  (`branding/myeos-bootlogo.png`). `tools/logo/oneplus-logo.py` reads and
  writes the partition: 51 pictures in 4 KB-aligned slots, each with a
  4 KB header (`SPLASH!!`, width, height, data length, name) and (byte,
  count) runs over its BGR bytes; the first header holds a table of the
  slots. Coding OnePlus's own logo back gives the partition byte for byte.
  The colour mark does not fit the logo's slot at full size (220 KB
  against 188 KB: a coloured pixel is three different bytes, which do not
  run), and moving the pictures after it would rely on XBL's logo code,
  which has not been looked at, reading the table; at 80 %, with near-grey
  pixels made exactly grey, it takes 191 KB, so only the logo's own slot
  changed. Written from Android's root shell after checking `LOGO_b`
  against its backup, read back; `LOGO_a` is stock. Both originals are on
  the Mac (`myeos-recovered/logo-2026-12-03`, off the repository: the
  partition is OnePlus's). To put OnePlus's back: `dd` that `LOGO_b.img` to
  `LOGO_b` from either system, or `fastboot flash LOGO_b LOGO_b.img`.
  `install-android.sh` keeps `LOGO_b` when it differs from the build's
  (OnePlus's) and says so; any other difference in a pair slot A loads from
  slot B still stops it.

## How long a switch takes

Measured on 4 and 5 December 2026 on the Mac's clock: the phone's own logs,
MyeOS over SSH and Android over adb, with each system's uptime giving the
moment its kernel started. Times run from the confirm button in the tile's
dialog to the other system's lock screen.

| | MyeOS → Android | Android → MyeOS |
|---|---|---|
| The first system stops | about 16 s at first; 5.1 s and 7.4 s on 5 December; 1.9 to 6.9 s of journal on 7 December, **1.9 to 2.4 s** after the stop fixes | about 5.3 s; 5.1 s on 7 December (the tile's way), **3.3 s** with the Bluetooth fix |
| Bootloader (its unlocked warning is 5 s of it) | 6.7 to 7.9 s | 6.5 to 6.9 s; 6.9 to 7.9 s on 7 December |
| The second system starts | 47 s at first; 17.4 and 17.7 s on 5 December; **15.1 s** with the SAR fix (16.9 s just before it); 15.3 s on 7 December, **14.5 s** with the audio fix, **13.7 s** with the gauge change | 22.5 s at first; 15.3 s on the morning of 5 December, 12.3 s in the evening; about 9 s on 7 December |
| In all | about 70 s at first; **30.4 s** and **31.8 s** on 5 December; 31.3 s, then **30.5 s** with the SAR fix; **24.7 s** on 7 December, **23.5 s** after MyeOS's stop fixes, about 22.4 s with the gauge change | about 34 s at first; **27.1 s** on the morning of 5 December, **about 24.5 s** in the evening; **23.2 s** on 7 December with `adb reboot`, 21.9 s the tile's way, **20.2 s** with the Bluetooth fix |

MyeOS's own start after the changes of 5 December: the login screen's shell
ready 11.7 s after the kernel's start on a restart, 12.3 s when coming from
Android. MyeOS's stop was 7.4 s in the evening run, 2.3 s longer than in the
morning: a session that had been open a while, and Wi-Fi (below). In the
evening run the tap in Android came before the timer reached Android, so
that leg's 24.5 s takes Android's stop as the 5.3 s measured in the morning.

- **Android waited 30 s for sensors it does not have.** Qualcomm's sensors
  service (`sensors.ssc.so`) keeps a list of every sensor type it has ever
  seen in `/mnt/vendor/persist/sensors/sensors_list.txt`, and at each start
  waits up to 30 s for all of them before it registers; Android's system
  server waits for it in turn. The list on this phone was written in October
  2023 by an older OxygenOS, whose sensor firmware had five types the
  firmware on slot B lacks (`als_motion`, `op_free_fall`,
  `op_motion_detect`, `pickup`, `printf_ap`), so every start sat out the
  full 30 s ("some mandatory sensors not available even after 30 seconds,
  giving up" in the log). Those five lines were taken out, from Android's
  root shell, in place (the file keeps its owner and label):

  ```sh
  f=/mnt/vendor/persist/sensors/sensors_list.txt
  cp -p $f /data/local/tmp/sensors_list.txt.orig
  grep -v -x -E "als_motion|op_free_fall|op_motion_detect|pickup|printf_ap" $f > /data/local/tmp/sensors_list.new
  cat /data/local/tmp/sensors_list.new > $f
  ```

  The service now registers 3.4 s after it starts instead of 34 s, with the
  same 26 sensors, and Android's start went from 47 s to 15.1 s (its core
  services 2.8 s instead of 35.2 s). `persist` has no slots and is not in
  the build, so another phone needs the same edit: the service's log names
  the missing types. If the firmware gains a type, the service adds it to
  the list itself. The original list is on the Mac, off the repository
  (`myeos-recovered/persist-sensors-2026-12-04`).
- **MyeOS stopped one thing after another.** At a restart systemd stopped
  the GNOME session (6.5 s; the shell alone takes about 3 s to quit), then
  the user's service manager (1.9 s, mostly the file indexer), and only then
  the network, because user sessions are ordered after `network.target`;
  Wi-Fi's stop then waited 3 s on the firmware (ath10k "failed to install
  key … -110"). `myeos-quick-stop.service` (in `myeos-slot`) starts with
  every restart, power-off or halt and sends SIGTERM at once to every
  session and user manager, `wpa_supplicant` and NetworkManager, so they
  quit side by side; the units' own stop steps (the 5G modem's storage
  sync, the sound card's state, the Plymouth screen) run as before. The
  journal now covers 5.3 s of MyeOS's stop instead of 13.7 s, and from the
  restart to the next kernel went from about 22 s to 12.3–12.4 s (the last
  steps, after the journal ends, are not logged). Right after a login it
  is 5.9 s, because the file indexer is still busy and takes 3.3 s to quit.
- **Wi-Fi's 3 s is now the longest part of MyeOS's stop.** The phone's Wi-Fi
  firmware never confirms a key removal, at any disconnect, not only at a
  restart: `nmcli device disconnect wlan0` takes 3.4 s, with the same
  "-110". While it waits, the kernel holds the network locks, so
  NetworkManager, the USB network's stop and then `rmtfs` wait too.
  SIGKILL for `wpa_supplicant` does not help: the kernel then removes the
  keys itself and waits the same 3 s (tried on 4 December). Only a change
  in the Wi-Fi driver (ath10k) would take it away, and it would take 3 s
  off every Wi-Fi disconnect as well. **Changed on 5 December:** kernel
  patch 0052 returns once a pairwise key's removal is sent, on this phone's
  Wi-Fi bus only; built as a module and installed in `updates/` until the
  kernel is rebuilt (`tools/wifi/ath10k/README.md`). `nmcli device
  disconnect wlan0` now takes 0.52 s instead of 3.53 s, and a restart
  from `systemctl reboot` to the next kernel 9.7 s instead of 12.3 to
  12.4 s (the journal covers 2.5 s of the stop instead of 5.3 s).
- **Android stops in about 5 s** (its system server 1.3 s, the radio 1 s,
  then init) and **starts in 15.1 s** to the lock screen: init at 2.1 s,
  `/data` mounted at 3.5 s, zygote at 6.5 s, the system server at 8.8 s,
  ready at 12.7 s, the animation done at 15.1 s.
- **MyeOS started in about 22.5 s** to the lock screen: kernel 1.9 s, the
  initramfs 6.4 s, systemd to GDM 7.1 s, GDM's shell 7 s. GDM waits for
  NetworkManager (through `systemd-user-sessions` and `network.target`),
  and `myeos-5g.service` (34.6 s, bringing the 5G modem up) holds back
  `multi-user.target` but not the screen.
- **systemd no longer tracks Android's partitions.** The phone's storage
  has 118 partitions and udev gives each about ten names, so systemd kept
  1,324 device units, and each pass of events over the block devices cost
  it about 0.9 s of CPU: it stood still for about 1.6 s at a time during
  the start (before mounting `/boot`, and between NetworkManager taking its
  bus name and being marked started). `99-zz-myeos-partitions.rules` (in
  `myeos-boost`) drops systemd's tag from every partition except `myeos`,
  `persist`, `modem_a` and `modem_b`; their `/dev` nodes and `/dev/disk`
  links stay, so everything that opens a partition by path works as
  before. 417 device units now. On the next restart, counted from the
  kernel's start and set against the start before (which came from
  Android), NetworkManager was up at 12.9 s instead of 15.4 s, GDM started
  at 13 s instead of 15.4 s and its shell at 17.8 s instead of 20.9 s;
  `/`, `/boot` and `modem_b` mounted and nothing failed. systemd still
  waits 1.4 s after udev's first pass before it mounts `/boot`.
- **The initramfs took 6 s; now 2.6 s.** pmOS's `init_2nd.sh` (measured
  in the kernel log, from `/init` to the switch to systemd) spent 3.6 s in
  three steps: the key check, which starts the check beside the boot and
  then sleeps a whole second before it looks (1 s with no key held);
  finding the MyeOS disk, with a `blkid` scan of all of the phone's 145
  block devices (0.65–0.9 s each) and then `fdisk` over about two dozen
  partitions before it (1 s); and, once the disk is open, two more full
  `blkid` scans, for the root's UUID and for the installer's label (1.7 s).
  Hooks run in their own shell and cannot change these steps, so
  `myeos-boost` now puts its own `/init_functions_2nd.sh` in the initramfs
  (`initramfs-functions.sh`; pmOS's file is beside it and read first, so
  every other step is pmOS's). The key check looks every 50 ms; the disk is
  the partition named `myeos`, which the kernel names in sysfs, so no
  device is read to find it, and only its root partition is read, for the
  UUID; the installer check reads only the root partition's label. Each
  step falls back to pmOS's own when anything differs: with the name
  changed for a test image, pmOS's search found the disk and the phone
  started as usual. The three steps take 0.25 s now.
  `test-initramfs-functions.sh` checks them on the running phone without
  changing anything.
- **On the first restart from the new `boot_a`,** counted from the
  kernel's start and set against the start before it: the switch to
  systemd at 4.4 s instead of 7.8 s, `/boot` mounted at 8.6 s instead of
  12.05 s, NetworkManager up at 9.4 s instead of 12.9 s, GDM started at
  9.5 s instead of 13 s and its shell at 14.3 s instead of 17.8 s. Nothing
  failed; the 5G modem came up and linked, and Wi-Fi and mobile data
  connected.
- **`boot_a` is not `/boot/boot.img`.** Since 2 December it carries the 5G
  modem's device tree changes (`docs/5G.md`, stage 5, twelfth step), and
  since 4 December a kernel without its wait for the 5G modem's PCIe link
  (below); `mkinitfs` builds `/boot/boot.img` with the stock device tree
  and kernel: written straight to `boot_a`, it would take the 5G modem
  away. `tools/5g/boot-a-image.sh` builds `boot_a`'s image from it
  (`pcie1-test-image.py` with the installed options; on the old
  `/boot/boot.img` it gave the old `boot_a` byte for byte, so nothing else
  changes):

  ```sh
  sudo mkinitfs                     # on the phone: /boot/boot.img
  scp myeos:/boot/boot.img .        # on the computer, then:
  tools/5g/boot-a-image.sh boot.img boot_a.img
  # once from memory: on the phone sudo systemctl reboot --reboot-argument=bootloader, then
  fastboot boot boot_a.img
  # then on the phone, as root, and read it back:
  dd if=boot_a.img of=/dev/disk/by-partlabel/boot_a bs=4M conv=fsync
  ```

  The images from before were kept as
  `/var/lib/boot_a-before-initramfs-quick.img` and
  `/var/lib/boot_a-before-pcie-wait.img` (both on the Mac since 7 December,
  see `tools/boot/README.md`, "Where the boot images from before are").
- **Still in the initramfs, 2.6 s:** udev's first pass and settle 1.2 s;
  the framebuffer, Plymouth and the charge hold 0.75 s; the root
  filesystem's check and mount 0.3 s.
- **The initramfs, 2.67 s; now 1.30 s (6 December).** A test image with
  marks in the kernel log, started from memory with `fastboot boot`, showed
  where it went: `udevadm trigger` took 0.90 s, 0.65 s of it listing the
  1,357 devices before it sent one event; udev then needed 0.35 s more; and
  everything else waited for both, though it uses little of them. After
  that the boot waited 0.55 s for plymouthd to answer, to put "Loading" on
  the splash. Now (`initramfs-functions.sh` in `myeos-boost`): udev replays
  the input devices and the screen first, which is what the next steps
  need, and the block devices and three buses beside the boot; a hook waits
  for udev to finish just before udevd is stopped for the switch
  (`hooks-cleanup/90-myeos-udev-settle.sh`; it waited 0.00 to 0.04 s in
  twenty starts); and "Loading" is sent beside the boot. The root
  filesystem's udev replays any block device the initramfs did not set up
  (none so far). The first image lost a second in one start in four, when
  the screen's step came just before the display driver took the screen
  over from the kernel's simple framebuffer at about 0.95 s; the step now
  waits for the driver (60 ms in the one start that needed it). The charge
  hold's messages wait for "Loading" to land first (`myeos-power`), checked
  with a pretend 2 % battery. Over twelve starts from memory, the old image
  and the new in turn: the switch to systemd 1.30 s after `/init` instead
  of 2.67 s, GNOME Shell's unit at 6.31 s instead of 7.70 s, the lock
  screen at 9.16 s instead of 10.51 s. Then written to `boot_a` (the image
  from before, `boot_a-before-initramfs-udev.img`, is on the Mac since
  7 December): eight
  ordinary restarts, the lock screen at 9.22 s on average (8.95 to 9.59).
  Every device has the same udev properties and links as before (151 block
  devices, 960 others compared). The key check now came too early to hit by
  hand, so the rescue shell got a way in without a key the same day (above,
  "Getting into the rescue shell"). Nobody has looked at the screen during
  these starts.
- **The kernel waited 1.1 s for the 5G modem's PCIe link; not any more.**
  While the kernel starts, it sets the second PCIe controller up and waits
  for a link: 100 ms with the reset held, then up to 10 × 90 ms. The 5G
  modem is still off then (`x50-up` powers it and rescans the bus later),
  so the wait always ended in "Device not found", and the kernel does not
  start `/init` until the probe is done: in three of four starts `/init`
  ran at 1.76–1.79 s, against 0.70 s in the one where the probe came late.
  This kernel (7.4) waits in every case. Its `global` interrupt now serves
  only link-down recovery, no device tree property skips the wait, and the
  driver is built in (`PCIE_QCOM` cannot be a module) and refuses binding
  by hand. Holding the probe back behind a module-driven device (a
  `-supply` property makes the kernel link the two) was tried, but every
  module load waits for the probes running at that moment, so the wait
  would only move. `pcie1-test-image.py --no-link-wait` therefore changes
  the one instruction in the kernel that calls `dw_pcie_wait_for_link()`
  from `dw_pcie_host_init()` into "return -ENODEV", which is what the wait
  returned at every start, so the setup goes on as before, 1.1 s sooner.
  It finds the instruction by the code around it, which must appear
  exactly once, and only those 4 bytes differ. The kernel tree is on the
  Windows build machine; a kernel built with the same change in its source
  (skip the wait for this controller) can drop the option.
- **On the restart from the flashed image,** against the one before:
  `/init` at 0.75 s instead of 1.79 s, the switch to systemd at 3.4 s
  instead of 4.4 s, `/boot` mounted at 7.6 s instead of 8.6 s,
  NetworkManager up at 8.5 s instead of 9.4 s, GDM started at 8.6 s
  instead of 9.5 s and its shell at 13.25 s instead of 14.3 s. Nothing
  failed; the 5G modem's link came up when `x50-up` powered it, and it
  linked to the main modem as before.
- **Mobile data sometimes stayed down for minutes after a start; fixed.**
  In 5 of 14 starts on 4 December, some before any of these changes,
  NetworkManager's first connect was refused ("Multiple PDN connection to
  same APN not allowed") when the modem appeared before its carrier file
  had settled, and NetworkManager then waited its fixed 5 minutes (once
  data came at 336 s). `myeos-carrier-config` now connects it again once
  the modem has settled: data at 74 s in a start with the race, 48 s
  otherwise. `docs/CELLULAR.md`, "Mobile data while the modem settles".
- **systemd still received every Android partition's events; fixed.**
  `99-zz-myeos-partitions.rules` removed systemd's tag, but a udev tag
  stays on a device for the rest of the start once set, and
  `99-systemd.rules` sets it on every block device. So systemd was still
  sent all 118 partitions' events and checked each of their names: from
  6.28 s to 7.62 s after the kernel's start it did nothing else (118
  events, 959 checks, seen with its debug log), and `/boot` and everything
  after waited. `98-myeos-partitions.rules` now marks the unused
  partitions first, and MyeOS's copy of `99-systemd.rules` in
  `/etc/udev/rules.d` leaves them untagged (`myeos-udev-systemd-rules`
  writes it from systemd's file with that one line changed, at install and
  whenever `/usr/lib/udev/rules.d` changes; if the line ever changes, it
  removes the copy). systemd tracks 186 devices instead of 417, and `/boot`
  was mounted at 6.3 s instead of 7.6 s.
- **The sensor DSP's log flood stood systemd still for up to 2 s; fixed.**
  At every start the sensor DSP tries to write its sensor registry about
  2,000 times a second for 2 s, and `hexagonrpcd`, which serves it files
  read-only, logged each refusal: 3,630 identical lines. While journald
  stored them, systemd's own log writes waited (up to 10 ms each); in the
  morning start NetworkManager had its bus name at 8.7 s but was marked
  started at 10.5 s, and the login screen waited for that. journald now
  keeps the first 50 lines of a burst from `hexagonrpcd-sdsp`.
- **The clock went back to 1970 in mid-start; fixed.** The PMIC's clock
  says 1970 (the real time is kept as an offset, `swclock-offset`), and
  its driver set the system clock to that as it loaded, at about 7 s;
  journald then rotated its 709 MB journal ("Time jumped backwards"). The
  driver now loads in the initramfs (`50-myeos-boost.modules`), before
  journald, and `swclock-offset-boot` sets the time once per start
  (`swclock-once.conf`; it ran a second time when udev replayed the clock
  device, after `systemd-timesyncd` had moved the clock a little forward).
- **The quicker start lost the sensors; fixed.** `hexagonrpcd-sdsp` starts
  only if `/dev/fastrpc-sdsp` exists when systemd reaches it, which is now
  before the sensor DSP has booted (7.0 s against 7.4 s), so the phone
  had no accelerometer, light or proximity sensor. `99-myeos-fastrpc.rules`
  starts it when the device appears.
- **udev's coldplug replays devices only.** systemd's default replays about
  2,530 events: 1,345 devices, 607 driver objects and 580 kernel modules
  (sent first; most are drivers built into this kernel for other Qualcomm
  chips). udev's workers used 7.8 CPU-seconds between systemd's start and
  the lock screen, measured per service while GNOME Shell started for the
  login screen. No rule here acts on driver objects or on the kernel's
  "devlink" devices (333); of the module events only fuse, configfs and
  block are used, and those three are replayed by name
  (`udev-trigger-devices.conf`). 1,039 events instead of about 2,530: the
  login screen's shell ready at 11.3 s instead of 11.7 s, and every mount,
  sound card, video device, sensor and radio as before.
- **Starting straight into the owner's session, locked** (automatic
  login, `docs/SECURITY.md`): GNOME Shell starts once instead of twice (the
  login screen's, then the session's after the PIN). The lock screen now
  shows 13.5 to 14.3 s after the kernel's start instead of 11.3 s, and the
  desktop is there at once after the PIN instead of 2.3 to 3.6 s later, so
  the time to a usable desktop is about the same. The session's GNOME Shell
  does about 2.3 s more work than the login screen's before it shows
  anything, and only shows the screen once its main loop is idle (its own
  start-up, not the services around it: holding those back changed nothing).
- **The session's GNOME Shell waited for PulseAudio; fixed.** Profiled on
  5 December with what the phone has (GJS here is built without its
  profiler, and neither perf nor Sysprof is installed): `strace` on the
  shell for file opens and program starts, and the main thread's state and
  CPU time every 10 ms from `/proc`. The volume control connects to
  PulseAudio as the shell starts; nothing had started PulseAudio, so
  libpulse started it itself ("autospawn") and waited until it was ready,
  with the shell's main loop blocked (`wait4`). A cold PulseAudio start
  takes 0.25 to 1 s here. `myeos-pulseaudio.service` (in `myeos-boost`; the
  package ships no unit of its own, and this build has no systemd
  notification or socket activation) starts it with the user's service
  manager, about 8.2 s after the kernel's start, and the shell just
  connects. The lock screen now shows at 13.0 and 13.2 s, against 13.5 to
  14.3 s (13.9 on average over six starts). The trace also showed mutter's
  input thread opening about 7,000 paths while the main thread waited, but
  that was almost all strace's own cost per open (systemd's path resolver
  opening each directory of about 700 sysfs paths), not a delay without
  it. What is left in the shell before it shows anything was broken down
  the same evening without a profiler (`tools/shell/README.md`): its
  longest stall was GVfs's volume monitors being started one by one while
  the shell waited (0.37 s); `myeos-gvfs-early.service` starts them with
  the session, and over nine restarts the lock screen came at 12.73 s
  after the kernel's start on average instead of 13.44 s. Five
  gnome-shell patches (0013 to 0017: calendar, search, on-screen keyboard,
  extension order, autorun and automount; run on the phone with
  `tools/shell/fixes.sh` until the shell package is rebuilt) took the
  calendar, search, keyboard and GVfs work out of the start and enabled
  `autolock@myeos` first: 12.38 s on average over six restarts. Then perf
  (6 December) showed the shell still waiting for the disk for 0.5 s;
  `myeos-warm` (in `myeos-boost`) reads the 190 MB of files it needs from
  about 5 s at idle priority: 11.66 s on average over six restarts. With
  the shell kept on the big cores at nice -10 for its start (`myeos-boost`,
  6 December), 11.40 s against 11.65 s over twelve restarts, off and on in
  turn. The accessibility bus started with the session and polkit-gnome's
  needless agent kept out took the shell's own start from 2.57 s to 2.49 s.
  Before the shell (`tools/boot`, 6 December): systemd no longer waits for
  Flatpak's environment generators, GDM no longer waits for NetworkManager,
  nor sysinit.target for the core dump service; the shell's unit starts at
  8.32 s instead of 8.84 s and the lock screen shows at 11.05 s instead of
  11.50 s, over twelve restarts. local-fs.target no longer waits out
  systemd's mount rate limit (`/tmp` mounted before it applies, `/boot`
  `nofail`, the absent container image's mount masked): 4.84 s instead of
  5.80 s; the shell's unit at 8.02 s instead of 8.24 s, the lock screen at
  10.82 s instead of 11.10 s. udev's replay of the devices at start, trimmed
  to the 640 devices whose replay has an effect and with no module lookup for
  devices that already have a driver: the shell's unit at 8.05 s instead of
  8.29 s, the lock screen at 10.91 s instead of 11.12 s. The 114 partitions
  MyeOS does not use, which the initramfs's udev has already set up, are no
  longer replayed (they were the dearest device events, and fwupd had udev
  probe them all a second time): udev's CPU in a boot 4.3 s instead of 8.1 s,
  the shell's unit at 7.69 s instead of 7.91 s, the lock screen at 10.54 s
  instead of 10.72 s. The initramfs no longer waits for udev before its
  other steps, nor for the splash's message (6 December, a new `boot_a`):
  1.30 s instead of 2.67 s, the lock screen at 9.2 s instead of 10.5 s. The
  initramfs also reads systemd's program, libraries and unit files into
  memory just before it starts systemd, which waited for the disk at each
  (7 December): systemd's first job 0.49 s after the switch instead of
  1.05 s, the lock screen at 8.5 s. The same reader then goes on to the
  files the services, the session and the shell open, and journald's move
  of the early log to `/var` no longer holds up sysinit.target: the shell's
  unit 0.2 s sooner, the lock screen 0.1 s sooner (five restarts each,
  before and after in turn). The initramfs waits beside the boot for a USB
  controller the kernel registers late, so the USB network is always set up
  there.
- **Starting services after the lock screen was tried and dropped.** A
  target started once the shell was showing took networking, the phone
  stack, Bluetooth and ten other services out of the start; the lock screen
  came no sooner (11.33 s against 11.31 s with the login screen, 13.8 to
  14.1 s against 13.5 s with automatic login), and Wi-Fi came later.
- **Still the longest parts:** Android's own start (15.1 s with the SAR
  fix, the screen enabled at 13.7 s), the bootloader, and MyeOS's stop. In the
  evening run MyeOS's stop was 7.4 s: Wi-Fi's 3 s wait for the firmware
  (above) held up NetworkManager, the modem's remotefs service waited for
  it, and the user's GNOME Shell exited only after NetworkManager (5.5 s
  after the tap; the file indexer at 6.8 s). The Wi-Fi driver no longer
  waits for the key removal since 5 December (above).
- systemd then needs about 1 s from its start to its first job.
- **The bootloader's 6 s** cannot change (its warning is in the signed
  bootloader; above).
- **Android's system server waited about 3 s for the sensors service at
  every start on 5 December; fixed** (DeviceStateManagerService, 2.9 to
  3.0 s, then the window manager's own wait for it): the sensors service
  was waiting for a SAR sensor that was not really there, because of a
  wrong setting for the SAR chip (next section). With the fix, in two
  switches the same morning: Android's activity manager ready at 12.8 s
  instead of 14.8 s, the screen enabled at 13.7 s instead of 15.6 s, and
  the lock screen at 15.1 s instead of 16.9 s after Android's kernel
  started. The whole switch was 30.5 s against 31.3 s: MyeOS had been
  running for an hour that time, and its stop and the bootloader took
  15.4 s against 14.4 s.
- **Not worth changing:** skipping the sensor service in
  DeviceStateManagerService (the window manager waits for it right after),
  and the end of the boot animation (16.3 to 17.7 s is SystemUI drawing the
  lock screen and the wallpaper; the fade itself is about 0.1 s). On
  5 December Android's kernel also took 1 s longer in the fuel gauge's
  driver (it waited 18 times instead of 2 for the gauge to leave its
  configuration mode), which depends on the battery's state.

### Android's start, 7 December 2026

Timed with `tools/android/switch-time.sh`: one round trip per run, MyeOS to
Android and back, on the Mac's clock, with Android's start logs saved. It
streams Android's log from the moment adb answers, because Android's log
buffers had already lost the early lines by the end of the start, and once
Android sets its clock, `logcat -v monotonic` times are off by a constant
(`switch-fixstream.py` takes it out, from the `boot_progress` events, whose
values are milliseconds since the start).

Four starts before the change, seconds after Android's kernel started:
init at 2.47; `/data` ready at 4.1; apexd mounting its 45 APEX images to
about 5.5; aconfigd, the class path and the ART signature check (odsign,
0.45 s) to 6.5; the network's BPF programs to 7.0; zygote at 7.3 on average
(6.7 to 7.7), its preload 1.0 s (18,595 classes in 0.75 s); system_server at
9.4, ready at 13.0; the screen enabled at 13.9; the lock screen at **15.29**
(14.71 to 15.60).

- **The audio HAL waited 2.5 s for a service it cannot use; fixed.** At
  every start the HAL looked for the HIDL battery (health 2.0) service five
  times, half a second apart, and gave up ("no health service found,
  retries 5"): this build has only the AIDL health service. audioserver
  waits for the HAL, so it was ready only 4.89 s after it started, and
  system_server's audio service waited for audioserver for 0.77 s on
  average (0.12 to 1.08 s) on its main thread. The listener never worked,
  so it is switched off (`vendor.audio.feature.battery_listener.enable`, a
  MyeOS patch to `device/oneplus/sm8150-common`, build 20261207). Five
  starts after it: audioserver ready after 3.24 s, the audio service's
  wait 0.04 s, system_server from its start to ready in 2.89 s instead of
  3.59 s, and the lock screen at **14.53 s** (14.21 to 14.77). The first
  start after the update took longer (15.71 s; the package manager scans
  everything once after an update).
- **Android to MyeOS came in at 20.4 to 20.7 s in three of the five round
  trips** after the update, and at 23.3 to 24.0 s in the other two; before
  it, all four were 23.2 s. These used `adb reboot`, which skips Android's
  own shutdown; the difference was init's 3 s wait at the end of the stop
  (next section), most likely for the Bluetooth HAL, which with Bluetooth
  still on sometimes ends on SIGTERM and sometimes not.
- **The battery gauge's driver held up Android's kernel for 0.5 to 1.1 s;
  changed at the owner's choice.** The bq27411 driver (`oplus_bq27541.c`)
  writes its state-of-charge smoothing settings (cc-dead-band, OpConfigB,
  DODatEOC) into the gauge while it probes, then polls every 50 ms, 5 to 16
  times, for the gauge to leave its configuration mode. Its shutdown hook
  writes other values at every shutdown, so the write at start is always
  needed, and the whole kernel start, the charger core included (it waits
  for the gauge: "gauge chip null, will do after battery init"), waited
  for it. A MyeOS kernel patch (`patches/kernel+oneplus+sm8150`) runs the
  write as work beside the start. Just before, the probe reads everything
  the charging code asks for, so that each reader has a real value in its
  cache (the state of charge's starts as a placeholder, 50 %), and sets the
  driver's suspended flag, as a system suspend does: while it is set every
  reader returns its cached value and leaves the gauge alone, so nothing
  reads it while it is being reconfigured. The work clears the flag and
  reads again, as a resume does; the shutdown hook and a system suspend
  wait for the work first. The write itself is unchanged, and the other
  gauge types and the 7250 platform's battery-full settings keep it in the
  probe. Warp fast charging cannot start that early: it needs the charger
  core running and the adapter's handshake. Build 20261207-3. Five starts
  against four: init at 1.57 s instead of 2.45 s, zygote at 6.44 s instead
  of 7.25 s, the lock screen at **13.71 s** instead of 14.53 s. In every
  start the write ended on its own (0.5 to 1.1 s; "power-up settings
  written beside the start (rc 0)"), the charger core started at 1.13 to
  1.19 s instead of 1.87 to 2.25 s and its first reading was the real one
  (100 %, as MyeOS had shown just before), the readings were sane (4.33 to
  4.35 V, 28 to 30 °C, charging, health good), and Android's shutdown still
  wrote the shutdown values. Not tried: a start on a Warp charger, a start
  with the battery below 100 %, and a system suspend while the write runs
  (not possible in the first seconds).
- **Not changed, for now:**
  - SystemUI's start takes 0.89 s on its main thread before the lock screen
    can draw; 0.39 s of it is the accessibility `SystemActions` step.
  - The animation's fade: 25 frames (about 0.5 s) after the lock screen is
    drawn.
  - The audio HAL also waits 1 s when the sound card is not there yet at
    its first look (it retries once a second); since system_server no
    longer waits for audioserver, it does not delay the start.
  - apexd (about 1 s), the ART signature check (0.45 s), zygote's preload
    (1.0 s) and the package manager (about 1 s) are Android's own.

### MyeOS's stop, 7 December 2026

MyeOS's journal keeps each start's stop up to the moment journald itself
stops, and from there to Android's kernel `switch-time.sh` found a steady
6.7 s (6.65 to 6.74: the last of the stop and the bootloader), so the
journal shows all of the stop that varies. `switch-myeos-stop.py` reads it
(the timing script runs it when MyeOS is back; `SETTLE=N` waits until MyeOS
has been up N s before switching, since a switch just after a start meets
start-up work still going on). Of twenty switches that day, the journal
covered 1.9 to 6.9 s of the stop: 2.5 to 3 s for most switches made a minute
or more after a start, up to 6.9 s for those made within 20 s of one.

- **The file indexer held up the session; fixed.** The user's service
  manager, and everything after it, waited for LocalSearch (`localsearch-3`),
  which took 0.8 to 4 s to quit on quick-stop's SIGTERM (stopped by hand at
  any other time, 0.04 to 0.24 s): it was the last of the session to go in
  18 of 20 stops. Its index is a cache in a SQLite database that survives a
  kill, and a killed indexer does no more at its next start than a cleanly
  stopped one (17.8 s of CPU in its first 30 s either way; it rechecks its
  files at every start). `myeos-quick-stop` (myeos-slot 1.3.1, pkgrel 2, not built; installed by hand) now
  kills it 0.1 s after its SIGTERMs: killed first, its unit's
  `Restart=on-failure` had the service manager start it again, and the new
  one took as long. A drop-in makes the service manager's own stop of it a
  SIGKILL too (`localsearch-stop.conf`). The session is now gone 0.9 to
  1.0 s after the switch.
- **ModemManager's stop is capped at 3 s** (`modemmanager-stop.conf`; the
  default is 90 s). A stop takes it under 0.1 s, except while it is still
  setting the modem up, in the first 20 s or so after a start: it then
  waited about 5 s for that to give up and only then quit (two switches).
- **Left as it is: the modem's own stop.** `rmtfs -P` stops the modem when
  it stops, after NetworkManager; the kernel asks the modem to shut down and
  waits up to 5 s (fixed in the driver) for its answer. That takes 0.4 to
  0.7 s, except in a switch made while the modem is still starting, where it
  ran out the 5 s (three of some thirty stops, all within 20 s of a start).
  It is the modem saving its state, so it stays.

Five switches after the changes (three after 90 s, two just after a start)
against twelve before: from the switch to Android's kernel 8.93 s on
average instead of 10.94 s (8.55 to 9.11, against 9.35 to 13.63), the
journal ending 1.9 to 2.4 s after the switch. The modem's 5 s case did not
come up in them. No unit failed, and the indexer was killed once each time
and not started again.

### Android's stop, 7 December 2026

The tile restarts with `PowerManager.reboot()`: system_server's shutdown
(the broadcast, the activity and package managers, then the radio, which
takes 1.0 s to deregister) and then init's. Android's kernel has no pstore,
so nothing of a stop survives it; `switch-time.sh` now restarts the tile's
way (`svc power reboot`; `REBOOT=adb` for `adb reboot`) and watches the stop
live: Android's log and kernel log streamed, and from the moment the
shutdown is asked for, the services still running, every 0.2 s, from a root
adb shell (init keeps adbd and logd until its wait for the others is over;
`sys.powerctl` cannot be read, so system_server's exit marks init's
takeover). The Mac notes when the phone leaves USB (Android shows it as
"GM1920"), about when its kernel restarts.

- **Init waited 3 s for the Bluetooth HAL at every stop; fixed.** When
  system_server hands over (1.6 to 2.2 s after the restart is asked), init
  sends SIGTERM to every service but the shutdown-critical ones, the
  debugging ones and the shutdown animation's, and waits for them up to 3 s
  (half of the default shutdown timeout) before SIGKILL. Some 100 services
  end at once; the modem's peripheral manager (`vendor.per_mgr`) takes up to
  1.5 s more to shut the modem and the secure processor down; Qualcomm's
  Bluetooth HAL (`vendor.bluetooth-1-0-qti`) never ended, so init waited
  the full 3 s and then killed it. Bluetooth itself is off by then.
  `myeos-shutdown.rc` (vendor-extra) stops the HAL in init's `on shutdown`
  step, as system_server hands over; `stop` sends SIGKILL, as init would 3 s
  later. Build 20261207-2. Four stops against six before (the tile's way):
  the phone left USB 3.3 s after the restart was asked instead of 5.1 s
  (2.7 to 4.0), and Android to MyeOS took 20.2 s in all instead of 21.9 s.
  In every stop the modem's storage write (`rmt_storage` "Done Write …
  modem_fs") and its shutdown acknowledgement came before the phone went
  down, as before.
- **What is left of the stop** is system_server's own part (1.6 to 2.2 s,
  1.0 s of it the radio's deregistration, which is worth keeping) and the
  peripheral manager's modem shutdown (0 to 1.5 s); then about 0.4 s to the
  restart. The bootloader after it takes 6.9 to 7.9 s, 5 s of it its
  unlocked warning.

## Android's SAR sensor

The SAR sensor (a Semtech SX932X) tells the modem when the phone is against
the body, so that it can lower its transmit power. Until 5 December 2026
MyeOS Android had none.

- **Found** with `tools/sensors/ssc-lookup`, which asks the sensor DSP which
  sensors it has, read-only. On MyeOS Linux: one SAR sensor, `SX932X_SAR`
  (Semtech), answering in 1 ms. In Android: none, once started. During
  Android's start one appeared for a moment, so the sensors service
  (`sensors.ssc.so`) sometimes found it and then waited 3 s for an answer
  that never came ("timeout while waiting for attributes, pending = 1",
  "failed to create sensor sar"): in all three starts on 5 December, not on
  4 December.
- **Why.** Both systems run the same sensor DSP firmware
  (`SLPI.HY.2.2-00083`). MyeOS Linux gives it the phone's own stock sensor
  files (`firmware-oneplus-guacamoleg`), where the chip is at I2C address
  0x2C with IRQ 87 and two supplies. MyeOS Android's vendor files are the
  4G model's (`vendor/oneplus/guacamole`), whose `msmnile_sx932x.json` is
  Qualcomm's reference: address 0x28, IRQ 119, one supply. The 4G files do
  have the GM1920's values, in `msmnile_sx932x_op.json` under the name
  `sx932x_op_0_platform`, but this firmware only reads
  `sx932x_0_platform`. The sensor DSP keeps what it read in its registry on
  `persist` (`sensors/registry/registry/sx932x_0_platform.config`), where
  the reference values had been since an earlier system (the files are
  dated 1970, written before that system had the time).
- **Fix.** `tools/android/sar-config.py`, run by `build.sh`, writes
  `msmnile_sx932x.json` from the `_op` file with the group's name changed:
  then it is the stock file, value for value. The five settings that differ
  get version 1 instead of 0, so that the sensor DSP replaces what it
  stored on `persist` (its registry keeps an item until a config brings a
  higher version). Nothing from the vendor files is in this repository.
  The `persist` sensor files before the change are on the Mac, off the
  repository (`myeos-recovered/persist-sensors-registry-2026-12-05`).
- **Checked on 5 December 2026** (package `myeos-android-20261205`,
  installed with `--update`; only that file differs from the build before).
  At the first start the sensor DSP rewrote the stored entry itself (the
  five settings at version 1 with the stock values), so `persist` needed no
  editing by hand. `ssc-lookup sar` in Android: one sensor, `SX932X_SAR`
  (Semtech), answering in 1 ms, as on MyeOS Linux. Android lists 27
  sensors instead of 26: `SX932X_SAR` (`qti.sensor.sar`) is new beside the
  `SX9324_SAR` entry (`qti.sensor.sars`) it already had. The sensors
  service was ready 3.7 s after it started instead of 6.5 s, with no
  timeout, and DeviceStateManagerService took 4 ms instead of 3,018 ms.
  MyeOS Linux's SAR sensor is unchanged (it reads its own copy of the
  registry).
- **Not seen from here:** whether the modem now lowers its power near the
  body. Android shows the sensor but does not switch it on itself
  (`dumpsys sensorservice` lists it inactive); the modem would read it
  inside the sensor DSP, as presumably on stock OxygenOS and on MyeOS
  Linux.

## Ghost mode

Android already has the mechanism: an ephemeral user. It is removed when
another user is switched to and at every boot, and its encryption keys
(file-based encryption, one set per user) are never stored, so they are gone
with it. What it stored cannot be read back, even with the disk in hand.
Persistent mode is the owner; ghost mode is an ephemeral guest. Switching to
MyeOS is a restart, so leaving for Linux wipes it too.

- **The Ghost tile** (the MyeOS app): in the owner's user it asks ("Start
  ghost mode? Android switches to a blank user. What it stores is wiped when
  you leave ghost mode, restart or switch off, and cannot be read back
  afterwards."), then creates an ephemeral guest named Ghost
  (`NewUserRequest`, `setEphemeral`) and switches to it. In the ghost it says
  "On: tap to leave", and leaving switches back to the owner, which removes
  the ghost. If a guest that keeps its data already exists, it says so and
  does nothing.
- **Every guest is a ghost.** A framework overlay sets
  `config_guestUserEphemeral` and turns off
  `config_guestUserAllowEphemeralStateChange`, so the lock screen's and the
  user switcher's own guest is ephemeral too and cannot be made to keep its
  data.
- **Both tiles are in quick settings by default** (a SystemUI overlay
  appends them to LineageOS 24's default list), also for each new ghost, so
  the way out is there.
- To be decided: whether the ghost user's storage should also live only in
  RAM, and starting Android straight into a ghost from MyeOS's tile.

## Keeping Android off slot A

Slot A is MyeOS Linux. Three things in Android would write it or make it
active, and all three are dealt with in the build:

| | Would | Now |
|---|---|---|
| LineageOS's Updater | install an OTA to the other slot | not in the build (the MyeOS app overrides it) |
| `update_engine` (also `update_engine_sideload` in recovery) | write slot A's partitions, then make it active | refuses slot A's partition devices, `MarkSlotUnbootable` and `SetActiveBootSlot` for slot A, and preparing slot A's dynamic partitions, before anything is written (patch) |
| Qualcomm's boot HAL | make slot A active for fastbootd's `set_active` or `bootctl`, moving the eight pairs | refuses `set_active` and `unbootable` for slot A (patch); marking slot B successful at each start, which `update_verifier` does, is unchanged |

The patches are in `tools/android/patches/<project path, with + for />`;
`build.sh` applies them with `git am` (a project with a MyeOS commit among
its last 30 counts as patched). Android's own start-up marking sets the
"successful" bit on slot B's entries for `boot`, `system`, `vendor`, `odm`,
`modem`, `bluetooth` and the swap list, as on any build for this phone; it
does not touch slot A.

## A development build: what is open and what is not

MyeOS Android is built as LineageOS's `userdebug` type (`breakfast
guacamoleg` in `tools/android/build.sh`) and signed with the build system's
test keys. What that means on this build, read from the build's own
properties and LineageOS's source on the build server (8 December 2026):

| | On this build |
|---|---|
| USB debugging (adb) | Off as shipped. LineageOS sets `ro.debuggable=0` on `userdebug` builds, and adb is only on by default where that is 1 |
| Which computers adb answers | Only those accepted on the unlocked screen (`ro.adb.secure=1`). An accepted computer that has not connected for 7 days has to be accepted again, unless that limit is switched off in Developer options. No key is built in (`/adb_keys` links to a file the build does not have) |
| Root over adb | A switch in Developer options ("Rooted debugging"), off as shipped. The adb daemon of a `userdebug` build can become root when it is on; that of a `user` build cannot at all |
| `su` | Not in the build |
| SELinux | Enforcing |
| Debuggable apps, the debug ramdisk | Apps are not debuggable (`ro.debuggable=0`). The build also makes a debug ramdisk (adb without acceptance, `ro.debuggable=1`), which is not in the images `package-images.sh` packs |
| Signing | The build system's test keys, which are public: an app signed with them is taken for part of the system once it is installed |

On the phone, USB debugging and root over adb were both switched on by hand
for the work on the modem and the switch, and the way back to MyeOS without
the tile uses them ("The first start of MyeOS Android"). With both on, a
computer that was accepted is root on Android over the cable, and after the
first unlock that means the owner's data. A computer that was not accepted
gets nothing while the screen is locked. The bootloader is unlocked in any
case, as MyeOS needs it: someone holding the phone can start another
system, and what protects Android's data then is its encryption with the
PIN.

**Decided by the owner on 8 December 2026:** it stays a development build,
with both switches on, while 5G and calls on Android are still worked on
through adb's root shell.

Read on the phone that evening, in MyeOS Android (build 20261208) as root
over adb: 1 computer accepted, the Mac this work is done from. USB debugging
on, wireless debugging off, root over adb on, SELinux enforcing. The allowed
connection time is not set, which leaves the 7 days above. `/data/misc/adb`
holds `adb_keys` and `adb_temp_keys.xml`. The list is worth reading again
before a release build, and after any other computer has been connected.

A release build, when that work is done, would be:

- LineageOS's `user` type: no root over adb at all, and none of the policy
  that only development builds have. MyeOS's own policy uses none of it
  (no `userdebug_or_eng` rule, no `sys_rawio`), so it should build as it is;
  that has not been tried.
- Signed with keys of its own, made once and kept off the build server. The
  MyeOS app is signed with the platform key, so this matters for it too. A
  change of keys means Android's data starts afresh.
- USB debugging off, and another way back to MyeOS for when the tile fails,
  since the present one is adb's root shell.

## The carrier file that allows 5G (8 December 2026)

The modem picks its carrier settings file by the SIM at every start, and the
UK operators' files leave 5G out. MyeOS Linux puts `ROW_Commercial` in its
place at each start (`myeos-modem`'s `carrier-config`, with `qmicli` and
ModemManager). Android has neither tool, and until this build nothing made
the switch there: with a Three SIM it had data and calls registration but
no 5G (`docs/5G.md`, "MyeOS Android with this SIM").

**`myeos-carrier`** (`tools/android/vendor-extra/myeos-carrier`, a
`rust_binary` on the vendor partition) does it by speaking to the modem
itself: QMI over QRTR, with no library. It asks the name service for the
modem's services, reads the SIM's state (UIM), whether the modem is on a
network (NAS), and the carrier files (PDC), and selects and activates the
wanted one. The messages were taken from what `qmicli -v` sends and gets on
this phone. It follows what MyeOS Linux learnt: nothing is tried while the
SIM waits for its PIN, after a PIN not until the modem is on the network
again, and three switches at most. The files' names come from the same
`carrier.conf` as MyeOS Linux's (a link).

- **Started by init** once Android is up (`myeos-carrier.rc`, on
  `sys.boot_completed`), as root, in a domain of its own
  (`vendor_myeos_carrier`) that may use QRTR sockets and read its settings
  file and nothing else. It keeps watch for ten minutes and ends.
- **`myeos-carrier status`** prints the SIM's state, whether the modem is
  on a network and every carrier file with the active one marked. It
  changes nothing.
- **Tried on MyeOS Linux first**, where the same source builds with cargo:
  its list of 25 files and the active one matched `qmicli`'s; with the
  modem put on `H3G_UK_Commercial` it switched to `ROW_Commercial`, and the
  cell then read "5G NSA Available: yes".
- **In Android** (build of 8 December, installed with `--update`): the
  service runs in its domain with no denial, waits for the SIM's PIN and
  says so; run by hand, `status` shows the modem on `H3G_UK_Commercial`
  there, which is why Android had no 5G.
- **After the PIN, Android has 5G.** The owner typed the PIN two hours
  after the start:

  | Time | What |
  |---|---|
  | 06:54:55 | "the SIM has its PIN; waiting for the modem to be on the network" |
  | 06:55:05 | "the SIM is unlocked", then "modem chose H3G_UK_Commercial; using ROW_Commercial instead" |
  | 06:55:36 | "modem uses ROW_Commercial" |

  The radio then reported "isNrAvailable = true", "isEnDcAvailable = true"
  and "isDcNrRestricted = false", where all three had been false, and
  Android's status bar was told "NR_NSA". A download of 100 MB took 17.6 s
  (47.5 Mbit/s) with a 5G level of −110 to −111 dBm in every sample, which
  went 8 s after the download. No denial was logged for the service. This
  is the first 5G connection in MyeOS Android, on Three's network, in the
  place where MyeOS Linux has it. Not seen: the "5G" sign on the screen
  itself (the screen was off).
- **Its lines in Android's log** (tag `myeos-carrier`) are gone within a
  minute at a start: the main log holds 256 KiB and a start fills it.
  `logcat -s myeos-carrier` running from before shows them.
- **Not covered**: a change of the preferred network type in Android's
  Settings later on, which may switch 5G off as a change of modes does in
  MyeOS Linux.

`tools/android/package-images.sh` now makes the package the phone takes
from a finished build (the five Android images, the 16 firmware images,
their sums, checked against `vbmeta`); until now that was done by hand.

## Build server

The project's Hetzner build server: Ubuntu 24.04, an Intel i7-7700 (8
threads), 62 GB of RAM, mirrored hard disks. Its full GrapheneOS build for
another phone takes 7 h 48 min, so expect 8–10 hours for the first LineageOS
build, and much less after that with ccache. It also builds the owner's
GrapheneOS, so the two builds should not run at the same time.

```
ssh root@SERVER rm -rf /root/myeos-android-tools          # scp -r into an existing directory nests it
scp -r tools/android root@SERVER:/root/myeos-android-tools  # follows the links to myeos-slot's source
ssh root@SERVER /root/myeos-android-tools/build-server-setup.sh setup   # packages, user myeos, ccache 120 GB
ssh root@SERVER /root/myeos-android-tools/build-server-setup.sh init    # lineage-24.0, shallow, local manifest
ssh root@SERVER /root/myeos-android-tools/build-server-setup.sh sync    # background unit myeos-lineage-sync
ssh root@SERVER /root/myeos-android-tools/build-server-setup.sh swap    # zram + swap file, until a restart
ssh root@SERVER /root/myeos-android-tools/build-server-setup.sh build   # waits for the sync, then build.sh: m bacon
ssh root@SERVER /root/myeos-android-tools/build-server-setup.sh build MyeOS myeos-slot ...   # only these modules
ssh root@SERVER /root/myeos-android-tools/build-server-setup.sh status
```

The tree is `/home/myeos/lineage`, built as the `myeos` user. Nothing else on
the server is touched.

Memory is the limit, not the processor. LineageOS 24's analysis step
(`soong_build`) took 54 GB of the server's 62 GB and filled its 8 GB swap
partition. The machine then spent over half its time waiting on memory, near
being killed for lack of it. `build-server-setup.sh swap` adds compressed swap
in RAM (zram, 16 GB, zstd, about 6:1 here, used first) and a 32 GB swap file
(`/swap-myeos-build`). Neither survives a restart, so run it again after one.

## Order of work

1. ~~Build server set up, source synced~~ (2 December 2026).
2. ~~Build the guacamoleg tree unchanged once~~ (3 December 2026: `m bacon`
   succeeded in 12 h 6 min, 231,574 steps, an empty error log; a 1.2 GB
   `lineage-24.0-20261202-UNOFFICIAL-guacamoleg.zip` on the build server, not
   flashed). The steps: `patches/apply.sh`, then the
   firmware, then `breakfast guacamoleg && m bacon`. That shows the base
   builds before anything of ours goes in. The firmware comes from the
   phone's own slot B backup (`tools/android/radio-from-backup.sh`, the same
   output as the tree's `extract-radio.sh`), not from OxygenOS 10.0.15's
   OTA. Slot B then keeps the modem build it has. The images are kept in
   `~myeos/stock-b` on the build server.

   **The SDX50M's loader: YAAP's, checked (2 December 2026).** Neither slot
   has a stock vendor partition: both hold a custom ROM's (YAAP 13, built for
   `guacamoles`, EROFS). OxygenOS 10.0.15's OTA, the loader the tree's author
   tested, is no longer served by OnePlus. So YAAP's loader was taken apart
   (Ghidra) beside LineageOS's OnePlus 7 Pro one:

   | | OnePlus 7 Pro (LineageOS sm8150-common) | YAAP (this phone's vendor) |
   |---|---|---|
   | `ks` | the same file in both | |
   | Image table in `libmdmimgload` | 44 entries | the same 44 |
   | Image 99 (OnePlus's radio calibration backup, `mdm1oemnvbktmp`) | added only when the project is `19861` (the 7T Pro 5G McLaren); `mdm_helper` reads the project from `/proc/oplusVersion/prjName`, so on this phone (18827) it logs "NON valid project" and leaves 99 out | added, and prepared before each transfer, for every SDX50M, with no project check |
   | `libmdmdetect` | knows the SDX50M (64- and 32-bit) | knows the SDX50M (64-bit only) |

   The SDX50M asks for images 34, 25, 23, 16, 17, 99, 31, 8 and 6 (stage 3 of
   [5G.md](5G.md)). YAAP's set covers all of them. The 7 Pro's drops 99,
   which is the failure the tree's author saw. In the build, YAAP's
   `mdm_helper`, `libmdmimgload` and 64-bit `libmdmdetect` go with LineageOS's
   32-bit `libmdmdetect` and LineageOS's `liboemnvbk_img_helper`:
   - The three helper functions YAAP's files call are all exported by it.
   - Nothing sets the project there, so image 99's header gets no project
     fields, as YAAP's own helper writes it.
   - It starts `/odm/bin/oemnvbkdaemon`, which LineageOS does not ship. The
     child that fails to start just exits and `mdm_helper` does not look at
     the result, as in the tested setup.

   `LOADER-SOURCE` in the output records each file's origin, and
   `LOADER_VENDOR=<stock vendor image>` still takes the loader from another
   image. Only slot B's first boot proves it. If the SDX50M does not come up,
   `mdm_helper`'s log says which image it was asked for.

   **What Android writes on the shared modem partitions.** As OxygenOS did,
   Android rebuilds `mdm1oemnvbktmp` from `mdm_oem_stanvbk` and
   `mdm_oem_dycnvbk` before each start of the SDX50M. `ks` also saves the
   SDX50M's storage to `mdm1m9kefs1` to `3` when it asks. MyeOS Linux keeps
   that sync in files and never writes those partitions. With Android on slot
   B they are written again, and MyeOS reads them at its next start.
   **The owner agreed on 3 December 2026: Android writes them, as stock
   did.** The alternative, keeping Android's sync in files too, would have
   meant redirecting closed vendor tools. The modem-storage backup of
   2 December 2026 (on the Mac) can put the partitions back.
3. ~~The slot tool on the MyeOS side, then mark slot B unbootable~~
   (2 December 2026). A restart afterwards started slot A as before.
4. ~~Back up the MyeOS image, split userdata in half~~ (3 December 2026,
   from the rescue shell). MyeOS runs from `myeos`; `userdata` is empty.
5. ~~MyeOS Android changes~~ (3 December 2026; built, not yet on the phone):
   no cross-slot updater, with `update_engine` and the boot HAL refusing
   slot A; the switch tile on the Android side (with `myeos-slot` 1.3.0);
   ghost mode. The full build after them took 26 min (ccache) and made
   `lineage-24.0-20261203-UNOFFICIAL-guacamoleg.zip` (1.2 GB, an A/B OTA:
   `payload.bin`), on the build server. In its images: the MyeOS app and
   both overlays, `myeos-slot` with its `.rc` and config, the guard in
   `update_engine`, `update_engine_sideload` and both boot HALs (recovery's
   too), and no Updater (only LineageOS's `init.lineage-updater.rc` is left,
   which makes an empty download folder). Still to come: the slot-B updater, run from MyeOS (it
   is the installer's job too), and starting straight into a ghost from
   MyeOS's tile. None of it can be tried before slot B has Android on it.
6. ~~The owner's decision on Android writing the shared modem partitions~~
   (3 December 2026: yes, as stock; above). ~~Flash slot B and mark it
   bootable~~ (3 December 2026, "Installing MyeOS Android"). ~~Start it~~
   (3 December 2026, "The first start of MyeOS Android"): it runs, and the
   way back to MyeOS worked from adb's root shell.
7. The fixes from the first start, in one build: the two SELinux rules for
   the MyeOS tile, `myeos-slot` 1.3.1, `myeos-ssr.rc` and the quick settings
   default (built 3 December 2026: 29 min, the neverallow checks passed; in
   the images: both rules in the vendor policy, `myeos-ssr.rc`, `myeos-slot`
   1.3.1 and both tile lists; `avbtool` verifies them; against the first
   install only `boot`, `system`, `vendor` and `vbmeta` differ, `dtbo` and
   the 16 firmware images are the same; a 1.4 GB package on the build
   server). ~~Then `install-android.sh --update`~~ (3 December 2026,
   "Installing MyeOS Android"). ~~The MyeOS tile~~ (works, 3 December
   2026) and ~~a clean switch from MyeOS~~ (`myeos-5g-off`, the same day).
   Next on the phone: ghost mode and the refusals of slot A. Then the
   SDX50M on Android.
