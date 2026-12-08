# Upgrading MyeOS Linux

MyeOS Linux follows Alpine edge and postmarketOS edge: about 1,300 packages,
of which a few hundred change every month. This page is how they are
upgraded on the phone: in steps, with a trial on a copy first and a way back.
The tools are in `tools/upgrade/`.

It covers the packages from the repositories. It does not cover the packages
MyeOS builds itself (`tools/packages/README.md`), the kernel in `boot_a`, or
MyeOS Android.

## In short

From the computer, with the phone on its cable:

```sh
tools/upgrade/upgrade.sh plan --refresh   # what would change, what stops it
tools/upgrade/upgrade.sh trial            # the whole upgrade on a copy; read its report
tools/upgrade/upgrade.sh apply            # copies the system aside, then the real one
#   restart the phone
tools/upgrade/upgrade.sh check            # and try the phone by hand
```

If the phone misbehaves afterwards, or does not start:

```sh
tools/upgrade/upgrade.sh rollback
```

Never `apk upgrade` by hand: it upgrades the running system with no trial
and no copy to go back to. GNOME Software's Updates page would do the same
with one tap, so MyeOS switches that page off (`myeos-branding`, a default
for `org.gnome.software allow-updates`); apps are still installed from
Software.

## What can go wrong, and what stands in its way

| What can go wrong | What stands in its way |
|---|---|
| A repository gets a higher version of a package MyeOS builds itself (the shell, the sensor proxy, the device package, and since 8 December 2026 ModemManager with the patch that lets an incoming call over 4G through, `docs/CALLS.md`), and the upgrade replaces MyeOS's | `plan` stops. It knows these packages by their source: every folder under `pmaports/` here that has an `APKBUILD`. A new build of MyeOS's own, put in the phone's folder repository, is let through |
| A new package carries a file that one of MyeOS's packages owns | apk refuses, in the trial, where it costs nothing |
| A program MyeOS built against the old libraries no longer finds a library or a symbol in the new ones | The trial has the C library's loader try every program and library of MyeOS's own packages, and of no package, in the upgraded copy |
| A package file that was changed by hand on the phone is overwritten | `plan` stops and names the file and its package |
| A file that was put on the phone by hand, in no package, is in the way of a new one | The trial lists every such file the upgrade replaced or removed |
| A package's install script fails on this phone | The trial runs every script, on the copy |
| The connection drops, or the computer sleeps, half way through | `trial` and `apply` run on the phone as a systemd unit; `upgrade.sh` picks their output up again |
| The package lists move between the trial and the upgrade | `apply` installs from apk's cache with the network off, and stops unless apk would install exactly what the trial did |
| The new versions misbehave when they run: no session, no modem, no sound | `check` after the restart, the owner's own try, and `rollback` |
| The phone does not start at all | `rollback` from the bootloader: the rescue shell is in `boot_a`, which an upgrade does not write |

## The steps

### plan

`upgrade.sh plan` asks apk what an upgrade would do (`apk upgrade
--simulate`) with the package lists the phone has, and changes nothing but
its own notes in `/var/lib/myeos-upgrade`. `--refresh` fetches new lists
first, as `apk update` does; nothing else in these tools ever does, so that a
trial and the upgrade after it see the same lists.

It prints how many packages change and how much there is to download, and
stops for the three things that can be known beforehand: a package MyeOS
builds itself replaced by a repository's, a hand-changed package file about
to be overwritten, and too little room on the disk. It
also lists the configuration files changed on this phone whose packages are
replaced. apk never overwrites those: the package's new version arrives
beside the file as `NAME.apk-new`.

### trial

`upgrade.sh trial` copies `/usr`, `/etc` and `/boot` (3.4 GB, about a minute)
to `/var/lib/myeos-upgrade/trial` and has apk upgrade the copy (`apk --root`),
packages' scripts and triggers included. The running system is not touched.
The packages are downloaded at this point, into apk's cache, where the real
upgrade finds them. Downloads go over Wi-Fi only; where the phone's way out is
mobile data it stops (`ANY_NETWORK=1` to go on).

What the scripts can reach of the running phone while they run in the copy:
`/proc` read-only, a `/dev` with nothing of the phone's in it, an empty
`/run` (so no systemd, udev or D-Bus), no `/sys`, and of `/var` only apk's
cache.

Its report says:

- what apk did, with its errors and warnings and the packages' own messages;
- how many files changed, and of those the ones to look at: files in no
  package that the upgrade replaced or removed, and hand-changed package
  files it overwrote;
- which configuration files got an `.apk-new` beside them;
- which units the upgrade switches on or off;
- whether the initramfs was made anew, and which files came and went in it;
- whether the programs the upgrade did not replace still load: those of
  MyeOS's own packages, built against the old libraries, and those in no
  package. One that does not fails the trial.

A trial that passed is what `apply` installs. `--keep` leaves the copy for a
look; otherwise it is deleted at the end.

What a trial cannot show is how the new programs behave when they run. That
is what the copy made by `apply` is for.

### apply

`upgrade.sh apply` first checks that apk, with the network off, would install
exactly what the trial installed. Then:

1. It copies `/usr`, `/etc` and `/boot` to
   `/var/lib/myeos-upgrade/before-DATE`, with the list of packages, a
   checksum of `boot_a` and `rollback.sh` itself. This is the way back.
2. It upgrades the running system from the cache.
3. It writes down what now differs in `/etc` from the copy
   (`etc-changes`), for a rollback that leaves later changes alone.

The battery has to be at 30 % or charging. The running programs are still the
old ones afterwards: restart the phone.

### check

`upgrade.sh check`, after the restart: units that failed, in the system and in
the session; that MyeOS's own packages are the ones from before; hand-changed
files that are no longer so; MyeOS's units and the 5G guard; the modem's state
and the networks; SSH's limits; whether the initramfs is new. It ends with the
list of things only a person can try: a call each way, an SMS, mobile data
and 5G, Wi-Fi, sound, the cameras, rotation, haptics, the launcher, the
switch to Android and back.

Run `tools/check.py --phone` as well: it runs MyeOS's own tests on the phone,
now with the upgraded shell and Python.

### rollback

`upgrade.sh rollback` restarts the phone into the rescue shell
(`tools/slot/rescue.sh`), mounts the root and boot filesystems there and runs
the copy's `rollback.sh`:

- `/usr` is exchanged whole with the copy, by two renames: the programs, the
  libraries and apk's record of what is installed go back together.
- In `/etc`, only what the upgrade changed goes back, so a Wi-Fi network or a
  PIN set since then stays. If the upgrade never got as far as writing that
  list, `/etc` is exchanged whole.
- In `/boot`, the files that differ are copied back.

Then MyeOS starts and `check` runs. Nothing is deleted: the upgraded `/usr`
and the replaced files are kept in `after-DATE` beside the copy. `/var` and
`/home` are not put back; a program that has rewritten its own data for a
new version keeps the new data.

A rollback puts `/usr` back whole, so it also undoes what was installed
after the upgrade: a package that is not in the copy goes off the phone,
with apk's record of it, and one the copy has in an earlier version goes
back to that version. All of them have to be installed again. `upgrade.sh
status` lists them, from the copy's `packages` and `plan` against what is
installed now, and `rollback` shows that list before it asks. On the night
of the first run the list was: `myeos-call-audio` (not in the copy), and
MyeOS's build of ModemManager (five packages), `myeos-modem` 1-r10 and
`myeos-branding` 1-r8 (earlier versions in the copy). The first three are
what calls need (`docs/CALLS.md`), so they go on again first.

From a phone that no longer starts: with the phone in the bootloader
(fastboot), run `upgrade.sh rollback BOOT_A.IMG` with a copy of boot_a's
image; the rescue shell is then started from memory and nothing is written
to get there.

Do not start a rollback while the computer's screen is locked: on a Mac the
rescue shell's network does not come up then (`tools/slot/README.md`).

### rehearse

`upgrade.sh rehearse` tries the way back where it would run, and touches
nothing of the system. It restarts the phone into the rescue shell, mounts
the root and boot filesystems as `rollback` does, and runs `rollback.sh`'s
tests there: 51 cases on pretend systems made on the root filesystem itself,
with the initramfs's own shell and tools. Then it starts MyeOS again. Run it
before relying on the way back for the first time, and again after a change
to the initramfs or to `rollback.sh`.

What the tests print is kept on the phone (`rehearse.log`) and read once
MyeOS is up again; the verdict is that file's last line. Over the rescue
shell's serial port, which is the way in when its network does not come up,
a command's output does not always come back.

`upgrade.sh rehearse BOOT_A.IMG` does the same with a boot image that is not
on the phone yet: it restarts into the bootloader, starts that image from
memory with its rescue shell, runs the tests and goes on into MyeOS on that
image. Nothing is written. This is how a new image for `boot_a` is tried
before it is written.

### clean

`upgrade.sh clean` lists what is kept on the phone from earlier upgrades and
trials; `clean --yes` deletes it. The copy of the last upgrade stays until it
is deleted by hand: keep it until the upgrade has been lived with for some
days.

## The boot image

An upgrade does not write `boot_a`. Where it changes what goes in the
initramfs, the packages' scripts make a new `/boot/initramfs` and
`/boot/boot.img`, and the phone goes on starting with the old initramfs in
`boot_a`, which mounts the root filesystem as before.

To bring `boot_a` up to date afterwards. MyeOS's own versions of three of the
initramfs's steps (`pmaports/main/myeos-boost/initramfs-functions.sh`) are
written against postmarketOS's, so after an upgrade of
`postmarketos-initramfs` run `tools/check.py --phone` first: it runs
`test-initramfs-functions.sh` on the phone. Then, with the computer's screen
unlocked:

```sh
scp myeos:/boot/boot.img .
tools/5g/boot-a-image.sh boot.img boot_a.img      # never write /boot/boot.img itself
tools/upgrade/upgrade.sh rehearse boot_a.img      # from memory: its rescue shell, then MyeOS on it
tools/upgrade/upgrade.sh check                    # and a look at the phone
```

Only then write it, on the phone as root, keeping the image it replaces, and
read it back:

```sh
dd if=/dev/disk/by-partlabel/boot_a of=/var/lib/boot_a-before-WHAT.img bs=4M
dd if=boot_a.img of=/dev/disk/by-partlabel/boot_a bs=4M conv=fsync; sync
cmp -n "$(stat -c %s boot_a.img)" /dev/disk/by-partlabel/boot_a boot_a.img
```

Restart once to see it start from flash (the kernel's "Freeing initrd
memory" line gives the initramfs's size, which tells the old from the new).
Keep a copy of the new image and of the one from before on the computer: the
way into the rescue shell from the bootloader needs the first, and a backup
on the phone is no use when the phone does not start
(`tools/boot/README.md`, "Where the boot images from before are").

## What is kept on the phone

All in `/var/lib/myeos-upgrade`:

| Path | What it is |
|---|---|
| `tools/` | `on-phone.sh`, `report.py`, `rollback.sh`, `keep-origins`, as last copied over |
| `plan.list` | The last plan: one line per package, `kind name old new` |
| `trial.log`, `trial-report.txt` | apk's own words in the last trial, and its report |
| `run-trial.log`, `run-apply.log` | What the last `trial` and `apply` printed, kept by the systemd unit they ran as |
| `rehearse.log` | What `rollback.sh`'s tests printed in the rescue shell at the last `rehearse` |
| `trial.ok` | The plan of a trial that passed and has not been applied yet |
| `trial/` | The trial's copy, while it runs or after `--keep` |
| `before-DATE/` | The copy an upgrade was applied over: `usr`, `etc`, `boot`, the list of `packages`, the `plan`, `apply.log`, `etc-changes`, `rollback.sh` (3.4 GB) |
| `before` | A link to the last of those |
| `after-DATE/` | After a rollback: what it replaced |

## The first run (8 December 2026)

The phone had 1,304 packages and had not been upgraded since late November.

- **The plan.** By that day's lists: 272 packages to upgrade and 4 new ones,
  432 MB to download, more than half of it the compiler and Rust that
  modules are built with on the phone. Among them systemd 262.2 to 263-rc1,
  ModemManager and libqmi from October's snapshot to November's, PipeWire
  1.6.11 to 1.6.12, wpa_supplicant 2.11 to 2.12.1, GDM 51.0 to 51.2, GLib,
  GJS and GTK. Not in it: the kernel, the device and firmware packages, the
  shell (MyeOS's build is release 18, the repositories have 8), mutter and
  the sensor proxy. Nothing stopped it. Sixteen configuration files changed
  on the phone belong to packages it replaced (`fstab`, `gdm/custom.conf`,
  five of tuned's, `passwd`, `group`, `shadow` and the like); all were kept.
- **The first trial failed, on a real conflict.** Alpine 3.25.0's
  `alpine-release` now carries `/usr/lib/os-release`, which
  `myeos-branding` owns. apk refused to write over it and ended with an
  error. An upgrade of the running phone would have ended the same way, with
  that package half installed. `myeos-branding` 1-r7 names `alpine-release`
  among the packages it may take files from; it went in with the upgrade.
- **The second trial passed**, in two minutes: 277 packages; 1,809 files
  changed, 1,748 added, 209 removed. One file of no package was replaced:
  MyeOS's copy of systemd's `99-systemd.rules`, written anew from the new
  systemd's file by `myeos-udev-systemd-rules`, as intended. Twelve units
  switched on, all new in systemd 263: seven sockets for its metrics and
  reports, three more sockets, `systemd-machine-tags` and
  `systemd-efivars-clear`. The initramfs made anew with the same 608 files,
  three libraries under new version numbers. All 198 programs and libraries
  of MyeOS's own packages and of no package still loaded.
- **The way back was rehearsed** in the rescue shell before the upgrade: 51
  of 51 cases, 32 s from the restart to MyeOS answering again.
- **The upgrade** took two minutes: half a minute for apk's audit, a minute
  for the copy (3.4 GB), 49 s for apk. No error, no warning; 1,308 packages,
  none behind. 44 files and folders in `/etc` differ from the copy: the 16
  `.apk-new` files, the 8 unit links made in `/etc`, linux-pam's and
  polkit's files in `/etc/security` and `/etc/pam.d`, which now come from
  `/usr`, and a handful the packages changed.
- **After the restart:** no failed unit in the system or the session, MyeOS's
  units as before, the 5G modem linked, SSH's limits in force. Every test of
  `tools/check.py --phone` passed, the initramfs's functions against the new
  `postmarketos-initramfs` included. The lock screen came 8.6 and 9.2 s after
  the kernel's start in the first two starts, against 8.0 to 9.5 s in the
  three before.
- **One fault from the new versions: the Wi-Fi interface's name.** From
  systemd 263, udev names a network interface that has an alias in the
  device tree after that alias, and the phone's Wi-Fi (`wifi0`) came up as
  `wld0` instead of `wlan0`. The saved Wi-Fi networks are tied to `wlan0`
  and did not connect; `myeos-quick-stop` and `tools/5g/mobile-get.py` name
  `wlan0` too. `70-wlan-name.link` in the device package (release 15, put
  on the phone by hand as that package's later releases are) keeps the
  kernel's name; after a restart the interface was `wlan0` and Wi-Fi
  connected by itself. No trial can show this kind of fault: the name is
  given when the interface appears on a running system.
- **GNOME Software's Updates page** is switched off since that day
  (`myeos-branding` 1-r8).
- **The boot image** followed the same afternoon. The image built from the
  upgraded phone's `/boot/boot.img` was started from memory, with its rescue
  shell, and then written to `boot_a` and started from flash: no failed unit,
  Wi-Fi as `wlan0` (the new initramfs has no link files and no rule that
  names network interfaces, so the name is still given in the system), the
  lock screen 9.2 s after the kernel's start. The image from before is on the
  phone as `/var/lib/boot_a-before-upgrade-initramfs.img` and on the Mac.
- **The way back, rehearsed again on the new image:** 51 of 51 cases in the
  rescue shell that is now in `boot_a`, 29 s from the restart to MyeOS
  answering. That took a second run. On the first, when the image was
  started from memory, the Mac's screen had locked, the shell was reached
  over its serial port, and the tests' output did not come back; `rehearse`
  keeps the output on the phone since then.

## The routine

- **When.** Every few weeks, and before any work that needs today's
  libraries (building `gnome-shell-mobile` against them, for one). Not on a
  day the phone is needed: edge carries release candidates.
- **How.** The four commands at the top, with the phone on its charger and
  its owner there for the restart and the try by hand. Read the trial's
  report before `apply`.
- **Afterwards.** `tools/check.py --phone`; the boot image if the initramfs
  changed; a line in `CHANGELOG.md`; `clean` once the next upgrade's copy
  has replaced this one.
- **When `plan` stops for one of MyeOS's packages.** A repository now has a
  higher version than MyeOS's build. Build MyeOS's anew from the newer source
  (`tools/packages/build.sh`) and install it first, or hold the package at
  its version with `apk add 'NAME=VERSION'` until that is done. ModemManager
  is the likeliest to be first: Alpine packages snapshots of it, and went
  from one of 5 October to one of 17 November between this phone's install
  and its first upgrade. After an upgrade that brings a new ModemManager,
  MyeOS's or not, try an incoming call.
