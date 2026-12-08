# MyeOS Android: the build and the switch timing

What MyeOS Android (LineageOS 24 on slot B) is built with, and the tools that
time a switch between the two systems. The plan, what the two slots share,
and what each change is for are in `docs/MYEOS-ANDROID.md`.

Installing a build on the phone is not here: that is
`../slot/install-android.sh`.

## Building

| File | Runs on | What it does |
|---|---|---|
| `build-server-setup.sh setup\|init\|sync\|swap\|build\|status` | Build server, as root | Sets up a LineageOS 24.0 build on an Ubuntu 24.04 server, from a copy of this folder: packages and a build user, `repo init` with the local manifest, the sync and the build as systemd units. Everything goes in the build user's home; each step can be run again |
| `build.sh [TREE] [IMAGE DIR]` | Build server, as the build user | The build itself, in five steps: the device tree's own patches, MyeOS's patches from `patches/`, `vendor-extra/` copied to `vendor/extra`, the phone's own firmware made into a vendor tree, then `m bacon` (a `userdebug` build) |
| `local_manifests/` | (data) | `myeos-guacamoleg.xml`: LineageOS's own trees for the OnePlus 7 Pro, and the unofficial tree for the 5G model pinned to the commit that was read before it was used |
| `radio-from-backup.sh IMAGES TREE [SLOT]` | Build server | Makes `vendor/oneplus/guacamoleg` from the phone's own partition images: the 5G model's firmware and the 5G modem's loader. The images are OnePlus's; they stay on the build machine and go in no repository |
| `sar-config.py DIR` | Build server (`build.sh` runs it) | Writes the SAR sensor's settings as this phone's sensor DSP reads them; the 4G model's vendor files carry them under a name it never looks for (`docs/MYEOS-ANDROID.md`, "Android's SAR sensor") |
| `package-images.sh NAME [TREE] [OUT]` | Build server, as the build user | Packs a finished build for the phone: the five Android images (`system` and `vendor` unsparsed), the 16 firmware images and their sums, checked against `vbmeta` first, in one `.tar.zst`. What `../slot/install-android.sh` takes |

## MyeOS's patches to LineageOS

`patches/` has one folder per project of the tree, its path written with `+`
for `/`. `build.sh` applies them and skips any that is already applied.

| Project | Patch |
|---|---|
| `device/oneplus/guacamoleg` | Include `vendor/extra`'s board config |
| `device/oneplus/sm8150-common` | The audio HAL without its battery listener (a quicker start) |
| `frameworks/base` | MyeOS's animation from the first moment of a restart or shutdown |
| `hardware/qcom-caf/bootctrl` | Refuse to make slot A active or unbootable |
| `kernel/oneplus/sm8150` | The battery gauge's power-up settings written beside the start, not in its way |
| `system/update_engine` | Never write slot A or make it active |

The two "slot A" patches are what keeps Android from ever touching MyeOS
Linux.

## What MyeOS adds: `vendor-extra/`

Copied to `vendor/extra`, which LineageOS inherits.

| Path | What it is |
|---|---|
| `vendor-extra/product.mk`, `vendor-extra/BoardConfigExtra.mk` | What the product gains (the app, the overlays, the slot tool, the init files, the shutdown animation) and the board side (the SELinux policy, the boot animation) |
| `vendor-extra/MyeOS/` | The MyeOS app: the "MyeOS" quick settings tile, which restarts into MyeOS Linux after asking, and the "Ghost" tile for ghost mode. It takes the place of LineageOS's Updater, which would write the other slot |
| `vendor-extra/myeos-slot/` | `myeos-slot` for Android's vendor partition, with the init file that runs it when the tile asks. `main.rs` and `slot.conf` are links to `pmaports/main/myeos-slot`: one source for both systems |
| `vendor-extra/myeos-carrier/` | `myeos-carrier` for Android's vendor partition, with its init file: puts the carrier settings file that allows 5G in place of the one the modem picks by the SIM, as `carrier-config` does in MyeOS Linux, by speaking to the modem itself (QMI over QRTR; the notes at the top of `main.rs`). `carrier.conf` is a link to `pmaports/main/myeos-modem`: one list for both systems. `Cargo.toml` is for building and trying it on MyeOS Linux. It also keeps the operator's settings for calls: read from the modem before the file is replaced and written back after, which is what gives the caller's number on Three (`docs/CALLS.md`). `cargo test` there checks that part's logic |
| `vendor-extra/init/` | Two init files: a quicker stop (`myeos-shutdown.rc`), and a crash of the 5G modem that no longer resets the whole phone (`myeos-ssr.rc`) |
| `vendor-extra/media/` | MyeOS's boot and shutdown animations for Android, made by `branding/make-android-animation.sh` |
| `vendor-extra/overlay/` | Two overlays: every guest user is ephemeral (ghost mode), and the two tiles are in quick settings by default |
| `vendor-extra/sepolicy/` | The SELinux policy for the above: the app may ask for a switch and read the answer, `myeos-slot` may read the partition tables, `myeos-carrier` may speak to the modem |

## Timing a switch

| File | Runs on | What it does |
|---|---|---|
| `switch-time.sh OUTDIR` | Computer | One round trip, MyeOS to Android and back, timed on the computer's clock, with Android's start logs saved. Needs MyeOS running with its session locked (it refuses otherwise) and adb authorised on Android |
| `switch-fixstream.py STREAM` | Computer | Takes the constant offset out of a streamed Android log's times after Android has set its clock |
| `switch-myeos-stop.py` | Computer | MyeOS's stop at a switch, from that start's journal: when the session, ModemManager and the modem's storage service had stopped |

The timings these gave are in `docs/MYEOS-ANDROID.md`, "How long a switch
takes".
