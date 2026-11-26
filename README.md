# Nura (GNOME Mobile) on the OnePlus 7 Pro 5G

Porting [Nura](https://nura.eco) (formerly postmarketOS) with GNOME Mobile to the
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

The baseline is what the wiki lists for the 4G 7 Pro. The 5G column is updated as work lands.

| Feature | Wiki (7 Pro) | 7 Pro 5G (this port) |
|---|---|---|
| Flashing | Y | Y (rootfs in `system_a`, kernel via `fastboot boot`; needs an empty DTBO) |
| USB networking | Y | Y (NCM, SSH on 172.16.42.1; USB ID changed so Windows does not bind its ADB driver) |
| Touch | Y | Y |
| Screen | P (simplefb only) | Y (DSI panel driver with DSC, backlight) |
| Wi-Fi | N | Y (2.4 and 5 GHz; needs the three ath10k quirks in `kernel/patches`) |
| Mobile data | N | P (registers on LTE and gets an IP address, then the modem asserts and the phone resets; see "Modem" below) |
| SMS | N | untested (SIM is read and the modem registers; blocked by the modem assert) |
| Calls | N | untested (blocked by the modem assert; q6voice drivers are built) |
| GPS | N | untested |
| Battery | untested | Y (gauge is a bq27411; charging status not verified) |
| 3D acceleration | untested | Y (GNOME Shell on freedreno; one GPU fault seen in the log) |
| Accelerometer / sensors | untested | Y (accelerometer, light, proximity, compass through the SLPI) |
| Audio | untested | P (speaker path plays without errors, not confirmed by ear; microphones and headset not done) |
| Bluetooth | untested | P (controller up, scanning finds devices; pairing and audio untested) |
| Camera | untested | N (no mainline camera drivers for this board) |
| XWayland | untested | untested (installed) |
| Full disk encryption | untested | untested |
| Login and lock screen | - | Y (number pad on both, for any PIN length; full keyboard for other passwords) |

### Modem

The internal modem (MPSS.HE, "GENFUSION" build) reads the SIM, registers on LTE and brings up a data bearer, but is not usable yet because it crashes shortly afterwards.

- **SIM tray:** the modem has one physical slot, on the UIM1 pins (GPIO 109-112, `vreg_l4c`). The tray carries a card on each face and only one face reaches UIM1; a card on the other face sits on UIM2 (GPIO 105-107, `vreg_l5c`), which this firmware never probes and refuses to switch to. The symptom is `no-atr-received`. The tray-detect switch is wired to both GPIO 108 and 112 and follows the tray, not the card.
- **Reading the pins:** `/sys/kernel/debug/gpio` shows the output latch for pins with output-enable set, not the pad level. Read `GPIO_IN_OUT` bit 0 through `/dev/mem` instead.
- **Registration and data:** with the card on UIM1 the modem registers on the home network, attaches, and gets an IPv4 address on `qmapmux0.0`. This needed the IPA v4.1 endpoint fix in `kernel/patches` (the AP modem TX channel and endpoint IDs were swapped, which oopsed with the RTNL held as soon as `rmnet_ipa0` was opened).
- **Open: QLink assert.** Some seconds after going online the modem asserts in `qsf_hl_seq.c` (`rflm_qlnk_ls_retry_cnt < 2`). Without a data session the kernel recovers the modem; with one active the whole phone resets about ten seconds after `connected`. It is not known yet which link fails. LTE itself works, and the SDX50M is not booted (no esoc/MHI support), so the 5G side is the first suspect.
- **Open: suspend.** After a suspend/resume cycle the modem stops answering over GLINK and everything that talks to it blocks, including logins.
- The modem reports operating mode `shutting-down` until something sets it online. That is how this firmware starts.

Until the assert is fixed, keep mobile data off (`nmcli radio wwan off`): with it on, the phone resets on every boot.

## Sources this builds on

- Kernel: [soc/qualcomm-sm8150/linux](https://gitlab.nura.eco/soc/qualcomm-sm8150/linux), branch `sm8150/7.4-rc1-wip`
- Packages: [nura/pmaports](https://gitlab.nura.eco/nura/pmaports) (`device-oneplus-guacamole`, `linux-postmarketos-qcom-sm8150`)
- Tooling: [nura/pmbootstrap](https://gitlab.nura.eco/nura/pmbootstrap)

## Repository layout

- `kernel/patches/`: the patch series on top of the Nura SM8150 kernel (`sm8150/7.4-rc1-wip`): panel driver, device tree, call audio, and the fixes for RPMh reads, the sensor DSP (FastRPC), Wi-Fi (ath10k) and QRTR.
- `kernel/arch`, `kernel/drivers`, `kernel/sound`: the new files from that series, for reading without applying it.
- `pmaports/device/testing/`: `device-`, `linux-` and `firmware-oneplus-guacamoleg` packages.
- `pmaports/extra-repos/systemd/gnome-shell-mobile/`: the Nura shell package plus `0009-authPrompt-PIN-pad-...patch` (number pad on the login screen and a confirm key; only "digits only or not" is remembered, never the length).
- `scripts/`: firmware extraction from your own partition dumps, kernel build and packaging.
- `tools/`: helpers used during bring-up (downstream DTB query, test boot images, journal pull, module install over SSH).
- `reference/upstream-dts/`: the SM8150 device trees from the Nura kernel fork, used for comparison.
## Not in this repository

Partition backups, proprietary firmware blobs and anything that identifies a
specific phone (IMEI/EFS, persist, serial number) are deliberately excluded
(see `.gitignore`). Firmware is extracted from your own device at build time.
