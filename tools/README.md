# The tools: an index

Everything here is run by hand: tests, measuring tools, the scripts each
piece of the port was brought up with, and the build of MyeOS Android. What
the phone runs by itself is in the packages under `pmaports/`.

"Computer" below is the machine the phone is plugged into, with an SSH host
called `myeos` that logs in to the phone over the USB link. "Phone" is MyeOS
Linux; most tools there need root.

## Which tool for which job

| Job | Tool | Runs on |
|---|---|---|
| Check the repository before pushing | `check.py`; `hooks/pre-push` runs its quick part at every push | Computer |
| Build MyeOS's packages, and compare them with the phone before installing | `packages/build.sh`, `packages/compare-pkg.sh` | Computer, then phone |
| Upgrade MyeOS Linux's packages, with a trial on a copy first and a way back | `upgrade/upgrade.sh plan\|trial\|apply\|check\|rollback` | Computer |
| Build the image that goes in `boot_a` | `5g/boot-a-image.sh` (the only way it is built; `/boot/boot.img` is not it) | Computer |
| Open the rescue shell, run a command in it, leave it | `slot/rescue.sh enter\|run\|linux\|status` | Computer |
| Install or update MyeOS Android on slot B | `slot/install-android.sh` | Phone |
| Build MyeOS Android | `android/build-server-setup.sh`, `android/build.sh` | Build server |
| Time a switch to Android and back | `android/switch-time.sh` | Computer |
| See what a start does before the shell | `boot/trace-boot.sh`, `boot/udev-events.sh` (arm, restart the phone, fetch), then `boot/boot-trace.py`, `boot/udev-events.py` | Computer |
| See what the shell does while it starts | `shell/perf-boot.sh` with `shell/perf-shell.py`; `shell/shell-trace.py` for log lines at each step | Computer; `shell-trace.py` on the phone |
| Load the shell patches that wait for a package build | `shell/fixes.sh install\|remove\|status` | Computer |
| A picture of the phone's screen as it is | `screen/look.sh` | Computer, phone unlocked |
| Capture the launcher off-screen, or try it in the real session | `launcher/launcher.sh shot\|try\|untry` | Computer |
| Does mobile data carry traffic, and where does it stop | `5g/lte-data-test.sh` | Phone |
| Watch for a 5G leg | `5g/nr-watch.sh` at a desk, `5g/walk-test.sh` on a walk | Phone |
| Read the main modem's own log, or the 5G modem's | `5g/diag-direct.py`, `5g/x50-diag.py` | Phone |
| List the crashes and the IOMMU faults in the journal | `logs/crashes.py`, `logs/iommu-faults.py` | Phone |
| Check what each camera offers and grab a frame | `camera/camprobe.py`, `camera/camtest.py` | Phone |

## The folders

| Folder | What is in it | Runs on | Read more |
|---|---|---|---|
| `5g/` | What the 5G modem was brought up with, stage by stage, and the tests for mobile data and 5G | Phone, a few on the computer | `5g/README.md`, `docs/5G.md` |
| `android/` | MyeOS Android: the build server's setup, the build, MyeOS's patches and additions to LineageOS, switch timing | Build server, computer | `android/README.md`, `docs/MYEOS-ANDROID.md` |
| `boot/` | Tracing a start from the root filesystem's first program to the shell, and reading the traces | Computer | `boot/README.md` |
| `bringup/` | Helpers from the first bring-up on the Windows build machine; a record, not maintained | That machine | `bringup/README.md` |
| `camera/` | Camera checks without the app, and a touch simulator | Phone | `camera/README.md`, `docs/CAMERA-APP.md` |
| `hooks/` | git's pre-push hook | Computer | Below; `README.md`, "Before pushing" |
| `launcher/` | Capturing the launcher and the quick settings tiles off-screen, trying the launcher, timing app launches | Computer and phone | `launcher/README.md`, `docs/LAUNCHER.md` |
| `logo/` | Reader and writer for the bootloader's pictures | Anywhere | Below; `docs/MYEOS-ANDROID.md` |
| `logs/` | Readers for the journal's crash records and IOMMU faults | Phone | Below; `docs/FAULTS.md` |
| `packages/` | Building MyeOS's packages on a build server and checking them against the phone | Computer, phone | `packages/README.md` |
| `proximity/` | What the search for a proximity sensor was made with: a reader for the sensor hub, a module for the infrared light's supply | Phone | `proximity/README.md`, `docs/CALLS.md`, "The screen at the ear" |
| `screen/` | A screenshot of the phone as it is | Computer | Below |
| `sensors/` | A lister for the sensor DSP's sensors | Phone, either system | Below; `docs/MYEOS-ANDROID.md`, "Android's SAR sensor" |
| `shell/` | Timing GNOME Shell's start, and the overlay that loads shell patches before a package has them | Computer, phone | `shell/README.md` |
| `slot/` | Tests for `myeos-slot` on copies of the partition tables, the Android installer, the rescue shell from the computer | Phone, computer | `slot/README.md`, `docs/MYEOS-ANDROID.md` |
| `ultrasound/` | The ultrasound proximity sensor in MyeOS Linux: the module that switches the engine in the audio DSP on and reads it, the device tree's link for it, and the tool it was found with | Built on the phone; the image tool on the computer | `ultrasound/README.md`, `docs/CALLS.md`, "The screen at the ear" |
| `upgrade/` | Upgrading MyeOS Linux's packages in steps: a plan, a trial on a copy, the upgrade with the system copied aside, a check, a way back | Computer, phone | `upgrade/README.md`, `docs/UPGRADE.md` |
| `usb-link/` | A fixed address for the USB network link, and a way to attach the phone afresh on a Mac | Phone, Mac | Below; `docs/5G.md`, "What is done about the USB link" |
| `warp/` | The Warp charging module | Built on the phone | Below; `docs/WARP.md` |
| `wifi/` | `wifi/ath10k/`: the Wi-Fi driver built without its 3 s wait at every disconnect | Built on the phone | `wifi/ath10k/README.md` |

## Files at the top

| File | What it is |
|---|---|
| `check.py` | Every check the repository has, in one command: syntax, package checksums, nothing that identifies a phone or a person, this index, the tests. `check.py --help` says the rest |
| `check-allow.txt` | The public constants the identifier check may find (a public DNS resolver's address, partition type GUIDs that are the same on every device) |

## Folders without a page of their own

**`hooks/`**

| File | What it is |
|---|---|
| `hooks/pre-push` | git's pre-push hook: runs `check.py --push`, which looks at the commits going out and then at the files as they are. `check.py --install-hook` links it into `.git/hooks` |

**`logo/`**

| File | What it is |
|---|---|
| `logo/oneplus-logo.py` | `list`, `extract` and `replace` for the pictures in an image of the OnePlus `LOGO` partition (the bootloader's boot logo and warnings). Works on a file, never on the phone's partition |

**`logs/`** (as root on the phone; `docs/FAULTS.md` has what they found)

| File | What it is |
|---|---|
| `logs/crashes.py` | One line for each crash the journal knows of: when, the program, the signal, whether it fell while the system or the session was stopping, the top of its stack |
| `logs/iommu-faults.py` | The IOMMU's "Unhandled context fault" lines by start: how many starts have them, which stream and address region, when after the kernel's start |

**`screen/`**

| File | What it is |
|---|---|
| `screen/look.sh` | On the computer: takes a screenshot with GNOME's own shortcut and copies it over. The phone has to be unlocked |
| `screen/keys.py` | On the phone, as root: presses keys through a virtual keyboard. `look.sh` copies it over and runs it |

**`sensors/`**

| File | What it is |
|---|---|
| `sensors/ssc-lookup.c` | Asks the sensor DSP which sensors it has for a data type and how long each takes to answer. Read-only. Built static on MyeOS Linux, it also runs in MyeOS Android from a root shell |

**`usb-link/`** (installed by hand; not yet in a package)

| File | What it is |
|---|---|
| `usb-link/myeos-usb-fixed-mac` | On the phone: gives the USB network link the same address at every start, so that a Mac whose screen is locked still sets the link up after a restart |
| `usb-link/myeos-usb-fixed-mac.service` | The unit that runs it once, early in a start |
| `usb-link/usb-replug.c` | On a Mac: makes macOS attach a USB device afresh, as if the cable had been pulled. For a phone left without a network interface; it does not help while the Mac is still locked |

**`warp/`** (built on the phone and loaded at start-up; `docs/WARP.md`)

| File | What it is |
|---|---|
| `warp/myeos_warp.c` | The Warp Charge 30 module: talks to the phone's fast-charge microcontroller so that a Warp adapter charges at its full current |
| `warp/Makefile` | Builds it out of tree against the kernel tree prepared on the phone |
| `warp/myeos-warp.conf` | The modprobe setting that switches Warp charging on from start-up |

## Keeping this index true

`check.py` fails when a file under `tools/` is named nowhere. The rule: each
file must be named in the nearest `README.md` going up from its folder. A
folder's own page may cover a whole sub-folder by naming it with its slash
(`vendor-extra/`), and a numbered patch by its number. This index, the last
stop, must name every folder directly under `tools/`, and each file of a
folder that has no page of its own by its path, as above.
