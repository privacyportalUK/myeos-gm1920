# Change log

What changed on the phone and in this repository since milestone 1 (tagged `milestone-1`,
26 November 2026), newest first. The state today is in [STATUS.md](STATUS.md); each entry names the
document that has the detail. Entries were written on the day and are kept as they were: what an
entry says is "not yet built" or "installed by hand" may have moved on since, and STATUS.md says
where things stand now.

## 9 December 2026

- The screen at the ear (9 December): the phone has no proximity sensor that Linux can read. In
  MyeOS Android the screen goes off at the ear by ultrasound (earpiece, microphone and a program in
  the audio DSP; its own log says so), the infrared reading of the STK2232 is 0 to 13 whatever
  covers it, with its light's supply on as well, the touchscreen reports nothing for an ear, and the
  light sensor sees the display. `myeos-call-audio` 1-r4 goes by the phone's tilt instead
  (`ear-watch`: upright as at an ear, the screen is off), a stand-in. On the owner's call that
  morning the phone lay flat, where tilt sees nothing: "prox sensor still isnt working in linux".
  Not tried at an ear. The tools are in `tools/proximity/` (`docs/CALLS.md`, "The screen at the
  ear").
- The ultrasound proximity sensor runs in MyeOS Linux (9 December, afternoon). A call in MyeOS
  Android showed what its audio service does for the engine; the engine turned out to be tied to one
  port of the DSP (SLIMBUS_2_TX), which the sound card had no link for. The device tree gets the link
  "SLIM Capture 2" and a sound device "MultiMedia3" (`tools/ultrasound/us-link-image.py`, run by
  `tools/5g/boot-a-image.sh`), the module `myeos_us` switches the engine on and gives its answers
  (`/dev/myeos-ultrasound`), and `ear-watch` in `myeos-call-audio` 1-r8 uses it beside the tilt. Seen:
  the engine's tone in the top microphone (238 against 0.21 in its band) and its answer "far". Not
  seen yet: "near", and a call. `boot_a` has the new image since 12:45 (rehearsed first, 51 of 51;
  the image it replaced is `/var/lib/boot_a-before-ultrasound.img`). Found on the way: the module
  loaded at start-up brings q6afe in too early and the audio DSP hangs (no sound card, an
  eight-minute shutdown), so a udev rule loads it when the sound card appears; and the codec's
  port SLIM TX2 has one owner among its capture links, which a restored mixer state gives to the
  wrong one (`docs/CALLS.md`, "The screen at the ear").
- The ultrasound engine answers in MyeOS Linux (9 December, later): a module that talks to the
  audio DSP beside the kernel's driver (`tools/ultrasound/myeos_elus.c`) asked the engine for its
  version with a recording running and got it; mode and "on" are accepted. It sends no readings
  yet (`docs/CALLS.md`, "The screen at the ear").
- The caller's number (9 December): a start with `myeos-modem` 1-r11 wrote the settings for calls
  7 s after the switch, and the next call was recorded with its number. In MyeOS Android (build
  20261208-2) a call went into the call log with its number (`docs/CALLS.md`).
- After `systemctl restart gdm` the voicemail service (`vvmd`) restarted every 10 s for nine hours:
  the voicemail app had started a second one, which held its bus name. Stopping that one ends it
  (`docs/CALLS.md`, "The screen at the ear", last paragraph).

## 8 December 2026

- `upgrade.sh status` lists the packages installed or changed since the last upgrade (8 December):
  a rollback puts `/usr` back whole and so undoes those as well, and `rollback` now shows the list
  before it asks. That night it was `myeos-call-audio`, MyeOS's ModemManager, `myeos-modem` 1-r10 and
  `myeos-branding` 1-r8 (`docs/UPGRADE.md`, "rollback").
- The alert slider was read upside down (8 December, night): the device tree calls the pin that is
  closed at the bottom "Silent", so with the slider at ring the phone had no ring tone, vibration or
  keyboard taps since feedbackd began to follow the slider that day. `alert-slider` in
  `myeos-call-audio` 1-r3 reads it the right way up, in place of feedbackd's handler (masked); the
  device tree is still to be put right (`docs/CALLS.md`).
- The screen during a call, tried (8 December, night): it stays on through a call and locks again
  after it. It does not go off at the ear: the proximity sensor (an STK2232 behind the display, read
  by the sensor hub) reports "far" whatever covers it; why is not known. The first try saw no call
  because the SIM was still locked when the extension started; it looks again now. Restarting the
  session twice within a minute switched the shell fixes and all extensions off; put back
  (`docs/CALLS.md`).
- The screen during a call (8 December, late; written, not yet tried on the phone): `call-screen@myeos`
  in `myeos-call-audio` 1-r2, switched on by `myeos-power` 1-r10. While a call rings or is up the
  screen no longer turns off and locks for want of a touch (it may dim) and the phone does not
  sleep; at the ear the screen is off, by the proximity sensor; on the loudspeaker it stays on. The
  deciding is in a file of its own with 19 checks (`docs/CALLS.md`, "The screen during a call").
- The first start with the caller's number fix, and what it showed (8 December, late): at 22:09
  `carrier-config` kept Three's settings for calls, switched, and wrote them back 31 s later, by
  itself; the owner's call rang inside those 31 s and showed "unknown". `myeos-modem` 1-r11 looks
  every 3 s after a switch and writes once the modem has the general file's own settings in place
  (2 s after a switch, measured), and looks once more a round later. Also found: activating the file
  that is already active leaves the settings alone. MyeOS Android's `myeos-carrier` does the same now
  (commit 7e82007 and the next); its write was tried from MyeOS Linux, 25 settings 4 s after a
  switch, all read back; a build with it is not installed yet (`docs/CALLS.md`).
- The SIM's PIN prompt gets the number pad (8 December, `myeos-modem` 1-r11): the shell's prompt is
  a password entry, for which the keyboard shows letters; the extension marks the entries of GNOME's
  "Unlock SIM card" prompt as holding digits. Not yet seen: at the next start with a locked SIM
  (`docs/CELLULAR.md`, "A SIM with a PIN").
- Why there were no haptics (8 December): the alert slider on the phone's side sets feedbackd's
  profile, and it stood at "silent". Nothing was changed; `STATUS.md` and `docs/CALLS.md` say so now
  (the silent ring at a call had been put down to a setting of the owner's).
- The caller's number on an incoming call (8 December): every caller had shown as "unknown", in MyeOS
  Android as well (no number, presentation "unknown", which is not "withheld"), and what this log
  said that afternoon, that the calling phone withholds its number, was a misreading and is
  withdrawn. The modem's own log of the call's SIP messages showed that Three sends the number, as a
  local one marked `phone-context=three.co.uk`, and that the modem takes it only with Three's own
  settings for calls: those went when `carrier-config` replaced Three's carrier file with the one
  that allows 5G. `myeos-modem` 1-r10 has `ims-settings`, which reads and writes the modem's IMS
  settings over QMI, and `carrier-config` keeps the operator's before the switch and writes the 25
  that differ back after it. The owner saw the number on a call, on 4G and 5G, with the settings
  written by hand through the tool; the package is installed, and its first start is still to come.
  MyeOS Android does not do this yet. New tools record and read a call's SIP messages
  (`tools/5g/diag-direct.py --logs`, `sip-log-boot.service`, `sip-log.py`), and `voice-watch.py
  --all` asks the modem for all it has on a call (`docs/CALLS.md`, "The caller's number").
- Which computers MyeOS Android's adb accepts (8 December): read on the phone in Android (build
  20261208) as root over adb. 1 computer, the Mac this work is done from; USB debugging on, wireless
  debugging off, root over adb on, SELinux enforcing, the allowed connection time not set, so the
  default of 7 days (`docs/MYEOS-ANDROID.md`, "A development build: what is open and what is not").
- Why incoming calls did not ring, and a patched ModemManager (8 December): the modem reports an
  incoming call over 4G without the remote party number, and ModemManager dropped every such report
  ("Ignoring All Call Status indication"), so no call existed for GNOME Calls. Read straight from the
  modem with the new `tools/5g/voice-watch.py`, the same on both carrier files.
  `pmaports/temp/modemmanager` is Alpine's package of the phone's snapshot with one patch that makes
  the number optional; release 10 is installed, with mobile data, 5G and the registration for calls
  back after it. Tried that evening: the owner's call arrived and was taken on the phone, shown as
  from an unknown caller (see the entry on the caller's number). The
  ring was silent because the phone's
  feedback profile is. Also found: a restart of ModemManager alone leaves the phone unregistered for
  calls until 81voltd is restarted (`docs/CALLS.md`).
- MyeOS Android stays a development build for now (8 December, the owner's decision): what the
  `userdebug` build ships was read from its properties and LineageOS's source (USB debugging off, a
  computer has to be accepted on the unlocked screen, root over adb a switch, no `su`, SELinux
  enforcing, the public test keys), with what is switched on on the phone and what a release build
  would change (`docs/MYEOS-ANDROID.md`, "A development build: what is open and what is not").
- `boot_a` with the upgraded packages' initramfs (8 December): the image built from the phone's new
  `/boot/boot.img` was started from memory with its rescue shell, written to `boot_a` and started from
  flash. No failed unit, Wi-Fi as `wlan0`, the lock screen at 9.2 s. `upgrade.sh rehearse IMAGE` is
  how a new image's rescue shell is tried before the image is written, and `rehearse` now keeps the
  tests' output on the phone: on this run the Mac's screen had locked, the shell was reached over its
  serial port and the output did not come back. Run again from the written image: 51 of 51 cases in
  the new rescue shell (`docs/UPGRADE.md`, "The boot image").
- An incoming call did not reach the phone (8 December): the owner called it on Three with the modem
  on `ROW_Commercial`. ModemManager saw no call in 150 s and a text was stored at that moment; the
  modem said it was registered for calls over 4G, and an outgoing call had worked nine minutes
  before. The carrier file is the first suspect. With the modem put on Three's own file by hand no
  call came in seven minutes, and it is not known that one was made. Open (`docs/CALLS.md`, "Incoming
  calls: dropped by ModemManager, then patched").
- The phone's packages upgraded, by a procedure with a way back (8 December): `tools/upgrade/`
  plans an upgrade, tries the whole of it on a copy of `/usr`, `/etc` and `/boot` with the
  packages' scripts, then copies the system aside and upgrades the phone to exactly what the trial
  installed; `rollback` puts the copy back from the rescue shell, and `rehearse` tries that there
  on pretend systems (51 of 51 cases). First run: 273 packages upgraded and 4 new, systemd 263-rc1,
  ModemManager, PipeWire and wpa_supplicant among them; no failed unit after the restart, every
  test passes, the lock screen as soon as before. The first trial stopped on a real conflict:
  Alpine's `alpine-release` now carries `/usr/lib/os-release`, which `myeos-branding` owns
  (1-r7 takes it over). One fault showed only on the running phone: systemd 263 names the Wi-Fi
  interface `wld0`, and the saved networks, tied to `wlan0`, did not connect; a link file in the
  device package (release 15, on the phone by hand) keeps `wlan0`. GNOME Software's Updates page,
  which would run the same upgrade with no copy, is switched off (`myeos-branding` 1-r8). `boot_a`
  still starts with the old initramfs. Not yet gone through by hand on the new versions
  (`docs/UPGRADE.md`).
- A call's sound, and GNOME Calls in the background (8 December): a new package, `myeos-call-audio`.
  Its `call-audio` answers on the session bus where callaudiod would, which cannot switch this
  phone's sound with PulseAudio 17: for a call it puts the sound server on the earpiece's profile,
  switches on the two mixer routes between the modem's call and the codec, and holds the kernel's
  voice device open in both directions (the device takes no sound; the call's sound runs in the DSP
  while it is open). Speaker and mute go through it; everything is put back when the call ends, also
  after a stop or a kill. A link starts GNOME Calls with the session. Installed. Checked from the
  system with no call up, and by the microphone's level on a call with the routes set by hand
  (quiet room 18 to 91, the call up to 22,138). Then a call through it, dialled from GNOME Calls with
  nothing set by hand: answered by the owner and heard clearly; the speaker switched over the bus;
  everything back by itself when the call ended. The owner also confirmed the afternoon's text had
  arrived. After two restarts later that afternoon GNOME Calls was up by itself (8.7 s after the
  kernel's start) and `call-audio` came on the bus's demand (11.7 s). Not yet: mute during a call,
  an incoming call, and a way to change a call's volume (`docs/CALLS.md`).
- A text and a call on Three (8 December): the text was sent in 1.4 s and the call connected, the other
  phone ringing 2.3 s after dialling, both with the modem staying on 4G and its 5G leg, so over 4G as
  this network needs. Two faults came out of it: the Calls service is not started with the session
  (its unit is not enabled; it had not run once since 7 December), so nothing shows an incoming call;
  and nothing in the sound setup routes a call's sound, so the call was most likely silent on this
  phone. Neither is fixed. Whether the text arrived and what was heard is not confirmed (`docs/5G.md`,
  "Calls and texts").
- MyeOS Android connects to 5G (8 December): after the SIM's PIN `myeos-carrier` put `ROW_Commercial`
  in place of Three's own file (30 s from the switch to "modem uses ROW_Commercial"), the radio
  reported 5G available where it had not, and a download of 100 MB ran at 47.5 Mbit/s with a 5G level
  of −110 to −111 dBm throughout. No denial for the service. The first 5G connection in MyeOS Android
  (`docs/MYEOS-ANDROID.md`, "The carrier file that allows 5G").
- The carrier file's switch for MyeOS Android (8 December): `myeos-carrier`, a small program on
  Android's vendor partition that speaks to the modem itself (QMI over QRTR) and puts `ROW_Commercial`
  in place of the file the modem picks by the SIM, as `carrier-config` does in MyeOS Linux. Tried on
  MyeOS Linux against the modem (the switch made, 5G offered again), built into MyeOS Android (build of
  8 December) and installed. In Android it runs in a domain of its own with no denial and waits for the
  SIM's PIN; its `status` shows the modem on Three's own file there. What follows the PIN in Android
  has not been seen yet. `tools/android/package-images.sh` packs a build for the phone
  (`docs/MYEOS-ANDROID.md`, "The carrier file that allows 5G").
- MyeOS Android with the Three SIM (8 December): data works there (Three's own access point, picked by
  Android; a 100 MB download at 42.5 Mbit/s on three 4G carriers) and it is registered for calls and
  texts over 4G. No 5G: the cell is not said to offer it, as in MyeOS Linux while the modem is on the
  carrier file it picks for this SIM, and Android has nothing that switches the file. Three's proxy cuts
  a download short there too. Back in MyeOS Linux, the first start on `myeos-modem` 1-r9: one switch
  after the PIN, data on the profile made for this SIM, and the service past its ten-minute mark
  without ModemManager losing the modem (`docs/5G.md`, "MyeOS Android with this SIM").
- 5G after a change of network mode, at any time (8 December): `carrier-config` no longer ends after
  its ten minutes. It listens to ModemManager and, after a change of the modes that still allows 5G,
  activates the active carrier file once more; the chosen modes stay (`myeos-modem` 1-r9, installed;
  `test-carrier-switch.sh`). On the phone: three changes made as Settings makes them, each handled, 5G
  offered and used after the last. Not ending also stops the service taking the QMI proxy down with
  it, which had made ModemManager lose the modem and set it up again at the ten-minute mark of every
  start. And mobile data was found to be running on an earlier SIM's profile, which NetworkManager
  refused once it knew this SIM's operator: a profile for Three was made on the phone (`docs/5G.md`,
  "A change of network mode later on").
- A start with the SIM's PIN (8 December): after a restart and the owner's PIN, 5G was there (a 12 s
  download with a 5G level throughout, 48 Mbit/s), the signal refresh was set without help and the
  packet queue setting was in place. The carrier file took all three of `carrier-config`'s switches:
  one at 8 s, before ModemManager showed the modem as locked, and one a second after the PIN, while the
  modem was setting itself up, both wasted. It now asks the modem itself about the PIN until
  ModemManager shows it, and after a PIN waits for the modem to be set up (`myeos-modem` 1-r8,
  installed; `test-carrier-switch.sh` has that start). Seen on a second start the same day: no switch
  while locked, one switch after the PIN, 5G offered, a 12 s download with a 5G level in 12 of 13
  seconds. And on a start where the PIN came 7 hours 21 minutes in, after MyeOS Android had done its
  own switch: the modem was on Three's own file again, one switch, 5G offered, 20 MB at 40.6 Mbit/s.
  `docs/5G.md`, "A start with the SIM's PIN" and "MyeOS Android with this SIM".
- 5G on Three measured further (8 December): the three downloads that ended early were Three's web
  proxy, not the phone. It answers for ports 443 and 80 itself (the phone is told "connected" to a
  server of ours where nothing listens) and cuts a large HTTPS download short when the request asked the
  server to close at the end: 9 of 9 cut, 8 of 8 complete with the connection kept open, all complete
  over Wi-Fi and over ssh. A download of 90 s kept its 5G leg throughout (516 MB, 46 Mbit/s); upload is
  about 3.5 Mbit/s; the top bar reads 5G while the leg is up; the modem is registered for calls and texts
  over 4G. At −110 to −114 dBm the leg adds little: 4G alone gave 31 to 41 Mbit/s there, so the first
  day's "15 to 50" overstated it. New tools: `tools/5g/via-mobile.py`, `mobile-get.py`, `leg-watch.py`,
  `tools/launcher/5g-leg.steps` (`docs/5G.md`, "5G on Three, measured further").
- Incoming packets no longer dropped in bursts (8 December): during downloads through that proxy the
  kernel threw away several hundred packets at a time (traced to `gro_cells_receive`, `CPU_BACKLOG`):
  its queue for them holds 1000 and mobile data arrives in larger bursts. Now 10000, as this phone's
  Android has it (`myeos-modem` 1-r6, installed): ten downloads, none dropped.
- 5G after the network modes are written (8 December): writing the modes through ModemManager leaves
  the modem without 5G until a carrier file is activated again. `carrier-config` now activates the
  active file once more after it has written them (`myeos-modem` 1-r7, installed;
  `test-carrier-switch.sh`; seen on the phone's modem). A change of mode made later in Settings is not
  covered.
- 5G connects (8 December): on Three's network, with the carrier file that allows 5G active, a download
  brings a 5G leg on band n78 (3620.64 MHz, -109 dBm indoors) within a second, and the rate goes from
  about 15 Mbit/s to 50 and more, 89 at best; all pings pass. The first 5G connection on this phone, and
  the first data over the link between its two modems. Three's own carrier file leaves 5G out, and the
  switch to the other had never taken effect because it was made while the SIM waited for its PIN:
  `carrier-config` now waits for the PIN (`myeos-modem` 1-r5, installed; `test-carrier-switch.sh`). Open:
  three downloads ended early, closed from the far end; only a few seconds at a time, in one place
  (`docs/5G.md`, "5G connects").
- A SIM with a PIN is asked for (8 December): GNOME asks for a SIM's PIN once, and the shell cancels that
  prompt while the session is locked; MyeOS starts locked, so such a SIM was never asked for and "SIM
  locked" stayed in the top bar. Found when the owner put a PIN-locked SIM in. The signal extension
  now has GNOME's prompt asked for again after each unlock while the SIM still waits for its PIN or PUK
  (`myeos-modem` 1-r3, installed; `docs/CELLULAR.md`, "A SIM with a PIN"). Tried on the off-screen shell
  through lock and unlock (`tools/launcher/sim-prompt.steps`). Seen on the phone after a restart: the
  prompt opened half a second after the owner's unlock, and the SIM registered 36 s later.
- The top bar's signal levels after a SIM's PIN (8 December): the extension asked ModemManager for its
  2-second signal refresh once per modem, and a modem that turned up locked never got it: no levels, so
  bars from the overall quality and no 5G ever shown. It now asks whenever an enabled modem reports no
  refresh (`myeos-modem` 1-r4, installed; `tools/launcher/signal-refresh.steps`; `docs/CELLULAR.md`,
  "How the bars are worked out").
- A SIM that carries data (8 December): on Three's network MyeOS Linux passes every mobile data test
  (DNS, pings, HTTP, TLS), the first time since 2 December. No 5G leg in 40 s indoors; the modem keeps
  Three's own carrier file in place of the one that allows 5G; calls there need 4G calling, not tried
  (`docs/5G.md`, "A SIM that carries data").

- An index for the tools (8 December): `tools/README.md` says which tool does which job, what each of
  the 17 folders holds, where it runs (the computer, the phone, the build server) and which document
  says more. Five more folders have a page of their own that names every file (`5g`, `android`,
  `camera`, `launcher`, `slot`, beside `boot`, `packages` and `shell`, which had one); the small
  ones are listed file by file in the index. The nine
  scripts that lay loose at the top of `tools/`, helpers from the first bring-up on the build
  machine, are now in `tools/bringup/` with a page saying what they were. `tools/check.py` has a new
  check, "index": a file under `tools/` that no page names fails it, and so does a folder the index
  leaves out (ten planted faults caught, two harmless additions let through). `docs/5G.md` opens
  with where 5G stands and a table of its stages and steps with where each ended; its first
  paragraph still said that nothing joined the two modems.

## 7 December 2026

- One command for every check (7 December): `tools/check.py` checks the syntax of every script, each
  package's checksums (present, right, in the order of the sources), that nothing identifying a phone
  or a person is in the files (patterns, and word for word against a private list read from the phone,
  kept on the computer), and runs the scripted tests; `--phone` adds what needs the phone, the Rust
  programs built without a warning among it. `tools/hooks/pre-push` runs the quick checks before a
  push and looks at the commits going out: what they add, their messages, the author's address. Each
  check was shown to catch a planted fault (16 in the files, 4 in commits). Every commit so far
  passes. Found on the way: one more placeholder checksum, and a compiler warning from the same day's
  fix (`myeos-boost` 1.0.0-r11).
- The faults in the logs looked into (7 December): all 57 crash dumps and the journal of 416 starts.
  One was ours and could do harm: `myeos-slot` aborted when nobody read its output, which in a
  `switch` cut off at the wrong moment would leave slot B's tables with slot A's boot LUN. Fixed
  (`myeos-slot` 1.3.1-r3, and the same in `myeos-boost` 1.0.0-r10; `tools/slot/output-tests.py`),
  built and installed as packages. Most other dumps are programs dying as the session ends. The
  IOMMU faults are the display reading the bootloader's picture; they and the regulator read errors
  need the kernel (patch 0053 written for the second). See `docs/FAULTS.md`.
- The eight MyeOS packages built and installed as packages (7 December): `tools/packages/build.sh`
  builds them with pmbootstrap on the build server (set up in one folder there, nothing else
  touched); `compare-pkg.sh` checks each file against the phone first. Four packages failed at
  first: a dependency that does not exist in `myeos-modem`, a stale checksum in `myeos-branding`,
  checksums out of order in `myeos-boost`, and the two Rust packages not finding cross-built
  programs; all fixed here. 357 of 365 files were already identical on the phone. Installed one at
  a time, verified after each and after a restart. The device, kernel and firmware packages and
  `gnome-shell-mobile` are not built yet. See `tools/packages/README.md`.
- Status page rewritten (7 December): STATUS.md says where things stand today, in short rows; its
  list of changes moved here, by day.
- The 5G modem was off at every start from 5 to 7 December (found 7 December): `x50-up` counts each
  try and stops after two that did not finish, and two restarts made within its 40 s during the
  restart tests of 5 December had counted. A try ended by the phone stopping is no longer counted
  (`myeos-5g` pkgrel 3, installed by hand); the 5G modem links again about 43 s after a start. See
  `docs/5G.md`, "The 5G modem was off at every start from 5 to 7 December".
- Mobile data and 5G checked on both systems (7 December, after the owner reported no 4G in Android
  and no 5G): Android had its mobile data switch off; with it on, both systems connect, and the
  operator sends every web request to its own site, as since the test SIM's data ran out on
  2 December. `lte-data-test.sh` had taken that redirect for a fetched page and now names it.
  Android showed no 5G because the band 8 cell it was on offers none. See `docs/5G.md`, "Mobile data
  and 5G on both systems, checked again".
- systemd's own start (7 December): from the switch to the root filesystem to its first job took
  1.05 s, 0.77 s of it CPU (0.46 s loading about 470 units) and about 0.37 s waiting for the disk
  for its program, libraries and unit files. The initramfs now reads those into memory the moment
  the root filesystem is mounted (`hooks-cleanup/80-myeos-warm-init.sh`, list written by
  `myeos-warm-init-list`, in `myeos-boost`): first job 0.49 s after the switch; over sixteen starts
  from memory the lock screen at 8.68 s instead of 9.24 s; written to `boot_a` (the image from
  before, `boot_a-before-warm-init.img`, is on the Mac since 7 December), six ordinary restarts 8.54
  s on average. Tried and not kept: the kernel's BPF security module off (no gain), and the RAM
  disks' and whole disks' device units taken away (no gain). The rescue shell was tried again with
  this image on 7 December: with the Mac's screen locked its network never came up on the Mac (the
  phone waited in the shell for 25 minutes), so `tools/slot/rescue.sh` now also reaches the shell
  over its USB serial port (`rescue-serial.py`), which did come up; `linux` over that port started
  MyeOS, and both ways were tried again with the Mac unlocked.
- The services' files, the journal's move and the USB controller (7 December): `myeos-warm record`
  writes a second list, what everything opens before the shell (about 2,400 files, 360 MB), and
  `myeos-warm early`, which the initramfs hook now starts in the root filesystem, reads systemd's
  files, then that list, then the shell's, as one reader (three readers and a version that checked
  the lists first were tried and were no better or worse). journald's move of the early log to
  `/var` (0.07 to 0.6 s, growing with the journal file) no longer holds up sysinit.target once the
  machine's journal exists (`myeos-unit-order`). Five ordinary restarts each, before and after in
  turn: GNOME Shell's unit 3.42 s after the switch to the root filesystem instead of 3.63 s, the
  lock screen 6.35 s after it instead of 6.45 s (8.52 s after the kernel's start instead of 8.65 s;
  half of the gain before the shell is lost in the shell's own start). One restart that night had no
  USB network link to a locked Mac: the kernel registered the USB controller just after the
  initramfs looked for it, which the wait for udev (removed on 6 December) used to cover;
  `setup_usb_network` in `initramfs-functions.sh` now waits for it beside the boot (tried with a
  test image that showed it 0.3 s late; the 22 ordinary restarts since had it in time). `boot_a`
  rewritten (the image from before is `/var/lib/boot_a-before-read-ahead.img`; the copy in
  `myeos-boot-images/` beside the repository is the new one). `myeos-boost` is still pkgrel 9, not
  built; installed by hand. The image from before is also beside the repository as
  `myeos-boot-images/boot_a-2026-12-07-before-read-ahead.img`. Leaving the rescue shell could hang,
  found when `linux` left the phone off USB with the shell on its screen: postmarketOS removes the
  shell's USB serial port on the way out, the kernel waits until nothing has the port open, and
  postmarketOS's login prompt on it is started again the moment it ends. `linux` now stops whatever
  has the port open first, and restarts the phone as usual if the start is still in the shell 30 s
  later. Tried on the phone: out over telnet (9 s to MyeOS), out from the serial console (11 s), and
  with the way on broken on purpose (restarted by itself, MyeOS 49 s after `linux`). `boot_a`
  rewritten again (the image before is `/var/lib/boot_a-before-rescue-linux.img`; the copy in
  `myeos-boot-images/` is the new one).
- Android's start (7 December): `tools/android/switch-time.sh` times a round trip MyeOS → Android →
  MyeOS and keeps Android's start logs. Android's audio HAL looked for a battery service this build
  does not have, five times half a second apart, at every start; audioserver waited for it and
  system_server for audioserver. Switched off (`device/oneplus/sm8150-common` patch, build 20261207
  installed on slot B with `install-android.sh --update`): Android's lock screen 14.53 s after its
  kernel instead of 15.29 s (five starts against four), MyeOS → Android about 24.7 s in all. Android
  → MyeOS was 23.2 s before; after, 20.4 to 20.7 s in three of five round trips and 23.3 to 24.0 s
  in two (Android's stop, not explained yet). Left for later: the battery gauge's 0.8 s in Android's
  kernel (a change to charging code), SystemUI's 0.39 s `SystemActions` step, the animation's 0.5 s
  fade.
- Android's stop (7 December): `switch-time.sh` now restarts Android the tile's way (`svc power
  reboot`) and watches the stop live (Android's kernel has no pstore). At every stop init waited the
  full 3 s for Qualcomm's Bluetooth HAL, which never ends on SIGTERM, after everything else (the
  modem's shutdown included) was done. `myeos-shutdown.rc` stops it as init takes over (build
  20261207-2, installed): Android's stop 3.3 s instead of 5.1 s, Android → MyeOS 20.2 s instead of
  21.9 s (four round trips against six). The modem's storage write and shutdown still finish before
  the phone goes down.
- MyeOS's stop (7 December): at a switch, the user's session waited for the file indexer
  (LocalSearch), which took 0.8 to 4 s to quit on SIGTERM; `myeos-quick-stop` now kills it just
  after its SIGTERMs (a killed indexer costs its next start nothing more), and ModemManager's stop
  is capped at 3 s (it waited 5 s when stopped while still setting the modem up). `myeos-slot`
  pkgrel 2, not built; installed by hand. Five switches against twelve: switch to Android's kernel
  8.93 s instead of 10.94 s (8.55 to 9.11 instead of 9.35 to 13.63), MyeOS → Android about 23.5 s in
  all. Left: the modem's own stop, which can wait out the kernel's 5 s when a switch comes while the
  modem is still starting.
- The file indexer after each start (7 December): GNOME's indexer (LocalSearch) indexes the whole
  home folder, and 109,647 of its 97,934 files and 6,528 folders were the phone's kernel build tree,
  `~/kbuild`, which it rechecked at every start (17.7 s of processor time in its first 30 s).
  `~/kbuild/.trackerignore` keeps it out: 351 files indexed, 1.5 to 1.7 s of processor time by 42 s
  after the kernel's start over four restarts, the phone 12 to 14 % busy then. The lock screen
  hardly moved (8.41 s against 8.52 s); the gain is the first half-minute of use. On the phone only
  (the folder is not part of the system); noted in docs/WARP.md.
- The battery gauge in Android's kernel (7 December, at the owner's choice): the bq27411 driver
  wrote its state-of-charge smoothing settings from its probe and waited 0.5 to 1.1 s for the gauge
  to leave its configuration mode, and Android's whole kernel start waited with it. A MyeOS kernel
  patch runs the write beside the start, with the driver's suspended flag holding the readers to
  real readings taken just before (as across a system suspend). Build 20261207-3: Android's init at
  1.57 s instead of 2.45 s, its lock screen at 13.71 s instead of 14.53 s (five starts against
  four); first readings real, the write finished every time, the shutdown write unchanged. Not
  tried: a start on a Warp charger or below 100 %. `build.sh`'s check for MyeOS patches already
  applied no longer races with `pipefail`.
- The launcher and the shell fixes were off from 6 December 20:18 (found 7 December, when the owner
  saw no apps): their guards switched their drop-ins off after test restarts made seconds after a
  start. Both are back on, the guards ignore stops while the system is stopping, and
  `tools/shell/merge-overlays.sh` combines the two drop-ins' `G_RESOURCE_OVERLAYS` (systemd keeps
  only the last, so with both on the fixes had not been loaded). Every start measured since then ran
  without fixes 0013 to 0017 (docs/PERFORMANCE.md).
- SSH by key only, over USB only (7 December): the SSH server took password logins on every network,
  and the account's password is the unlock PIN. Now `myeos-security` (pkgrel 4, not yet built;
  installed by hand) turns password logins off and drops port 22 from everything but the USB cable;
  `myeos-ssh wifi on` lets other networks in, still by key. Checked from the Mac over both, across a
  firewall reload, a server restart and a restart of the phone. See `docs/SECURITY.md`, "SSH".
- Leftovers cleared (7 December): 31 GB freed on the phone (six superseded MyeOS Android builds,
  eight older `boot_a` backups, old animation files, a profiling recording, 800 MB of logs); every
  boot image and the whole log were copied to the Mac and checked first. The journal is now kept to
  200 MB (`myeos-boost`, `journald-size.conf`). See `tools/boot/README.md`, "Where the boot images
  from before are".

## 6 December 2026

- Shell start profiled with perf (6 December): `tools/shell/perf-boot.sh` records a boot,
  `perf-shell.py` breaks down the shell's main thread. From systemd starting the shell to the lock
  (3.58 s): running 2.20 s, sleeping 0.58 s, waiting for the disk 0.50 s (0.27 s of it libwacom's
  tablet database), waiting for a CPU 0.31 s; about 0.5 s of the running on slow cores or low
  clocks.
- GNOME Shell's start-up files read in early (6 December): `myeos-warm` in `myeos-boost` (pkgrel 8,
  not yet built; installed by hand on the phone with `myeos-warm.service`) records once which files
  the shell reads (about 1,300 files, 190 MB) and reads them in from about 5 s at idle priority.
  Lock screen at 11.66 s after the kernel's start on average over six restarts, against 12.38 s; the
  shell's disk waits 7 ms instead of 495 ms.
- GNOME Shell's start on the big cores (6 December): `myeos-boost` (pkgrel 9, not yet built;
  installed by hand on the phone) sees the shell about 20 ms after it starts and keeps its threads
  on CPUs 4 to 7 at nice -10 until about 1 s after the lock screen. All eight cores are busy while
  the session starts, and the shell had been spending 0.27 s on the A55 cores. Lock screen at 11.40
  s against 11.65 s over twelve restarts, off and on in turn; no A55 time left. The session's CPU
  floor was not missing at the start, as the perf notes had said.
- GNOME Shell's synchronous D-Bus calls at its start (6 December): the accessibility bus now starts
  with the session, and polkit-gnome's agent (which this gnome-session starts despite its "not in
  GNOME" condition, only for it to fail) is kept out through a MyeOS XDG config directory
  (`myeos-boost`, pkgrel 9, not yet built; installed by hand). D-Bus waits 79 ms instead of 159 ms;
  shell unit start to lock 2.49 s against 2.57 s over twelve restarts. The remaining ~55 ms
  (logind's `OnExternalPower`, mutter's environment calls) needs a mutter patch.
- The start before the session shell (6 December): `tools/boot/trace-boot.sh` traces a boot with
  tracefs from the root filesystem's `/sbin/init`, before systemd; `boot-trace.py` reads it. Three
  needless waits removed in `myeos-boost` (pkgrel 9, not yet built; installed by hand): Flatpak's
  environment generators (0.22 s of systemd's start; masked, the same `XDG_DATA_DIRS` set in
  `environment.d`), and, through `myeos-unit-order` (a systemd generator writing copies of the
  units), `systemd-user-sessions` waiting for NetworkManager before GDM and the core dump service
  before sysinit.target. Shell unit start 8.32 s against 8.84 s, lock screen 11.05 s against 11.50
  s, over twelve restarts. Still open: udev's device replay at start (about 6 s of CPU), systemd's
  unit loading.
- systemd's mount rate limit (6 December): systemd starts no mount unit for up to a second once the
  mount table changes more than five times in a second, which its own mounts at the start do;
  `/tmp`, `/boot` and systemd-machined's absent container image waited, and local-fs.target with
  them. `myeos-unit-order` now mounts `/tmp` before the limit applies and masks the image's mount
  when there is none; `/boot` is `nofail` in `/etc/fstab` (added by `myeos-boost`'s install
  scripts). local-fs.target 4.84 s instead of 5.80 s, shell unit 8.02 s instead of 8.24 s, lock
  screen 10.82 s instead of 11.10 s over twelve restarts.
- udev's replay of the devices at start (6 December): 384 of the 1,024 replayed devices left out
  (classes that came out of `udevadm test` with no effect, the amba devices that only loaded the
  unused CoreSight modules, the 32 legacy ptys), and MyeOS's copy of `80-drivers.rules` skips the
  module lookup for devices that already have a driver (`myeos-boost`, pkgrel 9, not yet built;
  installed by hand). udev CPU in the first 42 s 8.1 s instead of 9.4 s; shell unit 8.05 s instead
  of 8.29 s, lock screen 10.91 s instead of 11.12 s over twelve restarts.
- The unused partitions out of udev's replay (6 December): the 114 partitions MyeOS does not use
  cost udev 19 ms of CPU each at every start, though the initramfs's udev had already set them up
  with the same rules; and through udev's watch, fwupd's start made udev probe all of them again
  after the lock screen. They are no longer replayed (`udev-trigger-devices.conf` in `myeos-boost`,
  pkgrel 9, not yet built; installed by hand); their links and properties are the same. udev's CPU
  in a boot 4.3 s instead of 8.1 s, shell unit 7.69 s instead of 7.91 s, lock screen 10.54 s instead
  of 10.72 s over twelve restarts. `tools/boot/udev-events.sh` records a boot's device events.
  Skipping the USB-only rules files for other devices was tried and not kept (udev CPU 7.2 s against
  7.9 s, the lock screen no sooner).
- fwupd no longer starts with the session (6 December, the owner's choice): GNOME Software's fwupd
  plugin started the firmware update daemon about 2 s into every session; it took 8 to 12 s to start
  and about 9 s of CPU just after the lock screen, to list the UFS drive with no update for it.
  GNOME Software now runs without that plugin (`gnome-software.service.d/60-myeos-no-fwupd.conf` in
  `myeos-boost`, pkgrel 9, not yet built; installed by hand) and loses its firmware updates;
  `fwupdmgr` still starts fwupd on demand.
- The initramfs, 1.3 s instead of 2.7 s (6 December): it replayed all 1,357 devices through udev and
  waited for the last one before doing anything else (`udevadm trigger` alone took 0.9 s), then
  waited 0.55 s for plymouthd to put "Loading" on the splash. Now udev does the keys and the screen
  first and the rest beside the boot, a hook waits for it just before the switch to the root
  filesystem, the message is not waited for, and the screen's step waits for the display driver
  proper (`initramfs-functions.sh`, `initramfs-udev-settle.sh` in `myeos-boost`; the charge hold's
  messages keep their place, `myeos-power` pkgrel 9; neither built, installed by hand). Tried from
  memory with `fastboot boot` (twelve starts, old and new in turn: lock screen 9.16 s instead of
  10.51 s), the charge hold tried with a pretend 2 % battery, then written to `boot_a` with
  `tools/5g/boot-a-image.sh` (the image from before, `boot_a-before-initramfs-udev.img`, is on the
  Mac since 7 December): eight ordinary restarts, lock screen 9.22 s on average, every device's udev
  properties and links as before. Not tried: the rescue shell with a key held (the key check now
  comes about 1.3 s after the kernel's start, not 3 s); the splash was not looked at.
- The rescue shell without a key to time (6 December, as the owner asked after Volume Up was missed
  by the quicker initramfs): a restart in the bootloader's recovery mode opens it
  (`androidboot.mode=recovery` on the kernel's command line; `check_keys` in `myeos-boost`'s
  initramfs functions). `myeos-rescue` on the phone, `tools/slot/rescue.sh enter` from the computer
  (over SSH, or from the bootloader with a copy of the boot image started from memory), or "Recovery
  mode" in the bootloader's menu (not tried). `linux` in the shell goes on into MyeOS
  (`tools/slot/rescue.sh linux`). Tried both ways from the computer; written to `boot_a` (the image
  from before, `boot_a-before-rescue-mode.img`, is on the Mac since 7 December; a copy of the new
  one is in `myeos-boot-images/` beside the repository). The volume keys are watched from about 0.9
  s until the check at about 1.3 s and either one opens the same shell; not tried with a key since.

## 5 December 2026

- MyeOS Android's SAR sensor (5 December): Android had none. Its vendor files are the 4G model's,
  whose `msmnile_sx932x.json` points the sensor DSP at Qualcomm's reference address for the SAR chip
  (0x28, IRQ 119); the GM1920's chip is at 0x2C with IRQ 87, as the phone's own stock file says and
  as MyeOS Linux uses. Found with `tools/sensors/ssc-lookup` (a read-only query of the sensor DSP):
  one `SX932X_SAR` on MyeOS Linux, none in Android, where it showed up for a moment during the start
  and the sensors service then waited 3 s for it, holding up Android's system server.
  `tools/android/sar-config.py` (run by `build.sh`) now writes the stock file's values from the
  vendor's own `_op` file, with a higher version so the sensor DSP replaced what it had stored on
  `persist`; built, installed with `--update` and checked: `SX932X_SAR` in Android, answering in 1
  ms, the sensors service ready in 3.7 s instead of 6.5 s, and Android's lock screen 15.1 s after
  its kernel started instead of 16.9 s. Whether the modem now lowers its power near the body cannot
  be seen from here. See `docs/MYEOS-ANDROID.md`, "Android's SAR sensor".
- Wi-Fi's 3 s at every disconnect (5 December): ath10k waited 3 s for the WCN3990 firmware to
  confirm a pairwise key's removal, which it never does, holding the network locks, at every
  disconnect and so at every power-off and restart. Kernel patch 0052 returns once the removal is
  sent (snoc only). The phone runs it as a module in `updates/`, built from 7.4-rc1 with the
  repository's three ath10k patches, which rebuilds the shipped driver string for string, and
  checked against the running kernel's structures: `nmcli device disconnect wlan0` 0.52 s instead of
  3.53 s, reconnects and traffic as before; a restart from `systemctl reboot` to the next kernel 9.7
  s instead of 12.3 to 12.4 s, with Wi-Fi, the modem and every unit up afterwards. See
  `tools/wifi/ath10k/README.md`.
- GNOME Shell's start (5 December): timed from inside the shell without a profiler (its JavaScript
  copied out of libshell and loaded with log lines through G_RESOURCE_OVERLAYS; `tools/shell/`). The
  longest stall before the lock screen was the shell waiting 0.37 s while GVfs's five volume
  monitors were started one by one; `myeos-gvfs-early.service` (myeos-boost) starts them with the
  session: the shell's own start 3.7 to 3.9 s instead of 4.3 to 4.6 s, the lock screen at 12.73 s
  after the kernel's start on average over nine restarts instead of 13.44 s. The rest is in
  gnome-shell's own code (calendar, search, building the lock screen) and in mutter's and GJS's
  start. A crash caused by a diagnostic during this work switched MyeOS's extensions off for about
  25 minutes (GNOME's after-failure safety); restored.
- gnome-shell patches for its start (5 December): patches 0013 to 0017 in `gnome-shell-mobile`
  (pkgrel 20, not yet built; run on the phone through `G_RESOURCE_OVERLAYS` with
  `tools/shell/fixes.sh`): the calendar updates its event marks in place instead of rebuilding, the
  search and the on-screen keyboard are set up at `startup-complete`, extensions load in their
  enabled order (`autolock@myeos` first), and the autorun and automount components (GVfs) wait for
  the start's end. Lock screen at 12.38 s after the kernel's start on average over six restarts,
  against 12.73 s; from mutter's start to the lock 3.33 s instead of 3.48 s. The rest of the shell's
  start is asynchronous set-up that needs a sampling profiler to break down. See
  `tools/shell/README.md`.

## 4 December 2026

- Switch speed (4 December, as the owner asked): MyeOS to Android went from about 70 s to 27.6 s.
  Android had waited 30 s at every start for five sensor types its firmware lacks, left in the
  sensors service's learned list on `persist` by an older OxygenOS; taken out on the phone, Android
  starts in 15.1 s instead of 47 s. MyeOS's restart stopped its session, user manager and network
  one after another; `myeos-quick-stop.service` now signals them together, and MyeOS's stop went
  from about 16 s to about 6.4 s. Android to MyeOS took about 34 s (5 s Android's stop, 6 s
  bootloader, 22.5 s MyeOS's start). systemd no longer tracks Android's partitions
  (`99-zz-myeos-partitions.rules` in `myeos-boost`: 1,324 device units down to 417), which took
  about 3 s off MyeOS's start (GDM's shell at 17.8 s after the kernel instead of 20.9 s). MyeOS's
  stop is 5.3 s in its journal; its longest part is now Wi-Fi's 3 s, because the Wi-Fi firmware
  never confirms a key removal at any disconnect (a driver change would fix it; SIGKILL does not).
  MyeOS's own versions of three of pmOS's initramfs steps (`initramfs-functions.sh` in
  `myeos-boost`: no one-second sleep at the key check, the MyeOS disk found by its partition name
  instead of three full `blkid` scans of all 145 block devices) took the initramfs from 6.05 s to
  2.6 s; tried from memory with `fastboot boot`, its fallback to pmOS's own search tried too, then
  written to `boot_a`, built with the 5G device tree changes, which `/boot/boot.img` does not have.
  On the next restart GDM's shell was at 14.3 s after the kernel instead of 17.8 s; nothing failed,
  the 5G modem linked. The kernel no longer waits 1.1 s at start-up for the 5G modem's PCIe link,
  which the modem, still off then, never gave (`pcie1-test-image.py --no-link-wait` changes the one
  instruction that calls the wait; this kernel has no other way to skip it): `/init` at 0.75 s
  instead of 1.79 s, GDM's shell at 13.25 s instead of 14.3 s, the 5G modem linked as before.
  `boot_a` is built with `tools/5g/boot-a-image.sh`. Timed switches on 5 December: MyeOS to Android
  30.4 s and 31.8 s, Android to MyeOS 27.1 s, then about 24.5 s. That evening MyeOS's start lost
  three more stalls: systemd still received every Android partition's events because a udev tag
  stays once set (now never set: `98-myeos-partitions.rules` and MyeOS's copy of
  `99-systemd.rules`), the sensor DSP's 3,630-line log flood made systemd wait on journald
  (rate-limited), and the PMIC clock driver set the clock to 1970 mid-start, so journald rotated its
  journal (driver now in the initramfs, time set once). The quicker start then skipped the sensor
  DSP's server (now started by its device). MyeOS's lock screen is ready 11.7 s after the kernel's
  start, 15.3 s that morning. udev's coldplug now replays devices only (1,039 events instead of
  about 2,530), 0.4 s off. Since 5 December the phone starts straight into the owner's session,
  locked before the desktop is drawn (`myeos-autologin`, `autolock@myeos`, `docs/SECURITY.md`): the
  lock screen shows at 13.5 to 14.3 s instead of the login screen at 11.3 s, and the desktop is
  there at once after the PIN instead of 2.3 to 3.6 s later; the keyring unlocks with the PIN, the
  duress check is unchanged, and auto-reboot now waits for a first unlock. Starting services only
  after the lock screen was tried and gained nothing. Profiling the session's GNOME Shell (strace
  and /proc sampling; GJS has no profiler here) found it blocked on PulseAudio's autospawn;
  PulseAudio now starts with the session (`myeos-pulseaudio.service`) and the lock screen shows at
  13.0 to 13.2 s instead of 13.5 to 14.3 s. Still open: the rest of the session shell's JavaScript
  start-up (needs a JavaScript profiler), udev's settle in the initramfs (1.2 s). Mobile data stayed
  down for minutes in 5 of 14 starts: when the modem appeared before its carrier file had settled,
  the network refused NetworkManager's first connect ("Multiple PDN connection to same APN", most
  likely against the IMS connection 81voltd opens for the modem), and NetworkManager then waited its
  fixed 5 minutes. `myeos-carrier-config` now reconnects it once the modem has settled (74 s in a
  start with the race, instead of 5 to 10 minutes); see `docs/CELLULAR.md`. See
  `docs/MYEOS-ANDROID.md`, "How long a switch takes".

## 3 December 2026

- Userdata split (3 December, half each as the owner chose): MyeOS now runs from `myeos` (sda20,
  121.4 GB, the old partition renamed) and `userdata` (sda21, 121.4 GB) is new, empty and discarded,
  for MyeOS Android. Done from the initramfs rescue shell (Volume Up at start; the first try missed
  the key check, which runs once about 3 s after the kernel starts) with `myeos-slot` 1.2.0 and
  `tools/slot/split-rescue.sh`, after a full backup to the Mac and tests on copies: e2fsck clean,
  root shrunk to 120.9 GB with all 188,581 files, both tables read back, and at the next start the
  initramfs did not grow root back. See `docs/MYEOS-ANDROID.md`.
- MyeOS Android's own parts (3 December): a "MyeOS" tile in Android's quick settings restarts into
  MyeOS Linux through `myeos-slot` 1.3.0 built for the vendor partition (same source; disks, slot,
  config and the UFS boot-LUN query ioctl adapted to Android), started by init on a property the
  tile sets, with its own SELinux domain; a "Ghost" tile starts and leaves ghost mode, an ephemeral
  guest whose keys are never stored, and every guest is made ephemeral. LineageOS's Updater is out,
  and patches make `update_engine` (also recovery's sideload) and the boot HAL refuse slot A. All of
  it is in `tools/android` (vendor-extra, patches); the SELinux policy passes the platform's checks
  (the first try caught two rules), and the full build makes a 1.2 GB flashable zip (26 min with
  ccache), not flashed. The Linux tests pass unchanged with 1.3.0, now installed on the phone. Not
  tried on Android yet: slot B has nothing on it. See `docs/MYEOS-ANDROID.md`.
- MyeOS Android installed on slot B (3 December), from MyeOS with `tools/slot/install-android.sh`:
  the images checked with `avbtool`, copied over USB through the Mac, `boot`, `dtbo`, `vbmeta`,
  `system` and `vendor` written to slot B and read back; all 16 firmware images were already the
  same as slot B's, so none was written. `metadata` was saved to the Mac and zeroed, and slot B is
  marked bootable (one byte). Slot A is still active and MyeOS starts as before; the Android tile
  now offers the switch. Android has not been started yet.
- MyeOS Android's first start (3 December): the first try stopped in Qualcomm's crashdump screen
  when the 5G modem failed (the 5G model's extra subsystem kept the "reset the phone" default); with
  that set by hand the second try started fully, with LTE calls and data, the MyeOS app and no
  Updater. The 5G modem loads and comes up, then shuts itself down within a second (being looked
  into). Back to MyeOS: the MyeOS tile's request went unanswered because of two SELinux rules
  missing from the policy (init dropped the tile's trigger; the boot-LUN ioctl was refused after the
  partition tables were switched), so the switch was finished from adb's root shell, and MyeOS
  started on slot A as before. Fixed for the next build: both rules, `myeos-slot` 1.3.1 (checks it
  can reach the boot LUN before changing anything), the 5G modem restarting on its own, MyeOS's
  tiles in quick settings by default, and an `--update` mode for the installer that keeps Android's
  data; built (29 min) and installed over the first one with `--update` the same evening (about two
  minutes; Android's data kept, the firmware the same, slot A still active). Since then both tiles
  switch: Android's MyeOS tile restarts into MyeOS by itself, and a switch from MyeOS starts Android
  first time now that MyeOS holds the 5G modem in reset at the end of every shutdown
  (`myeos-5g-off`; before, the modem kept running through MyeOS's warm restart and Android's driver
  panicked when it could not start it, so every first start after MyeOS ended in crashdump). See
  `docs/MYEOS-ANDROID.md`.
- How a switch looks (3 December, as the owner asked: clean and consistent): both ways it shows
  MyeOS's animation while one system stops, the bootloader's unlocked warning and the MyeOS logo,
  then the animation while the other starts. Android shows MyeOS's animation in place of LineageOS's
  and of its "Restarting…" screen. The animation's loop is now a full turn, so it no longer jumps at
  each repeat (MyeOS's `boot_a` rebuilt with the new initramfs, only the ramdisk changed). The
  OnePlus logo in `LOGO_b` is replaced by the MyeOS mark (80 %, to fit its slot without moving the
  other pictures; `tools/logo/oneplus-logo.py`). The unlocked warning stays: it is in the signed
  bootloader. See `docs/MYEOS-ANDROID.md`, "How a switch looks".

## 2 December 2026

- Speed, second look (2 December): GPU, CPU, storage and app start-up measured healthy (apps 0.6–1.1
  s to first frame). Found the session's 30 % CPU floor gone from GNOME Shell's main thread (mutter
  resets it), so launcher-started apps ran without it. New `myeos-boost` (Rust): clocks to their
  maximum while the screen is touched and 1.5 s after, and keeps the shell's floor; launches 11–19 %
  sooner. Package and update work at login now at idle priority. See `docs/PERFORMANCE.md`.
- Auto-lock tile in quick settings (2 December): the screen timeout from 30 seconds to never, kept
  by Low Power Mode once chosen. Installed on the phone by hand; myeos-power not rebuilt.
- Warp charging (2 December): works with the owner's Warp adapter: 18 % to 31 % in nine minutes at
  2.6 to 2.8 A (1.95 A without), battery 28.4 to 32.0 °C, and again after a replug. Kernel module in
  `tools/warp/`, installed by hand and loaded at start-up; the lock screen shows a ring with the
  level to 0.1 % and "Warp charging" (charging@myeos), seen by the owner on the phone. Not yet seen:
  a session to the MCU's "full", and why the current stays near 2.7 A. See `docs/WARP.md`.
- 5G on the home network (2 December): mobile data works at home; no cell on any Vodafone LTE band
  (1, 3, 7, 8, 20; none on 38) offers 5G there; "5G preferred" is refused by the modem, as it means
  standalone 5G, which the X50M does not do. See `docs/5G.md`, sixth and seventh steps.
- 5G cause found (2 December): the modem runs the Vodafone UK carrier file, whose policy allows no
  5G; of the 49 carrier files in the phone's firmware only EE's allows it. Switching the modem to
  the EE file writes to the modem's storage and waits for the owner's agreement; its storage
  partitions are backed up. See `docs/5G.md`, eighth step.
- EE carrier file (2 December, with the owner's agreement): under it the home cell reports "5G NSA
  Available: yes", also with the 5G modem linked on a test boot, but the network answers "DCNR
  Restriction: yes" (subscription or device list). The modem goes back to the Vodafone file at each
  start. Next: whether this plan has 5G, or an EE SIM. See `docs/5G.md`, eighth and ninth steps.
- ROW carrier file (2 December): the cell offers 5G and VoLTE stays up; calls and texts work. With
  the 5G modem linked, the main modem told, a fresh attach and a download, the network still answers
  "DCNR Restriction: yes" and adds no 5G. The top bar's "5G" under EE or ROW is the cell's offer,
  not a connection. See `docs/5G.md`, tenth step.
- 5G file permanent (2 December): `myeos-carrier-config.service` (myeos-modem) puts the modem on
  ROW_Commercial at every start in place of the Vodafone file; installed by hand. EN-DC is enabled
  in the modem. A real 5G link needs the network to lift "DCNR Restriction" for this line and phone,
  and the 5G modem running on the installed system (kernel build and flash). See `docs/5G.md`,
  eleventh step.
- 5G modem at every start (2 December, flashed with the owner's agreement): `boot_a` has the 5G
  device tree changes, the patched IPA and MHI drivers are in `updates`, and `myeos-5g.service`
  brings the 5G modem up and links it 51 s after power-on. The network still restricts DCNR on this
  Vodafone SIM. Under ROW, VoLTE does not come back after a restart (calls over 2G). Old boot image
  kept on the phone. See `docs/5G.md`, twelfth step.
- O2 network SIM (Tesco Mobile, 2 December): no DCNR restriction and the cell offers 5G, so
  Vodafone's restriction was Vodafone's; but a download stays on LTE and the main modem never talks
  to the 5G modem. The modem got stuck in "shutting-down" after the SIM swap until a restart. The
  test SIM's data ran out (about 210 MB used by the tests). See `docs/5G.md`, thirteenth step.
- QRTR bridge (2 December): mainline's QRTR kept the two modems from hearing of each other;
  `tools/5g/qrtr-bridge` passes their services and messages on, as Android's IPC router does. A
  first build made the main modem fail every 40 s (its source dropped messages sent before the
  "hello"; the phone's kernel waits); fixed, no failures since. The modems now talk, the 5G modem
  links, but no 5G leg yet on O2. Next: the main modem's diagnostic log. See `docs/5G.md`,
  fourteenth step.
- The modems' own logs (2 December): the main modem's diag works when the phone takes its side as
  Android does (`tools/5g/diag-direct.py`), the 5G modem's through its MHI diag port
  (`x50-diag.py`). On O2 the network sets up three n78 measurements, the phone claims n78 and
  B1+n78, the two modems work together over the bridge, and the 5G modem measures: one cell at
  −124.8 dBm where the network wants −117 dBm. So no report, no 5G leg: it waits on signal (window
  or outdoors). See `docs/5G.md`, fifteenth step.
- Mobile signal in the top bar (2 December): `cellular@myeos` (myeos-modem) shows 5G/4G/3G/2G and up
  to five bars from ModemManager's live levels, or No signal, No SIM, SIM locked, SOS, Off, in place
  of GNOME's cellular icon (which says 5G for the cell's offer). 5G only while a 5G signal is
  measured. myeos-carrier-config keeps the modes at 2G-5G, 4G preferred (5G first for this
  non-standalone 5G modem). By a window n78 is -119 to -122 dBm, still short of the network's -115.
  See `docs/CELLULAR.md`.
- MyeOS Android started (2 December): a full Android on slot B, LineageOS 24.0 (Android 17) with no
  Google software, on top of LineageOS's OnePlus 7 Pro and an unofficial 5G-model tree that reports
  calls, data, Wi-Fi, camera and sensors working. The build server is set up
  (`tools/android/build-server-setup.sh`) and the source is downloading. Nothing on the phone has
  changed yet. See `docs/MYEOS-ANDROID.md`.
- Slot tool (2 December): `myeos-slot` (Rust) reads and sets this phone's A/B slots, which qbootctl
  cannot: the attribute byte both GPT copies keep per partition, the type GUIDs the early bootloader
  finds its images by, and the UFS boot LUN. Tested on sparse copies of all six LUNs' GPTs with an
  independent checker. Slot B is now marked unbootable, so a failed slot A can no longer fall
  through to it; one byte changed, all tables valid. A restart afterwards started slot A as before
  (running in 52 s, no failed services). See `docs/MYEOS-ANDROID.md`.
- MyeOS Android switch tile (2 December): an "Android" tile in quick settings restarts the phone
  into MyeOS Android after asking, through `myeos-switch-slot@b.service` and a polkit rule for the
  user at the phone. While slot B has nothing installed it says "Not installed" and the item is off;
  `myeos-slot` now refuses any slot marked unbootable, which matters because slot B still has YAAP's
  old boot image. Checked off-screen and through the unit on the phone, refused as it should be. On
  3 December it loaded in the real session after a new login, and polkit lets the person at the
  phone (not an SSH login) start only the two switch units. See `docs/MYEOS-ANDROID.md`.

## 29 November 2026

- The launcher redesigned to the ui-skills rules (29 November): full-width rows of 48px, white text
  in any theme, "Opening…" and "Pinned" next to the name, faded edges, keyboard focus. Checked
  off-screen by screenshot and by injected touches in both shell modes; the phone's session has run
  it as a trial since its login at 21:00 that day (loaded from a file, no errors in the shell's
  log), not yet confirmed by the owner. The shell package (pkgrel 19) has not been rebuilt. See
  `docs/LAUNCHER.md`.
- Found while doing that: the phone is logged in to the "GNOME Classic" session (saved choice
  `gnome-classic`, set on 29 November), which forces the light theme, made the old launcher's names
  unreadable and, in the off-screen captures, pushes the battery icon off the top bar. Fixed on 2
  December: back to the normal session, and Classic hidden from the login screen (myeos-branding).

## 28 November 2026

- The charge hold for a flat battery and Low Power Mode (28 November), after the phone ran flat on a
  computer's USB port and restarted in a loop.

## 27 November 2026

- Earpiece and second microphone (27 November).
- The two back cameras and the main camera's focus motor (27 November); MyeOS Camera (27 to 29
  November).

## After milestone 1, undated (26 to 29 November 2026)

- 90 Hz display mode, a 30 % CPU floor for the user session, UFS link at full speed: see
  `docs/PERFORMANCE.md`.
- MyeOS branding: name, boot animation, wallpaper, icon.
- Text launcher in place of the icon grid.
- None of these has been confirmed by the owner yet, except that the launcher was seen (and its
  scrolling, reported broken, has since been fixed).
- The root filesystem is on `userdata` now (renamed `myeos` at the split on 3 December); it was in
  `system_a`.
