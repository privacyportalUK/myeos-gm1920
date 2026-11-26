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
| Boot screen, kernel log | No kernel text or console takeover during boot | Checked from the boot log, not confirmed by eye |

## Does not work

| Area | State |
|---|---|
| GPU stability | The GPU takes translation faults (`source=CCU`) and is then recovered (`hangcheck recover`); afterwards rounded corners and round buttons can be missing until the shell restarts. Seen at login at 60 and 90 Hz, and during lock-screen and quick-settings animations at 90 Hz (0 new faults in 6 swipes at 60 Hz, 7 at 90 Hz). Not fixed by voting CX for the GPU clock controller, nor by turning per-process GPU page tables off. Screenshots do not show it; the panel does |
| 5G | The SDX50M modem is never booted; there is no esoc/MHI support for it |
| Camera | No mainline camera drivers for this board (front pop-up motor included) |
| Suspend | Disabled (`sleep.target` and `suspend.target` are masked). Before the power-domain fix the modem stopped answering after resume, and the Wi-Fi and sensor DSPs crashed around suspend |
| Microphones and headset audio | Not implemented in the sound card description |
| Modem crash recovery | While the modem was asserting, the whole phone reset instead of only the modem restarting. Not investigated since the assert was fixed |
| Rotation after a sensor service restart | If `iio-sensor-proxy` restarts, the shell does not subscribe to the accelerometer again until the next login |

## Not tested yet

| Area | What is known |
|---|---|
| Speaker | Plays without errors; nobody has confirmed it by ear outside a call |
| Earpiece, call audio routing | Calls work; which paths were used is not characterised |
| Bluetooth | Controller is up and scanning finds devices; pairing and audio untested |
| GPS | Untested |
| NFC | Untested |
| Full disk encryption | Untested |
| XWayland | Installed, untested |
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

1. GPU faults (above): the visible glitches come from this.
2. Android apps in a container, with optional Google Play.
3. Camera: sensor and ISP bring-up, then a camera app.
4. 5G: boot the SDX50M modem.
5. Re-enable and retest suspend.
