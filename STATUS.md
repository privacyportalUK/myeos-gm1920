# Status: 29 November 2026

OnePlus 7 Pro 5G (GM1920, `oneplus-guacamoleg`), mainline kernel 7.4-rc1 with the
patch series in `kernel/patches`, GNOME Shell Mobile 48. Milestone 1 was tagged
on 26 November (`milestone-1`); this is the state three days later.

"Confirmed by the owner" means a person used the feature on the phone. "Checked
from the system" means logs, registers or screenshots say it works but nobody
has used it by hand.

**Not everything on the phone is in this repository yet.** The phone runs
kernel patches 0042 to 0051 (earpiece and second microphone, the two back
cameras, the main camera's focus motor). They were written on the build
machine and have not been pushed; `kernel/patches` here ends at 0041. Rows that
depend on them say so.

## Works

| Area | State | How it was checked |
|---|---|---|
| Boot and flashing | Root filesystem in the install image on `myeos` (sda20, the first half of what was `userdata`, split on 3 December; a 480 MB boot partition and the root partition inside it), kernel in `boot_a`, empty DTBO. `system_a` is no longer used | Boots unattended |
| Display | DSI panel with DSC, backlight | Confirmed by the owner |
| Touch | Samsung S6SY761 | Confirmed by the owner |
| 3D acceleration | GNOME Shell on freedreno (Adreno 640) | Checked from the system; one GPU fault seen once |
| USB networking | NCM, SSH on 172.16.42.1 | In daily use for development |
| Wi-Fi | 2.4 and 5 GHz (WCN3990, three ath10k quirks) | Confirmed by the owner |
| SIM, LTE registration | One slot on UIM1; see README "Modem" | Confirmed by the owner (signal bars) |
| Mobile data | LTE connects. Ping, DNS and HTTPS worked with Wi-Fi off on 26 November. On 29 November, roaming on Vodafone Spain, the operator's own servers answer and nothing on the internet does: the network keeps the SIM off the internet while it roams (`docs/5G.md`, stage 5, second step). To be checked again on the home network | Checked from the system |
| Calls | Voice call both ways | Confirmed by the owner |
| SMS | Sent and received | Confirmed by the owner |
| Battery and charging | bq27411 gauge; 4.35 V float, 1.95 A, with the `qcom_smbx` fix. About 1.9 A from a wall charger; a computer's 500 mA port does not keep up with the phone in use | Checked from the charger registers; charge rate read from the gauge |
| Flat battery | At 3 % or below with a charger connected the phone waits in early boot, showing the level, and starts at 5 %. At 2 % or below without one it asks for a charger and powers off. Before this, a flat phone on a weak port restarted about every 50 seconds. See `docs/POWER.md` | Run on the phone with a pretended level: it held for 75 s and gained about 300 mA on a 500 mA port. 14 scripted cases. The text on the screen is not confirmed by eye |
| Low Power Mode | The Power Saver switch: big and prime cores stop at 1.61 GHz and the GPU at 427 MHz, no CPU floor for the session, dimmer screen, lock after 30 s, no animations. On by itself at 20 % and 10 % while draining, off past 80 %. See `docs/POWER.md` | Measured with eight cores busy: about 800 mA less for 27 % less work. Session settings switched on and off live. Switching by itself has not been seen on a real discharge |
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
| Earpiece and second microphone | Four sound profiles: speaker or earpiece, each with the bottom or the top microphone. Needs kernel patches 0042 and 0043, not in this repository yet | The four profiles are present on the phone. Levels were measured on 27 November by playing a tone and recording it: speakers 7,900 at the bottom microphone and 7,200 at the top, earpiece 700 and 4,100. The earpiece and both microphones are confirmed by the owner by ear (29 November) |
| Back cameras | Main (IMX586) and telephoto (S5K3M5) through libcamera's software pipeline: each size tried, up to 2048x1536, at 30 frames a second. Focus motor on the main camera. Needs kernel patches 0044 to 0051, not in this repository yet | Frame rates measured through PipeWire; photos looked at |
| Camera app | MyeOS Camera: upright viewfinder at 1600x1200, contrast autofocus with tap to focus, pinch zoom, both lenses, photos saved the right way up however the phone is held. See `docs/CAMERA-APP.md` | Gestures confirmed by the owner. Autofocus by its sharpness scores (5.5, 16.4 at the peak, 4.7 across the lens travel) and by reading detail in a photo |
| Boot screen, kernel log | No kernel text or console takeover during boot | Checked from the boot log, not confirmed by eye |

## Does not work

| Area | State |
|---|---|
| Duress credential | Written and tested in dry-run mode and against a throw-away LUKS file, but it cannot be armed on this phone: the disk is not encrypted, so there is no key to destroy. See `docs/SECURITY.md` |
| 5G | Not working. From a test image the SDX50M modem can be powered on, seen on PCIe, given all of its firmware and kept running under a driver entry of its own; the phone sees its services over QRTR, answers its storage sync and can collect its crash dump (stages 1 to 4 of `docs/5G.md`, 29 November). All of it runs from scripts and modules built on the phone, not from the installed kernel. What introduces the two modems to each other and carries 5G data between them, a proxy in the IPA driver, is not written; its first steps are done (stage 5): told that the 5G modem is ready, the main modem asks for two channels and names the memory to share, and was refused; the IPA driver can be rebuilt and run for one boot; with patches the IPA's microcontroller accepts the addresses of the 5G modem's four doorbells and relays the main modem's rings; and a first proxy brings the two modems together: the link between them comes up and stays up (stage 5, fourth step). Nothing has been sent over it: with the link up the main modem stays on LTE, and the LTE cell it is on reports no 5G to add (fifth step). Not known whether that is the place, the plan or the phone. The storage sync is saved to files and not written back; PCIe stays disabled in the device tree the phone runs |
| Camera, the rest | Low light is dark: the main sensor runs out of exposure and gain. No focus on the telephoto. Photos stop at 2048x1536. Ultra-wide and front cameras, the pop-up motor and video are not started. The stock Camera app holds the camera while it is open in the background and blocks any other app; it is hidden on the development phone |
| Suspend | Disabled (`sleep.target` and `suspend.target` are masked). Before the power-domain fix the modem stopped answering after resume, and the Wi-Fi and sensor DSPs crashed around suspend |
| Headset audio | USB-C headset audio is not wired up: the port works only as a device |
| Modem crash recovery | While the modem was asserting, the whole phone reset instead of only the modem restarting. Not investigated since the assert was fixed |
| Rotation after a sensor service restart | If `iio-sensor-proxy` restarts, the shell does not subscribe to the accelerometer again until the next login |

## Not tested yet

| Area | What is known |
|---|---|
| In-call audio | Not tested again since the earpiece work |
| Bluetooth | Controller is up and scanning finds devices; pairing and audio untested |
| NFC | Untested |
| Full disk encryption | Untested. Auto-reboot and the duress credential only do their real job with it; it needs a reinstall |
| Vibration for calls and notifications | Goes through the same feedback service as the keyboard; untested |
| Login-screen number pad haptics after a cold boot | Same code as the unlock pad, which is confirmed |
| Charging speed (Warp) | Only standard charging was observed: about 1.9 A from a wall charger |
| Stable Wi-Fi MAC address | Untested |
| A full image built from this repository | The fixes are in the flashed boot image, installed packages and files on the phone; a clean rootfs has not been rebuilt and flashed from the packages. `myeos-power` and `myeos-camera` were installed by hand and their packages have not been built |
| Battery life | Not measured; suspend is off, so it is poor |
| Low Power Mode switching by itself | On at 20 % and off at 80 % have not been seen on a real discharge and charge |
| Charge hold on a really flat battery | Only run with a pretended level |

## Since milestone 1

- 90 Hz display mode, a 30 % CPU floor for the user session, UFS link at full speed: see `docs/PERFORMANCE.md`.
- Speed, second look (2 December): GPU, CPU, storage and app start-up measured healthy (apps 0.6–1.1 s to first frame). Found the session's 30 % CPU floor gone from GNOME Shell's main thread (mutter resets it), so launcher-started apps ran without it. New `myeos-boost` (Rust): clocks to their maximum while the screen is touched and 1.5 s after, and keeps the shell's floor; launches 11–19 % sooner. Package and update work at login now at idle priority. See `docs/PERFORMANCE.md`.
- MyeOS branding: name, boot animation, wallpaper, icon.
- Text launcher in place of the icon grid.
- None of these has been confirmed by the owner yet, except that the launcher was seen (and its scrolling, reported broken, has since been fixed).
- The launcher redesigned to the ui-skills rules (29 November): full-width rows of 48px, white text in any theme, "Opening…" and "Pinned" next to the name, faded edges, keyboard focus. Checked off-screen by screenshot and by injected touches in both shell modes; the phone's session has run it as a trial since its login at 21:00 that day (loaded from a file, no errors in the shell's log), not yet confirmed by the owner. The shell package (pkgrel 19) has not been rebuilt. See `docs/LAUNCHER.md`.
- Found while doing that: the phone is logged in to the "GNOME Classic" session (saved choice `gnome-classic`, set on 29 November), which forces the light theme, made the old launcher's names unreadable and, in the off-screen captures, pushes the battery icon off the top bar. Fixed on 2 December: back to the normal session, and Classic hidden from the login screen (myeos-branding).
- Auto-lock tile in quick settings (2 December): the screen timeout from 30 seconds to never, kept by Low Power Mode once chosen. Installed on the phone by hand; myeos-power not rebuilt.
- Warp charging (2 December): works with the owner's Warp adapter: 18 % to 31 % in nine minutes at 2.6 to 2.8 A (1.95 A without), battery 28.4 to 32.0 °C, and again after a replug. Kernel module in `tools/warp/`, installed by hand and loaded at start-up; the lock screen shows a ring with the level to 0.1 % and "Warp charging" (charging@myeos), seen by the owner on the phone. Not yet seen: a session to the MCU's "full", and why the current stays near 2.7 A. See `docs/WARP.md`.
- 5G on the home network (2 December): mobile data works at home; no cell on any Vodafone LTE band (1, 3, 7, 8, 20; none on 38) offers 5G there; "5G preferred" is refused by the modem, as it means standalone 5G, which the X50M does not do. See `docs/5G.md`, sixth and seventh steps.
- 5G cause found (2 December): the modem runs the Vodafone UK carrier file, whose policy allows no 5G; of the 49 carrier files in the phone's firmware only EE's allows it. Switching the modem to the EE file writes to the modem's storage and waits for the owner's agreement; its storage partitions are backed up. See `docs/5G.md`, eighth step.
- EE carrier file (2 December, with the owner's agreement): under it the home cell reports "5G NSA Available: yes", also with the 5G modem linked on a test boot, but the network answers "DCNR Restriction: yes" (subscription or device list). The modem goes back to the Vodafone file at each start. Next: whether this plan has 5G, or an EE SIM. See `docs/5G.md`, eighth and ninth steps.
- ROW carrier file (2 December): the cell offers 5G and VoLTE stays up; calls and texts work. With the 5G modem linked, the main modem told, a fresh attach and a download, the network still answers "DCNR Restriction: yes" and adds no 5G. The top bar's "5G" under EE or ROW is the cell's offer, not a connection. See `docs/5G.md`, tenth step.
- 5G file permanent (2 December): `myeos-carrier-config.service` (myeos-modem) puts the modem on ROW_Commercial at every start in place of the Vodafone file; installed by hand. EN-DC is enabled in the modem. A real 5G link needs the network to lift "DCNR Restriction" for this line and phone, and the 5G modem running on the installed system (kernel build and flash). See `docs/5G.md`, eleventh step.
- 5G modem at every start (2 December, flashed with the owner's agreement): `boot_a` has the 5G device tree changes, the patched IPA and MHI drivers are in `updates`, and `myeos-5g.service` brings the 5G modem up and links it 51 s after power-on. The network still restricts DCNR on this Vodafone SIM. Under ROW, VoLTE does not come back after a restart (calls over 2G). Old boot image kept on the phone. See `docs/5G.md`, twelfth step.
- O2 network SIM (Tesco Mobile, 2 December): no DCNR restriction and the cell offers 5G, so Vodafone's restriction was Vodafone's; but a download stays on LTE and the main modem never talks to the 5G modem. The modem got stuck in "shutting-down" after the SIM swap until a restart. The test SIM's data ran out (about 210 MB used by the tests). See `docs/5G.md`, thirteenth step.
- QRTR bridge (2 December): mainline's QRTR kept the two modems from hearing of each other; `tools/5g/qrtr-bridge` passes their services and messages on, as Android's IPC router does. A first build made the main modem fail every 40 s (its source dropped messages sent before the "hello"; the phone's kernel waits); fixed, no failures since. The modems now talk, the 5G modem links, but no 5G leg yet on O2. Next: the main modem's diagnostic log. See `docs/5G.md`, fourteenth step.
- The modems' own logs (2 December): the main modem's diag works when the phone takes its side as Android does (`tools/5g/diag-direct.py`), the 5G modem's through its MHI diag port (`x50-diag.py`). On O2 the network sets up three n78 measurements, the phone claims n78 and B1+n78, the two modems work together over the bridge, and the 5G modem measures: one cell at −124.8 dBm where the network wants −117 dBm. So no report, no 5G leg: it waits on signal (window or outdoors). See `docs/5G.md`, fifteenth step.
- Mobile signal in the top bar (2 December): `cellular@myeos` (myeos-modem) shows 5G/4G/3G/2G and up to five bars from ModemManager's live levels, or No signal, No SIM, SIM locked, SOS, Off, in place of GNOME's cellular icon (which says 5G for the cell's offer). 5G only while a 5G signal is measured. myeos-carrier-config keeps the modes at 2G-5G, 4G preferred (5G first for this non-standalone 5G modem). By a window n78 is -119 to -122 dBm, still short of the network's -115. See `docs/CELLULAR.md`.
- MyeOS Android started (2 December): a full Android on slot B, LineageOS 24.0 (Android 17) with no Google software, on top of LineageOS's OnePlus 7 Pro and an unofficial 5G-model tree that reports calls, data, Wi-Fi, camera and sensors working. The build server is set up (`tools/android/build-server-setup.sh`) and the source is downloading. Nothing on the phone has changed yet. See `docs/MYEOS-ANDROID.md`.
- Slot tool (2 December): `myeos-slot` (Rust) reads and sets this phone's A/B slots, which qbootctl cannot: the attribute byte both GPT copies keep per partition, the type GUIDs the early bootloader finds its images by, and the UFS boot LUN. Tested on sparse copies of all six LUNs' GPTs with an independent checker. Slot B is now marked unbootable, so a failed slot A can no longer fall through to it; one byte changed, all tables valid. A restart afterwards started slot A as before (running in 52 s, no failed services). See `docs/MYEOS-ANDROID.md`.
- MyeOS Android switch tile (2 December): an "Android" tile in quick settings restarts the phone into MyeOS Android after asking, through `myeos-switch-slot@b.service` and a polkit rule for the user at the phone. While slot B has nothing installed it says "Not installed" and the item is off; `myeos-slot` now refuses any slot marked unbootable, which matters because slot B still has YAAP's old boot image. Checked off-screen and through the unit on the phone, refused as it should be. On 3 December it loaded in the real session after a new login, and polkit lets the person at the phone (not an SSH login) start only the two switch units. See `docs/MYEOS-ANDROID.md`.
- Userdata split (3 December, half each as the owner chose): MyeOS now runs from `myeos` (sda20, 121.4 GB, the old partition renamed) and `userdata` (sda21, 121.4 GB) is new, empty and discarded, for MyeOS Android. Done from the initramfs rescue shell (Volume Up at start; the first try missed the key check, which runs once about 3 s after the kernel starts) with `myeos-slot` 1.2.0 and `tools/slot/split-rescue.sh`, after a full backup to the Mac and tests on copies: e2fsck clean, root shrunk to 120.9 GB with all 188,581 files, both tables read back, and at the next start the initramfs did not grow root back. See `docs/MYEOS-ANDROID.md`.
- MyeOS Android's own parts (3 December): a "MyeOS" tile in Android's quick settings restarts into MyeOS Linux through `myeos-slot` 1.3.0 built for the vendor partition (same source; disks, slot, config and the UFS boot-LUN query ioctl adapted to Android), started by init on a property the tile sets, with its own SELinux domain; a "Ghost" tile starts and leaves ghost mode, an ephemeral guest whose keys are never stored, and every guest is made ephemeral. LineageOS's Updater is out, and patches make `update_engine` (also recovery's sideload) and the boot HAL refuse slot A. All of it is in `tools/android` (vendor-extra, patches); the SELinux policy passes the platform's checks (the first try caught two rules), and the full build makes a 1.2 GB flashable zip (26 min with ccache), not flashed. The Linux tests pass unchanged with 1.3.0, now installed on the phone. Not tried on Android yet: slot B has nothing on it. See `docs/MYEOS-ANDROID.md`.
- MyeOS Android installed on slot B (3 December), from MyeOS with `tools/slot/install-android.sh`: the images checked with `avbtool`, copied over USB through the Mac, `boot`, `dtbo`, `vbmeta`, `system` and `vendor` written to slot B and read back; all 16 firmware images were already the same as slot B's, so none was written. `metadata` was saved to the Mac and zeroed, and slot B is marked bootable (one byte). Slot A is still active and MyeOS starts as before; the Android tile now offers the switch. Android has not been started yet.
- MyeOS Android's first start (3 December): the first try stopped in Qualcomm's crashdump screen when the 5G modem failed (the 5G model's extra subsystem kept the "reset the phone" default); with that set by hand the second try started fully, with LTE calls and data, the MyeOS app and no Updater. The 5G modem loads and comes up, then shuts itself down within a second (being looked into). Back to MyeOS: the MyeOS tile's request went unanswered because of two SELinux rules missing from the policy (init dropped the tile's trigger; the boot-LUN ioctl was refused after the partition tables were switched), so the switch was finished from adb's root shell, and MyeOS started on slot A as before. Fixed for the next build: both rules, `myeos-slot` 1.3.1 (checks it can reach the boot LUN before changing anything), the 5G modem restarting on its own, MyeOS's tiles in quick settings by default, and an `--update` mode for the installer that keeps Android's data; built (29 min) and installed over the first one with `--update` the same evening (about two minutes; Android's data kept, the firmware the same, slot A still active). Not started yet. See `docs/MYEOS-ANDROID.md`.
- Earpiece and second microphone (27 November).
- The two back cameras and the main camera's focus motor (27 November); MyeOS Camera (27 to 29 November).
- The charge hold for a flat battery and Low Power Mode (28 November), after the phone ran flat on a computer's USB port and restarted in a loop.
- The root filesystem is on `userdata` now (renamed `myeos` at the split on 3 December); it was in `system_a`.

## Next

1. Push kernel patches 0042 to 0051 from the build machine, so that this repository matches the phone.
2. Camera: low light, telephoto focus and full-resolution photos; then the ultra-wide and front cameras, the pop-up motor and video.
3. Android: a GrapheneOS-based guest image, so Google Play can be installed as ordinary apps; then audio, sensors and a Settings switch.
4. Reinstall with disk encryption, then arm and test the security features for real.
5. 5G (paused on 29 November until the phone is back on its home network): see traffic cross the link between the two modems. Needs a cell that offers 5G to this SIM: try the SIM in another 5G phone at the same spot, or another SIM here. Then then what happens when either modem sleeps or restarts, then making it part of the system: device tree (the microcontroller's IOMMU stream, stream `0x1e7f` and a memory region for the 5G modem), the proxy and the MHI entry as kernel patches, power-on and firmware loading without the scripts. Also the decision on writing the 5G modem's storage sync to its partitions, and why mobile data carries no internet traffic at present.
6. Re-enable and retest suspend.
7. MyeOS Android on slot B: installed and started (3 December); MyeOS's tile switches to it, and the way back works from adb's root shell. the build with the first start's fixes is installed (`--update`); next the MyeOS tile, ghost mode and the slot-A refusals on the phone; then the 5G modem on Android; later the slot-B updater. See `docs/MYEOS-ANDROID.md`.
