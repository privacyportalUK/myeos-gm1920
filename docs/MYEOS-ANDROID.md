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
| boot, dtbo, vbmeta, system, vendor, odm | userdata (sda20, 226 GB) |
| firmware: abl, xbl, xbl_config, tz, hyp, aop, devcfg, keymaster, cmnlib, cmnlib64, qupfw, storsec, modem, dsp, bluetooth, LOGO | persist, modemst1, modemst2, fsg (the modem's settings and calibration) |
| | metadata, misc |

What follows from that:

1. **userdata holds MyeOS's root filesystem** (a disk image inside it, as
   `loop0p2`), so Android cannot have it. It gets split: a partition renamed
   for MyeOS, and a new `userdata` for Android, whose fstab and recovery
   expect that name. MyeOS finds its root by UUID, not by partition name. The
   MyeOS image has to be backed up first; the 64-partition stock backup does
   not include userdata.
2. **LineageOS's updater writes the other slot**, which here is MyeOS. It
   comes out of the build. Android updates are written to slot B's partitions
   only, by our own updater.
3. **The modem's settings (modemst, fsg, persist) are shared.** The two slots
   already run different builds of the same modem firmware (MPSS
   1.5.3.c1-00017; slot A build .251110, slot B the newer .299167), as on any
   A/B phone across an update, so sharing them is normal. What to avoid is
   giving slot B an older modem build than it has now.
4. **Switching slots.** `qbootctl` cannot write this phone's partition table
   (`gpt_disk_commit: Invalid args`). The MyeOS side needs its own tool. It
   sets the A/B attribute bits (active, priority, tries, successful,
   unbootable) of each slot's partitions in both the primary and the backup
   GPT, with their CRCs. It is tested on a copy of the GPT before the phone's.
   On the Android side, the boot control HAL already does this (it is what
   OTAs use). A system app with the right permission calls it and restarts.
5. Until slot B has a system on it, it is marked unbootable, so that a failed
   boot of A never falls through to an empty B.

## Ghost mode

Android already has the mechanism: an ephemeral user. It is removed when
another user is switched to and at every boot, and its encryption keys
(file-based encryption, one set per user) are destroyed with it. What it
stored cannot be read back, even with the disk in hand. Persistent mode is
the owner; ghost mode is an ephemeral user, entered from the lock screen or a
tile. Switching to MyeOS is a restart, so leaving for Linux wipes it too. To
be decided: whether the ghost user's storage should also live only in RAM.

## Build server

The project's Hetzner build server: Ubuntu 24.04, an Intel i7-7700 (8
threads), 62 GB of RAM, mirrored hard disks. Its full GrapheneOS build for
another phone takes 7 h 48 min, so expect 8–10 hours for the first LineageOS
build, and much less after that with ccache. It also builds the owner's
GrapheneOS, so the two builds should not run at the same time.

```
scp -r tools/android root@SERVER:/root/myeos-android-tools
ssh root@SERVER /root/myeos-android-tools/build-server-setup.sh setup   # packages, user myeos, ccache 120 GB
ssh root@SERVER /root/myeos-android-tools/build-server-setup.sh init    # lineage-24.0, shallow, local manifest
ssh root@SERVER /root/myeos-android-tools/build-server-setup.sh sync    # background unit myeos-lineage-sync
ssh root@SERVER /root/myeos-android-tools/build-server-setup.sh status
```

The tree is `/home/myeos/lineage`, built as the `myeos` user. Nothing else on
the server is touched.

## Order of work

1. ~~Build server set up~~; source sync running (2 December 2026).
2. Build the guacamoleg tree unchanged once: `patches/apply.sh`, then the
   firmware, then `breakfast guacamoleg && m bacon`. That shows the base
   builds before anything of ours goes in. The firmware comes from the
   phone's own slot B backup (`tools/android/radio-from-backup.sh`, the same
   output as the tree's `extract-radio.sh`), not from OxygenOS 10.0.15's
   OTA. Slot B then keeps the modem build it has. The images are kept in
   `~myeos/stock-b` on the build server.

   **The SDX50M's loader is not settled.** Neither slot has a stock vendor
   partition. Both hold a custom ROM's (YAAP 13, built for `guacamoles`, EROFS).
   Its loader (`ks`, `mdm_helper`, `libmdmimgload`, 64-bit `libmdmdetect`) is
   a 5G-model one, but nothing shows it knows this model's project (18827).
   The tree's author found the OnePlus 7 Pro's loader leaves out an image and
   crashes the phone. It also has no 32-bit `libmdmdetect`, so that one comes
   from sm8150-common (it only detects the modem). `LOADER-SOURCE` in the
   output records each file's origin. The tested loader is OxygenOS 10.0.15's,
   from its full OTA, but OnePlus no longer serves that file and only
   unofficial mirrors have it. So the first build is a compile test. Before
   flashing, put the 5G model's own loader in with `LOADER_VENDOR=<stock
   vendor image>`, or show that YAAP's sends every image the SDX50M asks for
   (MyeOS's `x50-up` sees those requests on the Linux side).
3. The slot tool on the MyeOS side, then mark slot B unbootable.
4. Back up the MyeOS image, then split userdata. The sizes are still to be
   decided.
5. MyeOS Android changes: no cross-slot updater, a slot-B updater, the switch
   tile, ghost mode.
6. Flash slot B and boot it; the switch tile on the MyeOS side.
