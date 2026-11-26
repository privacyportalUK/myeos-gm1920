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
| Touch | Samsung S6SY761 (alternative: Synaptics S3706) | i2c-5 @0x48 / @0x20 |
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
| Flashing | Y | – |
| USB networking | Y | – |
| Touch | Y | – |
| Screen | P (simplefb only) | – |
| Wi-Fi | N | – |
| Mobile data | N | – |
| SMS | N | – |
| Calls | N | – |
| GPS | N | – |
| Battery | untested | – |
| 3D acceleration | untested | – |
| Accelerometer / sensors | untested | – |
| Audio | untested | – |
| Bluetooth | untested | – |
| Camera | untested | – |
| XWayland | untested | – |
| Full disk encryption | untested | – |

## Sources this builds on

- Kernel: [soc/qualcomm-sm8150/linux](https://gitlab.nura.eco/soc/qualcomm-sm8150/linux), branch `sm8150/7.4-rc1-wip`
- Packages: [nura/pmaports](https://gitlab.nura.eco/nura/pmaports) (`device-oneplus-guacamole`, `linux-postmarketos-qcom-sm8150`)
- Tooling: [nura/pmbootstrap](https://gitlab.nura.eco/nura/pmbootstrap)

## Repository layout

- `reference/upstream-dts/`: the current SM8150 device trees from the Nura kernel fork, used as the starting point and for comparison.

Device packages, kernel patches and firmware packaging scripts are added here as the port progresses.

## Not in this repository

Partition backups, proprietary firmware blobs and anything that identifies a
specific phone (IMEI/EFS, persist, serial number) are deliberately excluded
(see `.gitignore`). Firmware is extracted from your own device at build time.
