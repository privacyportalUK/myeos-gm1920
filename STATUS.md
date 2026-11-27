# Status: milestone 1 (26 November 2026)

OnePlus 7 Pro 5G (GM1920, `oneplus-guacamoleg`), mainline kernel 7.4-rc1 with the
patch series in `kernel/patches`, GNOME Shell Mobile 48.

"Confirmed by the owner" means a person used the feature on the phone. "Checked
from the system" means logs, registers or screenshots say it works but nobody
has used it by hand.

## Works

| Area | State | How it was checked |
|---|---|---|
| Boot and flashing | Rootfs in `system_a`, kernel in `boot_a`, empty DTBO | Boots unattended |
| Display | DSI panel with DSC, backlight | Confirmed by the owner |
| Touch | Samsung S6SY761 | Confirmed by the owner |
| 3D acceleration | GNOME Shell on freedreno (Adreno 640) | Checked from the system; one GPU fault seen once |
| USB networking | NCM, SSH on 172.16.42.1 | In daily use for development |
| Wi-Fi | 2.4 and 5 GHz (WCN3990, three ath10k quirks) | Confirmed by the owner |
| SIM, LTE registration | One slot on UIM1; see README "Modem" | Confirmed by the owner (signal bars) |
| Mobile data | LTE, ping, DNS and HTTPS with Wi-Fi off | Checked from the system |
| Calls | Voice call both ways | Confirmed by the owner |
| SMS | Sent and received | Confirmed by the owner |
| Battery and charging | bq27411 gauge; 4.35 V float, 1.95 A, with the `qcom_smbx` fix | Checked from the charger registers |
| Sensors | Accelerometer, light, proximity, compass through the SLPI | Checked from the system |
| Auto-rotation | Portrait and both landscape sides, never upside down, Auto Rotate toggle | Confirmed by the owner |
| Haptics | New `aw8697` driver; keyboard and PIN pad taps (60 ms); Keyboard Haptics toggle | Confirmed by the owner |
| Login and lock screen | Number pad for numeric passwords of any length, keyboard otherwise and in landscape | Confirmed by the owner |
| GPU stability | No GPU faults in a soak of 38 quick-settings and 12 unlock-pad cycles plus a 10 s drag at 90 Hz, after kernel patch 0039 (64K-aligned GPU addresses). Before it, the same test gave 4 to 20 faults, some ending in a GPU reset that lost textures | Kernel log, and confirmed by the owner on the panel |
| Auto-reboot | Restarts the phone after 18 h locked (`myeos-auto-reboot`). Without disk encryption this only ends the session | Dry-run tested with a short limit |
| Android apps | Android 13 (plain LineageOS image, no Google software) runs in a container; apps open from the launcher's Android section; network works. SELinux is off inside it. See `docs/ANDROID.md` | Checked by screenshot, not yet used by the owner |
| GPS | Position fix through the modem with GPS, GLONASS, Galileo and BeiDou satellites | Checked from the NMEA output, indoors |
| XWayland | Starts on demand; an app run with the X11 backend gets an X11 window | Checked with `xprop` and a screenshot |
| Speaker | Plays. It was silent for apps before kernel patch 0041: the amplifiers lost their "configured" flag at every power-down and the driver set it only once | Measured: a tone played on the speaker and recorded by the phone's microphone, amplitude 0.5 before, 7800 after; and confirmed by the owner by ear |
| Microphone | The bottom microphone records for apps (kernel patch 0040 clocks the codec for capture; the device package adds a "Mic" input) | Measured: recording level rises from about 60 to about 1250 while the vibration motor runs |
| Boot screen, kernel log | No kernel text or console takeover during boot | Checked from the boot log, not confirmed by eye |

## Does not work

| Area | State |
|---|---|
| Duress credential | Written and tested in dry-run mode and against a throw-away LUKS file, but it cannot be armed on this phone: the disk is not encrypted, so there is no key to destroy. See `docs/SECURITY.md` |
| 5G | The SDX50M modem is never booted; there is no esoc/MHI support for it |
| Camera | No mainline camera drivers for this board (front pop-up motor included) |
| Suspend | Disabled (`sleep.target` and `suspend.target` are masked). Before the power-domain fix the modem stopped answering after resume, and the Wi-Fi and sensor DSPs crashed around suspend |
| Second microphone, earpiece output, headset | Only the bottom microphone and one "Speaker" output are defined for apps. The second microphone (AMIC3) showed no response in the same test that proved the main one; the earpiece is not a separate output; USB-C headset audio is not wired up |
| Modem crash recovery | While the modem was asserting, the whole phone reset instead of only the modem restarting. Not investigated since the assert was fixed |
| Rotation after a sensor service restart | If `iio-sensor-proxy` restarts, the shell does not subscribe to the accelerometer again until the next login |

## Not tested yet

| Area | What is known |
|---|---|
| Earpiece, call audio routing | Calls work; which paths were used is not characterised |
| Bluetooth | Controller is up and scanning finds devices; pairing and audio untested |
| NFC | Untested |
| Full disk encryption | Untested. Auto-reboot and the duress credential only do their real job with it; it needs a reinstall |
| Vibration for calls and notifications | Goes through the same feedback service as the keyboard; untested |
| Login-screen number pad haptics after a cold boot | Same code as the unlock pad, which is confirmed |
| Charging speed (Warp) | Only standard USB charging was observed |
| Stable Wi-Fi MAC address | Untested |
| A full image built from this repository | The fixes are in the flashed boot image, installed packages and files on the phone; a clean rootfs has not been rebuilt and flashed from the packages |
| Battery life | Not measured; suspend is off, so it will be poor |

## Since milestone 1

- 90 Hz display mode, a 30 % CPU floor for the user session, UFS link at full speed: see `docs/PERFORMANCE.md`.
- MyeOS branding: name, boot animation, wallpaper, icon.
- Text launcher in place of the icon grid.
- None of these has been confirmed by the owner yet, except that the launcher was seen (and its scrolling, reported broken, has since been fixed).

## Next

1. Android: a GrapheneOS-based guest image, so Google Play can be installed as ordinary apps; then audio, sensors and a Settings switch.
2. Reinstall with disk encryption, then arm and test the security features for real.
3. Camera: sensor and ISP bring-up, then a camera app.
4. 5G: boot the SDX50M modem.
5. Re-enable and retest suspend.
