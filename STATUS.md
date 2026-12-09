# Status: 8 December 2026

OnePlus 7 Pro 5G (GM1920, `oneplus-guacamoleg`) with two systems:

- **MyeOS Linux** on slot A: mainline kernel 7.4-rc1 with the patch series in
  `kernel/patches`, GNOME Shell Mobile 48.
- **MyeOS Android** on slot B: LineageOS 24 (Android 17), no Google software.

This page says where things stand today. What changed and when is in
[CHANGELOG.md](CHANGELOG.md); how each part works is in `docs/`. Milestone 1
was tagged on 26 November (`milestone-1`).

"Confirmed by the owner" means a person used the feature on the phone.
"Checked from the system" means logs, registers or screenshots say it works
but nobody has used it by hand.

## In short

- MyeOS Linux is usable day to day: screen at 90 Hz, touch, Wi-Fi, SMS,
  sensors, sound, two back cameras, charging (Warp too). The lock screen shows
  8.5 s after the kernel's start.
- Calls work in both directions with sound since 8 December, on Three,
  over 4G: an outgoing one was heard clearly by the owner, and an incoming
  one was taken on the phone once ModemManager had a patch (it had dropped
  the modem's notice of them). The caller's number shows since the same
  evening: Three's own settings for calls are kept when its carrier file
  is replaced by the one that allows 5G (`docs/CALLS.md`, "The caller's
  number"; a start with it is still to be seen, "Works in part" below).
- A tile on either side restarts into the other system: about 22 s to Android,
  about 20 s back.
- 5G connected for the first time on 8 December, on Three's network: the
  network adds a 5G leg during a download, and it held through one of 90 s.
  Where it was tested the 5G signal is weak and 4G alone is nearly as fast.
- The biggest gaps: suspend is off, so battery life is poor; the disk is not
  encrypted; and this repository cannot yet rebuild the phone (next
  section).

## The repository is not yet the phone

- **Kernel patches 0042 to 0051 are missing here.** The phone runs them
  (earpiece and second microphone, the two back cameras, the main camera's
  focus motor); they were written on the build machine and have not been
  pushed. `kernel/patches` has 0001 to 0041, 0052, and 0053, which is
  written but not in the phone's kernel yet.
- **The nine MyeOS packages are built from this repository and installed as
  packages** (eight since 7 December, `myeos-call-audio` since the 8th;
  `tools/packages/README.md`), and so is one of Alpine's with a patch,
  `modemmanager` (release 10, since the 8th; `docs/CALLS.md`). Not yet:
  `device-oneplus-guacamoleg` (release 7 on the phone, 15 here; what the
  later releases added is on the phone by hand) and `gnome-shell-mobile`
  (18 on the phone, 20 here). The first waits for the kernel and firmware
  packages, which need the build machine; the second can be built now that
  the phone has today's libraries (upgraded on 8 December), and has not
  been yet.
- **Some of it runs from overlays and modules built on the phone:** the text
  launcher and gnome-shell patches 0013 to 0017 are loaded over the installed
  shell (`tools/shell/fixes.sh`, `tools/launcher/launcher.sh`); the Wi-Fi,
  IPA, MHI and QRTR drivers and the Warp module were built on the phone and
  sit beside the kernel package's own (`updates` and `extra`); the fixed
  address for the USB link is installed by hand.
- **A clean image has never been built from this repository.**

## Works

| Area | State | How it was checked |
|---|---|---|
| Boot and storage | Kernel in `boot_a`, empty DTBO, root filesystem image on `myeos` (sda20, 121.4 GB). Lock screen 8.5 s after the kernel's start. See `docs/PERFORMANCE.md`, `tools/boot/README.md` | Boots unattended; timed over many restarts |
| Rescue shell | A restart in recovery mode opens a shell over USB (`tools/slot/rescue.sh`, `myeos-rescue` on the phone); `linux` in it starts MyeOS | Tried three ways on 7 December |
| Display | DSI panel with DSC, 90 Hz, backlight | Confirmed by the owner; 89.8 frames a second measured |
| Touch | Samsung S6SY761 | Confirmed by the owner |
| 3D acceleration | GNOME Shell on freedreno (Adreno 640). No GPU faults since kernel patch 0039 | Soak test in the kernel log; confirmed by the owner on the panel |
| Package upgrades | In steps from the computer: a plan, a trial on a copy, the upgrade with the system copied aside, a check, and a way back through the rescue shell (`tools/upgrade/`, `docs/UPGRADE.md`). GNOME Software's Updates page is off. Last upgraded 8 December 2026 | Done once, 277 packages, and `boot_a` rewritten with the new initramfs the same day. The way back was rehearsed in the rescue shell before the upgrade and again on the new boot image (51 of 51 cases); it has not been needed |
| USB networking | NCM, SSH on 172.16.42.1 | In daily use for development |
| SSH limits | Logins by key only; reached over the USB cable only unless `myeos-ssh wifi on`. See `docs/SECURITY.md` | From the Mac over USB and Wi-Fi, across restarts (7 December) |
| Wi-Fi | 2.4 and 5 GHz (WCN3990, three ath10k quirks) | Confirmed by the owner |
| SIM, calls, SMS | One slot on UIM1 (README, "Modem"); LTE registration; voice calls both ways; SMS sent and received. On Three, which has 4G only, a text arrived and a call was heard clearly on 8 December, both over 4G; the call's sound is `call-audio`'s work (`docs/CALLS.md`). For incoming calls see "Works in part" below | Confirmed by the owner, in November and on 8 December |
| SIM PIN | A SIM with a PIN is asked for about half a second after each unlock, for as long as it is locked. Not on the lock screen: after a start there are no calls until the phone is unlocked and the PIN typed. See `docs/CELLULAR.md` | Confirmed by the owner after a restart (8 December) |
| Mobile signal in the top bar | 5G, 4G, 3G or 2G with up to five bars, or No signal, No SIM, SIM locked, SOS, Off. See `docs/CELLULAR.md` | Checked from the system |
| GPS | Position fix through the modem with GPS, GLONASS, Galileo and BeiDou | Checked from the NMEA output, indoors |
| Battery and charging | bq27411 gauge; 4.35 V, 1.95 A from a wall charger; about 2.7 A from a Warp adapter, which needs a replug after a session. See `docs/WARP.md` | Charger registers and the gauge; Warp measured on 2 December |
| Flat battery | Held in early boot at 3 % or below with a charger until 5 %; asks for a charger and powers off at 2 % without one. See `docs/POWER.md` | Run with a pretended level; 14 scripted cases |
| Low Power Mode | The Power Saver switch slows the big cores and the GPU, dims the screen, locks after 30 s. On by itself at 20 % and 10 %, off past 80 %. See `docs/POWER.md` | Measured: about 800 mA less with eight cores busy |
| Auto-lock | Quick settings tile: lock after 30 s to 30 min, or never | Checked from the system, not yet used by the owner |
| Sensors and rotation | Accelerometer, light, compass through the SLPI; portrait and both landscape sides, Auto Rotate toggle. The infrared proximity reading is there and says nothing: the phone's proximity sensor is ultrasound in the audio DSP, which MyeOS Linux runs during calls since 9 December (`docs/CALLS.md`, "The screen at the ear") | Rotation confirmed by the owner; the ultrasound's "near" not seen yet |
| Haptics | New `aw8697` driver; keyboard and PIN pad taps; Keyboard Haptics toggle. The alert slider on the phone's side decides: at the top there are none, in the middle vibration and taps, at the bottom the ring tone as well. The device tree has the slider upside down, so from the upgrade of 8 December until that night the phone was silent with the slider at ring; `alert-slider` (`myeos-call-audio` 1-r3) reads it the right way up | Confirmed by the owner before the upgrade; not yet again since the slider's fix |
| Lock screen | Starts straight into the owner's session, locked. Number pad for numeric passwords, keyboard otherwise and in landscape. See `docs/SECURITY.md` | Confirmed by the owner |
| Sound | Speaker, earpiece and both microphones for apps, as four profiles. Earpiece and second microphone need kernel patches 0042 and 0043 | Measured by playing and recording; confirmed by the owner by ear |
| Back cameras | Main (IMX586) and telephoto (S5K3M5), up to 2048x1536 at 30 frames a second; focus motor on the main one. Need kernel patches 0044 to 0051 | Frame rates through PipeWire; photos looked at |
| Camera app | MyeOS Camera: upright viewfinder, autofocus with tap to focus, pinch zoom, both lenses. See `docs/CAMERA-APP.md` | Gestures confirmed by the owner |
| Launcher | Text launcher: pinned apps, then all apps by name; hold a name to pin. See `docs/LAUNCHER.md` | Seen by the owner |
| Boot and switch screens | The MyeOS animation while a system starts or stops; no kernel text | Checked from the boot log |
| Auto-reboot | Restarts the phone after 18 h locked. Without disk encryption this only ends the session. See `docs/SECURITY.md` | Dry run with a short limit |
| XWayland | Starts on demand | Checked with `xprop` and a screenshot |
| Android apps in a container | Android 13 (LineageOS, no Google software) under Waydroid; apps open from the launcher. See `docs/ANDROID.md` | Checked by screenshot, not used by the owner |
| MyeOS Android | Installed on slot B (build 20261207-3). Starts, registers on LTE with calls over LTE, Wi-Fi, SAR sensor; a tile on each side switches. See `docs/MYEOS-ANDROID.md` | Checked over adb; switching used by the owner |

## Works in part

| Area | State |
|---|---|
| 5G | Connects on Three's network, first on 8 December: during a download the network adds a 5G leg on band n78 (3.6 GHz, -109 to -114 dBm indoors). A download of 90 s kept it throughout (516 MB, 46 Mbit/s, the phone at about 40 °C), and the top bar reads 5G while it is up (seen in the off-screen shell, not on the screen). At that signal it adds little: 4G alone gave 31 to 41 Mbit/s in the same place; upload is about 3.5 Mbit/s. It needs the carrier file that allows 5G, which `myeos-modem` puts in place after the SIM's PIN (seen on two starts on 8 December: 5G was there after the PIN both times, the second, on 1-r8, with one switch of the carrier file where the first took three), and after the network modes are written the file must be activated again, which `myeos-modem` does at a start and, since 1-r9, after any later change of mode that still allows 5G (seen on the phone with the modes changed through ModemManager; not tried from Settings itself). On O2 the signal was too weak where tested (-124.8 dBm where -117 is wanted); Vodafone refuses 5G for this phone. MyeOS Android connects to 5G too since 8 December, when `myeos-carrier` began switching the carrier file there (a 100 MB download at 47.5 Mbit/s with a 5G leg throughout). See `docs/5G.md`, "5G on Three, measured further" |
| Mobile data | Works in MyeOS Linux with a SIM that has an allowance: on 8 December, on Three's network, DNS, pings, HTTP and TLS all passed, and about 2.7 GB of downloads went through. Three passes web traffic through a proxy that cuts a large HTTPS download short when the program asked the server to close the connection at the end (9 of 9 so, 8 of 8 complete when it is kept open, as a browser does); nothing on the phone changes that. Bursts of incoming packets were being dropped inside the phone; fixed on 8 December (`myeos-modem` 1-r6). The first test SIM (Tesco Mobile) has been kept off the internet by its operator since its data ran out on 2 December. Each SIM needs a mobile data profile of its own: on 8 December data had been running on the profile of an earlier SIM, which NetworkManager refused once it knew this SIM's operator; a profile for Three was made. In MyeOS Android the same SIM carries data too (a 100 MB download at 42.5 Mbit/s on 4G) and is registered for calls and texts. See `docs/5G.md`, "5G on Three, measured further" |
| Incoming calls | They arrive and can be taken since 8 December, with a ModemManager that has one patch (`pmaports/temp/modemmanager`; the stock one dropped the modem's notice of the calls that were tried). **The caller's number** shows since that evening (the owner saw it, on 4G and 5G): callers had all been "unknown" because the general carrier file that allows 5G has none of Three's settings for calls, and Three sends the number in a form the modem only takes with them. `myeos-modem` 1-r10 keeps the operator's settings for calls and writes them back after the switch (`ims-settings`). Seen with the settings written by hand through that tool, and at the first start with it the service did it by itself, 31 s after the switch; a call inside those 31 s still showed "unknown", and one after them showed the number (the owner, 22:28). 1-r11 writes them within seconds: 7 s after the switch at the start of 9 December, and the next call was recorded with its number. MyeOS Android does the same in its `myeos-carrier` since build 20261208-2: a call there went into the call log with its number (9 December). The SIM's PIN prompt gets the number pad with 1-r11 (the owner has not said whether it showed). The ring is heard since the alert slider's fix ("It rings", the owner); the vibration is not tried. **The screen during a call** stays on and locks again after it (`call-screen@myeos`). **At the ear** it is to go off by the phone's ultrasound proximity sensor, which runs in MyeOS Linux since 9 December (the device tree's link for it in `boot_a`, the module `myeos_us`, `ear-watch` in `myeos-call-audio` 1-r8): the engine's tone is heard by the top microphone and it says "far"; **"near" has not been seen yet, and no call has been made with it**. Beside it the tilt still counts: held upright as at an ear the screen is off. The owner's try before the sensor ran, with the phone lying flat: "prox sensor still isnt working in linux". In MyeOS Android the screen goes off at the ear (the owner: "works great"). See `docs/CALLS.md` |
| Cameras, the rest | Dark in low light; no focus on the telephoto; photos stop at 2048x1536. Ultra-wide, front camera, pop-up motor and video are not started |
| MyeOS Android, the rest | Not tried on the phone: ghost mode, the refusals that protect slot A, Warp charging below 100 %, Bluetooth, fingerprint. 5G works there since the build of 8 December (`docs/MYEOS-ANDROID.md`, "The carrier file that allows 5G"); a later change of network type in Android's Settings may switch it off until a restart. It is a development build (`userdebug`). Its slot tool still has the fault fixed in MyeOS Linux on 7 December (`docs/FAULTS.md`) until its next build |

## Does not work

| Area | State |
|---|---|
| Suspend | Off (`sleep.target` and `suspend.target` are masked). Before the power-domain fix the modem stopped answering after resume and two DSPs crashed around suspend; not tried since |
| Disk encryption | The disk is not encrypted; it needs a reinstall. The duress credential is written and tested against a throw-away volume but cannot be armed without it. See `docs/SECURITY.md` |
| Headset audio | USB-C headset audio is not wired up; the port works only as a device |
| Modem crash recovery | While the modem was failing, the whole phone reset instead of the modem alone. Not looked at since that failure was fixed |
| Rotation after a sensor service restart | If `iio-sensor-proxy` restarts, the shell does not follow the accelerometer again until the next login |

## Known faults

Each is described in `docs/FAULTS.md`.

- IOMMU faults in one start of three, a second into it: the display still
  reading the bootloader's picture. Needs a kernel change.
- About 170 regulator read errors per start, harmless, burying real errors.
  Kernel patch 0053 silences them; it waits for a kernel build.
- `plymouthd` crashes as the boot animation ends, in about 1 start of 60.
  Cause not known; nothing seen on the screen.
- The helper behind GNOME Software's package list crashes in about 1 start
  of 100; the location service fails to start in about 1 of 30.
- PulseAudio and two other programs leave a crash dump when the session
  ends. Harmless.

## Not tested yet

| Area | What is known |
|---|---|
| A call's sound, the rest | Heard clearly by the owner on a call of 8 December. Not yet: mute during a call (it silences the microphone's path with no call up), and each direction and output said one by one. The volume of a call cannot be changed. See `docs/CALLS.md` |
| The Calls app's start and the lock screen | GNOME Calls is started with the session since 8 December (it had never run in the background before): seen after two restarts, up 8.7 s after the kernel's start. That is about when the lock screen shows, and its start takes 0.6 s; whether it holds the lock screen back is not measured. See `docs/CALLS.md` |
| The phone since the upgrade of 8 December | Checked from the system (no failed unit, the tests, Wi-Fi, the modem registered). Not yet gone through by hand on the new versions: an SMS, 5G, sound from the speaker, the cameras, rotation, haptics, the switch to Android and back (`docs/UPGRADE.md`) |
| Bluetooth | Controller is up and scanning finds devices; pairing and audio untested |
| NFC, fingerprint | Untested |
| Vibration for calls and notifications | Goes through the same service as the keyboard's |
| Stable Wi-Fi MAC address | Untested |
| Battery life | Not measured; suspend is off, so it is poor |
| Low Power Mode switching by itself | Not seen on a real discharge and charge |
| Charge hold on a really flat battery | Only run with a pretended level |
| 5G on the move, and where its signal is good | Not tried: one place only, at the edge of its coverage |
| Texts on Three, incoming | Two short texts were received and stored on 8 December, half an hour after they were sent: the phone was restarting when they were sent and its SIM waited for its PIN after that. Nothing more tried |

## Next

1. Push kernel patches 0042 to 0051 from the build machine.
2. The device, kernel and firmware packages (after 1); `gnome-shell-mobile`
   release 20 built against the upgraded phone's libraries; then a clean
   image from this repository.
3. Suspend.
4. Calls: the ultrasound proximity sensor seen to say "near", and a call
   with it (`docs/CALLS.md`, "The screen at the ear"); then the tilt out
   of `ear-watch` if the sensor is enough; the module and the device
   tree's link into the kernel's package; the slider's pins in the device
   tree; the ModemManager patch upstream; the vibration; then mute during
   a call and a way to change a call's volume.
   5G: a walk.
5. The faults listed above that are still open.
6. Reinstall with disk encryption, then arm and test the security features
   for real.
7. Cameras: low light, telephoto focus, full resolution; then the other
   lenses and video.
8. MyeOS Android: ghost mode and the slot-A refusals on the phone, the 5G
   modem, the slot-B updater; and, once the work through adb's root shell
   is done, a release build (it is a development build with USB debugging
   and root over adb on, by the owner's decision of 8 December; its adb
   accepts 1 computer, read that day). See `docs/MYEOS-ANDROID.md`.
9. Android apps inside MyeOS Linux: whether the container stays now that
   MyeOS Android exists. See `docs/ANDROID.md`.

## Where to read more

| Document | What it covers |
|---|---|
| `README.md` | What the port is, the hardware, the modem and charging notes, the repository's layout |
| `CHANGELOG.md` | What changed, by day |
| `docs/PERFORMANCE.md`, `tools/boot/README.md`, `tools/shell/README.md` | Start-up and speed: what was measured and changed |
| `docs/MYEOS-ANDROID.md` | The second system on slot B, switching, what the slots share |
| `docs/5G.md`, `docs/CELLULAR.md` | The 5G modem, mobile data, the signal indicator |
| `docs/CALLS.md` | Calls: the Calls app in the background, a call's sound |
| `docs/POWER.md`, `docs/WARP.md` | Flat battery, Low Power Mode, Warp charging |
| `docs/SECURITY.md` | Auto-reboot, duress credential, starting locked, SSH |
| `docs/CAMERA-APP.md`, `docs/LAUNCHER.md`, `docs/ANDROID.md` | The camera app, the launcher, Android apps in a container |
| `tools/README.md` | Every tool: which one for which job, what each folder holds, where it runs |
| `tools/packages/README.md` | Building the packages and installing them |
| `docs/UPGRADE.md`, `tools/upgrade/README.md` | Upgrading the repositories' packages: plan, trial on a copy, the way back; what the first run found |
| `README.md`, "Before pushing" | `tools/check.py`: the checks, and the hook that runs them before a push |
| `docs/FAULTS.md` | The faults found in the logs: cause and state of each |
