# MyeOS for the OnePlus 7 Pro 5G (GM1920)

<img src="branding/myeos-boot.gif" alt="MyeOS boot animation" width="200" align="right">

MyeOS is built by PrivacyPortal. It is a derivative of
[Nura](https://nura.eco) (formerly postmarketOS) with GNOME Shell Mobile, on
the mainline Linux kernel: the packages, kernel tree and tooling come from
those projects, and this repository holds what is added or changed for this
phone and for MyeOS.

It targets the
**OnePlus 7 Pro 5G** (model GM1920, Android device name `OnePlus7ProNR`,
codename `guacamoleg`) on the mainline Linux kernel.

The goal is every feature on the
[OnePlus 7 Pro wiki page](https://wiki.nura.eco/wiki/OnePlus_7_Pro_(oneplus-guacamole))
working in full, including the ones marked broken, partial or untested.

## Why a separate port

Nura's existing `oneplus-guacamole` package targets the 4G OnePlus 7 Pro
(GM1910/GM1911/GM1913/GM1917). The 5G variant differs:

- It has an extra Qualcomm SDX50M (X50) 5G modem and different modem firmware (`SM8150_GENFUSION_PACK`).
- Its partition layout is different: it adds a `5gdump` partition, and `userdata` is `sda20`, not `sda19`.
- Its downstream board ID is `qcom,board-id = <0x1010008 0x01>` (project 18827) and `qcom,msm-id = <0x153 0x20000>`.

## Hardware (from the running downstream kernel)

| Block | Part | Downstream bus |
|---|---|---|
| SoC | Qualcomm SM8150 (Snapdragon 855) | |
| Display | Samsung AMOLED, DSC command mode, 1440x3120 (`dsi_samsung_oneplus_dsc_cmd`) | DSI0 |
| Touch | Samsung S6SY761 (alternative: Synaptics S3706) | Y |
| Speaker amps | 2x NXP TFA98xx | i2c-0 @0x34, @0x35 |
| Audio codec | WCD9340 (Tavil) | SLIMbus + SPI |
| USB-C audio switch | FSA4480 | i2c-0 @0x42 |
| Fuel gauge | TI BQ27541 | i2c-3 @0x55 |
| Fast charge MCU | OnePlus Warp/Dash | i2c-3 @0x26 |
| Haptics | Awinic AW8697 | i2c-2 @0x5a |
| Pop-up camera hall sensors | MagnaChip M1120 (up/down) | i2c-1 @0x0c, @0x0d |
| NFC | NXP PN5xx | i2c-4 @0x28 |
| Wi-Fi / Bluetooth | Qualcomm WCN3990 | SNOC / UART |

## Feature status

Where things stand today (works, works in part, does not work, not tested
yet) is in [STATUS.md](STATUS.md); what changed and when is in
[CHANGELOG.md](CHANGELOG.md).

The phone also runs kernel patches 0042 to 0051 (earpiece and second
microphone, the two back cameras, the focus motor), which have not been pushed
from the build machine yet; `kernel/patches` here has 0001 to 0041, 0052 and 0053 (written,
not in the phone's kernel yet).


The table compares this port with what the wiki lists for the 4G 7 Pro. STATUS.md has the detail and how each
row was checked.

| Feature | Wiki (7 Pro) | 7 Pro 5G (this port) |
|---|---|---|
| Flashing | Y | Y (root filesystem image on `myeos`, the first half of what was `userdata`; kernel in `boot_a`; needs an empty DTBO) |
| USB networking | Y | Y (NCM, SSH on 172.16.42.1 by key only; USB ID changed so Windows does not bind its ADB driver) |
| Touch | Y | Y |
| Screen | P (simplefb only) | Y (DSI panel driver with DSC, backlight) |
| Wi-Fi | N | Y (2.4 and 5 GHz; needs the three ath10k quirks in `kernel/patches`) |
| Mobile data | N | Y (LTE; see "Modem" below for what it needs. The present test SIM is kept off the internet by its operator: see STATUS.md) |
| SMS | N | Y (confirmed by the owner) |
| Calls | N | P (outgoing: confirmed by the owner, and on 8 December over 4G on a network without 2G and 3G, heard clearly. Incoming calls arrive since that day, with a patched ModemManager, and with the caller's number since `myeos-modem` keeps Three's settings for calls on the carrier file that allows 5G; in MyeOS Android callers still show as unknown. Mute and a call's volume are not yet tried or done: `docs/CALLS.md`) |
| GPS | N | Y (through the modem; position fix indoors with GPS, GLONASS, Galileo and BeiDou satellites once location is enabled) |
| Battery | untested | Y (gauge is a bq27411; charges to 4.35 V with the charger fix; a flat battery is held in early boot until it has charged to 5 %; see "Charging") |
| 3D acceleration | untested | Y (GNOME Shell on freedreno at 90 Hz; see GPU stability) |
| Accelerometer / sensors | untested | Y (accelerometer, light, proximity, compass through the SLPI) |
| Audio | untested | P (speaker, earpiece and both microphones work for apps, measured by recording one with the other and confirmed by the owner by ear; for a call's sound see Calls. Headset audio over USB-C is not done. Earpiece and second microphone need kernel patches not yet in this repository) |
| Bluetooth | untested | P (controller up, scanning finds devices; pairing and audio untested) |
| Camera | untested | P (main and telephoto back cameras at up to 2048x1536 and 30 frames/s, autofocus on the main one, with the MyeOS Camera app: see `docs/CAMERA-APP.md`. Dark in low light, no focus on the telephoto; ultra-wide, front camera, pop-up motor and video not started. The camera drivers are kernel patches not yet in this repository) |
| XWayland | untested | Y (starts on demand; a GTK app run with the X11 backend gets an X11 window managed by the shell) |
| Full disk encryption | untested | untested |
| Login and lock screen | - | Y (number pad on both, for any PIN length; full keyboard for other passwords and in landscape) |
| Haptics | untested | Y (new `aw8697` driver; feedbackd drives it; on-screen keyboard and PIN pad vibrate, with a quick settings toggle; key tap 60 ms at full strength, chosen by the owner; shorter pulses are too brief to feel) |
| Auto-rotation | - | Y (accelerometer axes corrected with a mount matrix; both landscape sides, never upside down; Auto Rotate toggle in quick settings) |
| Boot screen | - | P (no kernel log; bootloader logo, then the MyeOS animation; not yet confirmed by eye) |
| Display refresh | - | 90 Hz (89.8 frames/s measured; `panel_oneplus_guacamole.refresh=60` selects 60 Hz) |
| Launcher | - | Text launcher: pinned apps, then all apps by name, no icons; each name is a full-width row, hold one to pin or unpin. Seen by the owner; it runs as a trial copy until the shell package is rebuilt: see `docs/LAUNCHER.md` |
| GPU stability | - | Y (kernel patch 0039: the Adreno 640 reads colour buffers in 64K blocks, so GPU addresses are now 64K-aligned; before it, translation faults and GPU resets lost textures) |
| Low Power Mode | - | Y (the Power Saver switch slows the big cores and the GPU, dims the screen and locks after 30 s; on by itself at 20 % battery and off at 80 %; see `docs/POWER.md`. Switching by itself has not been seen on a real discharge yet) |
| Warp charging | - | P (works with a Warp adapter: about 2.7 A into the battery against 1.95 A without, a kernel module in `tools/warp/` loaded at start-up; the lock screen shows the level to 0.1 % and "Warp charging"; see `docs/WARP.md`) |
| Auto-lock | - | Y (quick settings tile: screen off and locked after 30 s to 30 min, or never; Low Power Mode keeps a time you chose; see `docs/POWER.md`. Not yet used by the owner) |
| Mobile signal in the top bar | - | Y (5G, 4G, 3G or 2G with up to five bars, live, or No signal, No SIM, SIM locked, SOS, Off; 5G only while really on 5G; replaces GNOME's cellular icon; see `docs/CELLULAR.md`) |
| 5G | - | P (connected for the first time on 8 December 2026, on Three's network: a 5G leg on band n78 during a download, kept through one of 90 s at 46 Mbit/s. Tested in one place with a weak 5G signal, where 4G alone is nearly as fast; the SDX50M is brought up and linked to the main modem at every start. MyeOS Android on slot B connects to 5G there too. See `docs/5G.md`) |
| Second system | - | Y (MyeOS Android, LineageOS 24, on slot B; a tile on each side restarts into the other in about 20 s. See `docs/MYEOS-ANDROID.md`) |
| Suspend | - | N (switched off; see STATUS.md) |

### Modem

The internal modem (MPSS.HE, "GENFUSION" build) reads the SIM, registers on LTE and carries data. Four things had to be right:

- **SIM tray.** The modem has one physical slot, on the UIM1 pins (GPIO 109-112, `vreg_l4c`). The tray carries a card on each face and only one face reaches UIM1; a card on the other face sits on UIM2 (GPIO 105-107, `vreg_l5c`), which this firmware never probes and refuses to switch to. The symptom is `no-atr-received`. The tray-detect switch is wired to both GPIO 108 and 112 and follows the tray, not the card.
- **`fw_devlink.sync_state=timeout` on the kernel command line.** The camera clock controller has no driver, so `sync_state()` never ran for `rpmhpd`, and until it runs `rpmhpd` votes the highest corner for every power domain in both the active and sleep sets, MSS included. The modem then sleeps without its rail collapsing, and asserts on wake-up in `qsf_hl_seq.c` (`rflm_qlnk_ls_retry_cnt < 2`) a few seconds after going online. The device package installs the option in `/usr/lib/kernel-cmdline.d/`.
- **The IPA v4.1 endpoint fix** in `kernel/patches`: the AP modem TX channel and endpoint IDs were swapped, which oopsed with the RTNL held as soon as `rmnet_ipa0` was opened.
- **An APN.** NetworkManager needs a `gsm` connection with the operator's APN: `wap.vodafone.co.uk` on the first test SIM; for Tesco Mobile, whose SIMs the provider list does not tell from O2's, `myeos-modem` adds a profile (`prepay.tesco-mobile.com`).

Notes for debugging:

- `/sys/kernel/debug/gpio` shows the output latch for pins with output-enable set, not the pad level. Read `GPIO_IN_OUT` bit 0 through `/dev/mem` instead.
- `/sys/kernel/debug/qcom_stats/modem` counts the modem's sleeps; the assert followed the first sleep after the radio went idle.
- The modem reports operating mode `shutting-down` until something sets it online. That is how this firmware starts.
- While the modem was asserting with a registered SIM, the whole phone reset instead of restarting only the modem. That has not been looked at since the assert went away.

Still open: suspend (after a suspend/resume cycle the modem stopped answering over GLINK; not retested since the power-domain fix) and the rest of 5G (the SDX50M is powered, loaded with its firmware and linked to the main modem at every start by `myeos-5g`, with a bridge in QRTR so that the two modems hear of each other; on 8 December 2026 Three's network added a 5G leg during downloads, the first 5G connection, tested in one place with a weak 5G signal: see `docs/5G.md`).

### Charging

`kernel/patches` carries a fix for `qcom_smbx` on PM8150B: the driver programmed the float voltage and the charge currents with the PMI8998 encodings, so a 4.35 V battery limit became a 4.75 V float voltage and every current was doubled. Do not use the charger driver from the base kernel with a battery node that sets `voltage-max-design-microvolt` without that patch.

A wall charger gives about 1.9 A. A computer's USB port gives 500 mA, which is less than the phone uses when it is busy, and suspend is disabled, so the phone can run flat while plugged in. Flat, it used to restart about every 50 seconds: UPower powered it off at 2 % and the cable switched it back on. An initramfs hook now holds it at a charging screen until 5 %, and Low Power Mode stretches what is left. Both are in `pmaports/main/myeos-power`; the measurements are in `docs/POWER.md`.

## Sources this builds on

- Kernel: [soc/qualcomm-sm8150/linux](https://gitlab.nura.eco/soc/qualcomm-sm8150/linux), branch `sm8150/7.4-rc1-wip`
- Packages: [nura/pmaports](https://gitlab.nura.eco/nura/pmaports) (`device-oneplus-guacamole`, `linux-postmarketos-qcom-sm8150`)
- Tooling: [nura/pmbootstrap](https://gitlab.nura.eco/nura/pmbootstrap)

## Repository layout

- `kernel/patches/`: the patch series on top of the Nura SM8150 kernel (`sm8150/7.4-rc1-wip`): panel driver, device tree, call audio, and the fixes for RPMh reads, the sensor DSP (FastRPC), Wi-Fi (ath10k) and QRTR.
- `kernel/arch`, `kernel/drivers`, `kernel/sound`: the new files from that series, for reading without applying it.
- `pmaports/device/testing/`: `device-`, `linux-` and `firmware-oneplus-guacamoleg` packages.
- `pmaports/temp/iio-sensor-proxy/`: Alpine's package plus a patch that can suppress the upside-down orientation.
- `pmaports/temp/modemmanager/`: Alpine's package plus a patch that keeps an incoming call the modem reports without the caller's number (`docs/CALLS.md`).
- `pmaports/extra-repos/systemd/gnome-shell-mobile/`: the Nura shell package plus `0009-authPrompt-PIN-pad-...patch` (number pad on the login screen and a confirm key; only "digits only or not" is remembered, never the length), `0010` (haptic feedback for the keyboard and PIN pad with a quick settings toggle) and `0011` (keyboard instead of the pad in landscape).
- `pmaports/main/myeos-branding/`: the MyeOS name (`os-release`), boot animation, wallpaper, icon and default look.
- `branding/`: the logo, animation and wallpaper generator (`make-logo.py`) and its outputs.
- `pmaports/main/myeos-security/`: auto-reboot, the duress credential, starting locked, and SSH by key and over USB only; design and limits in `docs/SECURITY.md`.
- `pmaports/main/myeos-boost/`: the touch boost and everything done for a quicker start (read-ahead, the initramfs steps, udev's replay, unit ordering); the measurements are in `docs/PERFORMANCE.md` and `tools/boot/README.md`.
- `pmaports/main/myeos-power/`: the charge hold for a flat battery (an initramfs hook) and Low Power Mode; what they do and the measurements in `docs/POWER.md`.
- `pmaports/main/myeos-5g/`: brings the 5G modem up at every start and links it to the main modem (`docs/5G.md`, twelfth step).
- `pmaports/main/myeos-modem/`: runs the main modem on a carrier file that allows 5G (`docs/5G.md`) and keeps the operator's settings for calls on it, which is what shows the caller's number (`docs/CALLS.md`).
- `pmaports/main/myeos-call-audio/`: a call's sound (earpiece, speaker, mute) and GNOME Calls in the background (`docs/CALLS.md`).
- `pmaports/main/myeos-camera/`: the MyeOS Camera app; what works, how it does it and how to test it in `docs/CAMERA-APP.md`.
- `docs/ANDROID.md`: the Android container plan and what is in place.
- `pmaports/main/myeos-slot/` and `tools/slot/`: `myeos-slot`, A/B slot control (qbootctl cannot be used on this phone), and its tests on copies of the partition tables.
- `docs/MYEOS-ANDROID.md` and `tools/android/`: MyeOS Android, a full LineageOS 24 (Android 17) on slot B beside MyeOS Linux on slot A: the plan, what the two slots share, and the build server's setup.
- `docs/WARP.md`: Warp charging: the hardware, the protocol, and the module in `tools/warp/`.
- `docs/LAUNCHER.md`: the text launcher's design, the rules it follows, and how to capture it off-screen; `tools/launcher/` is the capture tool.
- `docs/5G.md`: how the 5G modem is wired, what mainline lacks for it, and the order of work.
- `docs/PERFORMANCE.md`: the measured performance audit, including the assessment of a Rust rewrite, and the second look of 2 December (touch boost `myeos-boost`, the lost CPU floor, package work at idle priority).
- `tools/README.md`: the index of everything under `tools/`: which tool for which job, what each folder holds, where it runs and which document says more.
- `tools/boot/` and `tools/shell/`: how a start is traced and profiled, before the session and inside GNOME Shell, with what each found (their README files); `tools/shell/fixes.sh` also loads the shell patches that wait for a package build.
- `tools/wifi/`, `tools/warp/`: the Wi-Fi and Warp charging modules as built on the phone.
- `tools/sensors/`, `tools/logo/`: a lister for the sensor DSP's sensors; a reader and writer for the bootloader's pictures.
- `tools/check.py`: every check the repository has, in one command (syntax, package checksums, nothing that identifies a phone or a person, the tools' index, the tests); `tools/hooks/pre-push` runs the quick ones before anything is pushed. See "Before pushing" below.
- `tools/upgrade/` and `docs/UPGRADE.md`: upgrading the repositories' packages on the phone in steps: a plan, a trial of the whole upgrade on a copy, the upgrade itself with the system copied aside first, a check, and a way back through the rescue shell.
- `tools/packages/`: builds MyeOS's packages on a build server and compares them with the phone before they are installed.
- `tools/logs/` and `docs/FAULTS.md`: readers for the journal's crash records and IOMMU faults, and what each fault in the logs is.
- `scripts/`: firmware extraction from your own partition dumps, kernel build and packaging.
- `tools/bringup/`: helpers from the first bring-up on the build machine (downstream DTB query, test boot images, journal pull, module install over SSH); a record, not maintained.
- `tools/5g/`: what the stages of `docs/5G.md` were done with: a test boot image with PCIe switched on, the 5G modem's power-on sequence, a patch that gives the MHI PCI driver an entry for it, a module that hands an MHI channel to a script, the Sahara server that sends the modem its firmware, answers its storage sync and collects its crash dump (with a self-test), a QRTR service lister and packet tracers (live, and from the first moment of a boot), a helper that asks the main modem what it wants for the link to the 5G modem, a way to run a rebuilt IPA driver for one boot, a way to have the 5G modem read memory the phone's processor may not (`x50-peek.py`), a way to tell a modem that another processor has started (`ssctl-event.py`), the patches to that driver for the 5G modem's link (`ipa-imp`: the microcontroller's commands and a first proxy) and scripts that try them, a mobile data test that compares the modem's counters with the phone's, a viewer for the raw frames on the modem data link, a script that starts a test image and gets back from it, a guard that brings an unreachable test boot back, a check for modules built on the phone, and readers for its pins and boot registers.
- `tools/usb-link/`: a fixed address for the phone's USB network link, so that a Mac whose screen is locked does not ignore the phone after a restart, and a tool for the Mac that attaches the phone afresh without touching the cable. See `docs/5G.md`, stage 5, second step.
- `tools/screen/`: a picture of the phone's screen as it is, through GNOME's own screenshot shortcut (`look.sh`, run on the Mac).
- `tools/camera/`: camera checks that run on the phone (what each camera offers, frame rates, a frame grab) and a touch simulator for testing apps without a finger.
- `reference/upstream-dts/`: the SM8150 device trees from the Nura kernel fork, used for comparison.

## Before pushing

```sh
tools/check.py                  # about ten seconds: syntax, packages, identifiers, the tools' index, the tests
tools/check.py --phone          # under a minute more: what needs the phone (its shell, root, the Rust build)
tools/check.py --install-hook   # once: the quick checks then run before every push
```

The hook also looks at the commits themselves: at every line they add, so that something put in and
taken out again does not go out in the history, at their messages (no AI attribution lines) and at the
author's address. `tools/check.py --help` says what each check is, and how the private list of this
phone's own identifiers is made (`--collect`): the checks then look for those word for word. That list
stays on the computer.

## Not in this repository

Partition backups, proprietary firmware blobs and anything that identifies a
specific phone (IMEI/EFS, persist, serial number) are deliberately excluded
(see `.gitignore`). Firmware is extracted from your own device at build time.
