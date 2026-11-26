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
| Mobile data | N | N (modem boots, but the SIM gives no ATR and switching the radio on makes the modem assert on its QLink to the transceiver; see "Modem" below) |
| SMS | N | N (blocked by the modem problem) |
| Calls | N | N (blocked by the modem problem; q6voice drivers are built) |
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

The internal modem (MPSS.HE, "GENFUSION" build) starts and answers QMI, but is not usable yet:

- It reports operating mode `shutting-down` from the moment it boots, before anything talks to it.
- The SIM is reported as `no-atr-received`. During each power-up attempt the modem muxes GPIO 109-111 to `uim1`, yet clock, reset and data never read high. Forcing `vreg_l9c` on at 1.8 V from Linux changes nothing, and neither do `clk_ignore_unused pd_ignore_unused regulator_ignore_unused`.
- Setting the mode to `online` makes it assert in `qsf_hl_seq.c` (`rflm_qlnk_ls_retry_cnt < 2`): no QLink to the RF transceiver. With remoteproc coredumps enabled this resets the whole phone.
- The SDX50M has no UIM driver in its firmware, so the SIM belongs to the internal modem. The SDX50M itself is not booted (no esoc/MHI support yet).

Everything points at the SIM and RF supplies not coming up for the modem; what the Android kernel does to make that happen is not found yet.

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
