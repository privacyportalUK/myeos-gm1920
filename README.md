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
| Mobile data | N | untested (modem and IPA are up; no SIM in the test phone yet) |
| SMS | N | untested (no SIM yet) |
| Calls | N | untested (no SIM yet; q6voice drivers are built) |
| GPS | N | untested |
| Battery | untested | Y (gauge is a bq27411; charging status not verified) |
| 3D acceleration | untested | Y (GNOME Shell on freedreno; one GPU fault seen in the log) |
| Accelerometer / sensors | untested | Y (accelerometer, light, proximity, compass through the SLPI) |
| Audio | untested | P (speaker path plays without errors, not confirmed by ear; microphones and headset not done) |
| Bluetooth | untested | P (controller up, scanning finds devices; pairing and audio untested) |
| Camera | untested | N (no mainline camera drivers for this board) |
| XWayland | untested | untested (installed) |
| Full disk encryption | untested | untested |

## Sources this builds on

- Kernel: [soc/qualcomm-sm8150/linux](https://gitlab.nura.eco/soc/qualcomm-sm8150/linux), branch `sm8150/7.4-rc1-wip`
- Packages: [nura/pmaports](https://gitlab.nura.eco/nura/pmaports) (`device-oneplus-guacamole`, `linux-postmarketos-qcom-sm8150`)
- Tooling: [nura/pmbootstrap](https://gitlab.nura.eco/nura/pmbootstrap)

## Repository layout

- `kernel/patches/`: the patch series on top of the Nura SM8150 kernel (`sm8150/7.4-rc1-wip`): panel driver, device tree, call audio, and the fixes for RPMh reads, the sensor DSP (FastRPC), Wi-Fi (ath10k) and QRTR.
- `kernel/arch`, `kernel/drivers`, `kernel/sound`: the new files from that series, for reading without applying it.
- `pmaports/device/testing/`: `device-`, `linux-` and `firmware-oneplus-guacamoleg` packages.
- `scripts/`: firmware extraction from your own partition dumps, kernel build and packaging.
- `tools/`: helpers used during bring-up (downstream DTB query, test boot images, journal pull, module install over SSH).
- `reference/upstream-dts/`: the SM8150 device trees from the Nura kernel fork, used for comparison.
## Not in this repository

Partition backups, proprietary firmware blobs and anything that identifies a
specific phone (IMEI/EFS, persist, serial number) are deliberately excluded
(see `.gitignore`). Firmware is extracted from your own device at build time.
