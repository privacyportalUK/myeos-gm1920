# Calls

How a call is shown and how its sound is routed in MyeOS Linux, what was
missing until 8 December 2026, and what is in place since.

## The parts

| Part | What it does for a call |
|---|---|
| ModemManager | Makes, takes and ends the call through the modem. On a network without 2G and 3G the modem carries it over 4G by itself |
| GNOME Calls | The dial pad, the call screen, the ringing. It has to run in the background, or nothing shows an incoming call |
| `call-audio` (the `myeos-call-audio` package) | A call's sound: the earpiece or the speaker, mute, and the connection between the modem's call and the codec. It answers on the session bus where callaudiod would |
| The kernel's voice driver | A third sound device, `VoiceMMode1`, beside the two that apps play to and record from. The call's sound runs inside the audio DSP between the modem and the codec for as long as that device is open in both directions |
| PulseAudio | Still the sound server for everything else. During a call it is on the profile of the output in use, so the amplifiers are set by the same file that sets them for apps |

## What was missing

Found on 8 December 2026 with the first call on Three (`docs/5G.md`, "Calls
and texts"). The call connected; two things around it did not work.

**GNOME Calls was never started.** Its autostart entry is marked hidden
when the session runs under systemd (`X-GNOME-HiddenUnderSystemd=true`),
which leaves the job to its user unit, `calls-daemon.service`.
postmarketOS's preset enables Chatty's unit and not this one. The journal
went back to 7 December and 51 starts, with not one line from Calls: an
incoming call had nothing to show it.

**Nothing routed a call's sound.** Three things were missing at once:

- The mixer routes. The kernel has them (`QUAT_MI2S_RX Voice Mixer
  VoiceMMode1` for the call to the two amplifiers, `VoiceMMode1 Capture
  Mixer SLIMBUS_0_TX` for the microphones to the call) and nothing switched
  them on: the sound setup has one use case, for apps.
- The voice device held open. Nothing opened `VoiceMMode1`. The kernel
  starts the call's session in the DSP when the device is open for playback
  and for capture, and ends it when either closes.
- A switch between the earpiece and the speaker. callaudiod, which GNOME
  Calls asks for it, looks for one output with an earpiece port and a
  speaker port, or for a profile named exactly "Voice Call". PulseAudio 17
  makes every output of this phone a profile of its own ("HiFi (Earpiece,
  Mic)", "HiFi (Mic, Speaker)" and two more with the second microphone),
  so callaudiod found neither and logged "no available output found!" at
  every call.

## What a call's sound needs, tried by hand

Before anything was written, on the phone with no call up:

| Tried | Result |
|---|---|
| The two routes on, then `aplay` and `arecord` on the voice device | Both open it and fail at the first write and read ("Invalid argument"): the device takes no sound. It has no buffer; it exists to be open |
| The two routes on, then both directions opened, given the one format the device has (8 kHz, one channel, 16 bits), prepared and started, with nothing written or read | Both "RUNNING" for as long as they were held; no error from the kernel |

Then a call with the same done by hand, the speaker's profile in use, and
the phone's own microphone recorded through the sound server during it:

| When | The microphone's level, per half second |
|---|---|
| No call, quiet room | 18 to 91 |
| The other phone ringing | up to 22,138: one second at that level, about a second of quiet, and more after |
| After the answer | up to 6,694 |

That is the speaker's sound or the room's; a microphone cannot tell which.
It was enough to build on.

## `call-audio`

`pmaports/main/myeos-call-audio/call-audio`, installed as
`/usr/libexec/myeos/call-audio`. GNOME Calls asks the session bus name
`org.mobian_project.CallAudio` for three things, and the program does this
for each:

| Asked for | What it does |
|---|---|
| Call mode (a call starts) | Notes the sound server's profile, switches it to the one with the earpiece (the microphone stays the one in use), switches the two routes on, and opens and starts the voice device in both directions |
| Speaker on, speaker off | The profile with the speaker, or with the earpiece again. Only during a call: every call starts on the earpiece |
| Mute, unmute | The microphone path's digital gain (`DEC0 Volume`) to 0, and back to what it was. Only during a call. Measured with no call: the level drops from about 30 to exactly 0 |
| Default mode (the call ended) | The voice device closed, the routes off, the microphone's gain and the profile as they were |

No sound passes through the program. Muting the sound server's input, which
is what callaudiod does, would not mute a call: a call's sound does not
pass through the sound server.

The earpiece's profile sets the amplifiers as it does for apps: the bottom
speaker's amplifier off, the earpiece's at a reduced gain. The speaker's
profile has both at full gain.

While a call is up a note of it is kept in `~/.local/state/myeos/call-audio`
(the profile and the gain to go back to). If the program is stopped during
a call it puts everything back first; if it is killed, the next start finds
the note and does it then.

It is started on the bus's demand. The bus's service file for that name is
callaudiod's own, which the package takes over (`replaces="callaudiod"`);
callaudiod stays installed, as GNOME Calls depends on it, and is no longer
started. In practice something asks for the name about ten seconds into
every session (most likely the visual voicemail player, the one other
program that uses callaudiod's library), so the program runs from then on:
0.2 s of one core to start, 19 MB.

The same package starts GNOME Calls with the session: a link in
`gnome-session.target.wants` to `calls-daemon.service`.

**Why not a "Voice Call" use case in the sound setup,** which is where
other phones keep these routes: the file belongs to the device package,
and the phone's copy of that package is not yet the repository's (STATUS.md,
"The repository is not yet the phone"). The two routes are not touched by
the use case for apps, so they can be switched beside it. When the device
package is built from here again the routes can move into it.

## Installing it into a running session

A new login needs nothing. A session that is already running has
callaudiod on the bus and does not know the new files:

```sh
systemctl --user daemon-reload
gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
	--method org.freedesktop.DBus.ReloadConfig
systemctl --user stop 'dbus-*CallAudio*'      # callaudiod, as the bus started it
systemctl --user start calls-daemon.service
```

## Checked, and not yet

Checked on 8 December 2026:

- `call-audio --selftest`: the switching logic, with a recorder in place of
  the phone (`tools/check.py` runs it).
- On the phone, with no call, asked over the bus as GNOME Calls asks. After
  each request the profile, the amplifiers, the routes, the voice device
  and the gain were read:

  | Request | Profile | Amplifiers, bottom / earpiece | Routes | Voice device | Microphone gain |
  |---|---|---|---|---|---|
  | (before) | HiFi (Mic, Speaker) | on 182 / on 182 | off | closed | 84 |
  | Call mode | HiFi (Earpiece, Mic) | off / on 90 | on | running | 84 |
  | Speaker on | HiFi (Mic, Speaker) | on 182 / on 182 | on | running | 84 |
  | Mute | the same | the same | on | running | 0 |
  | Speaker off | HiFi (Earpiece, Mic) | off / on 90 | on | running | 0 |
  | Unmute | the same | the same | on | running | 84 |
  | Default mode | HiFi (Mic, Speaker) | on 182 / on 182 | off | closed | 84 |

- Stopped during call mode with the microphone muted: everything back as
  in the first row. Killed with `kill -9` in the same state: left as it
  was, and put back by the next start.
- Installed as a package: the bus starts it in callaudiod's place, and
  GNOME Calls is wanted by the session.
- After a restart (two that afternoon; the times are the second one's):
  GNOME Calls was started by the session by itself, from 8.1 s after the
  kernel's start and up at 8.7 s; `call-audio` was started on the bus's
  demand at 11.5 s and up 0.2 s later; no callaudiod, and no unit failed.

**A call through it, answered by the owner** (the same afternoon, after
that day's upgrade of the phone's packages). Dialled from GNOME Calls;
nothing was set by hand.

| Time after dialling | What |
|---|---|
| 2 s | GNOME Calls has asked for call mode: the earpiece's profile, both routes on, the voice device running. `call-audio` logs "call mode: earpiece" |
| 4 s | the other phone rings |
| 6 s | answered |
| 22 s | the speaker asked for over the bus, as the call screen's button asks: the speaker's profile, the rest unchanged |
| 26 s | the call is ended at the other end, 20 s after the answer. "default mode": the profile back, the routes off, the voice device closed |

The owner's word: the call was heard clearly, and the text sent earlier
had arrived. Which direction was heard was not said. The modem stayed on 4G
with its 5G leg throughout, the kernel logged nothing, and callaudiod not a
line. The phone's microphone, recorded through the sound server, read 43 to
176 per half second before the call, 153 to 1,189 while the call was on the
earpiece, 508 to 1,149 on the speaker, and 19 to 89 once the call was over.

Not yet:

- **Mute during a call.** The call ended before that step. With no call up
  it silences the microphone's path (above).
- **Each direction and each output by ear:** the far end in the earpiece
  and on the speaker, and this phone's microphone at the far end, said one
  by one.
- **Whether GNOME Calls' start holds the lock screen back.** It starts
  about when the lock screen shows and takes 0.6 s. Not measured.
- **An incoming call's number.** Incoming calls did not arrive at all at
  first and do since ModemManager has a patch; they show no number. See
  the next section.
- **The volume of a call cannot be changed.** The volume keys change the
  sound server's volume, which a call's sound does not pass through. The
  earpiece's gain is the one fixed value its profile sets.
- A headset, Bluetooth or wired: neither is set up for apps either.
- MyeOS Android has its own sound for calls and is not touched by this.

## Incoming calls: dropped by ModemManager, then patched (8 December 2026)

Nine minutes after the call above the owner called the phone from another
one. The modem was on `ROW_Commercial`, the carrier file that allows 5G
(`docs/5G.md`).

- ModemManager showed no call in the 150 s that were watched, so GNOME
  Calls, which was running, had nothing to show or ring for. The owner saw
  no call on the phone either.
- A text was stored on the phone at the moment of the call, which looked
  like the network's notice of a missed call. It was not: the message
  store's newest entries are two short ordinary texts with a sending time
  half an hour earlier, when the phone was restarting, delivered late.
- The modem said it was registered with the network's 4G calling service,
  with voice available, before and after. The outgoing call had gone out
  on that registration.

The carrier file was the first suspect, because `ROW_Commercial` is known
not to set up calls over 4G by itself (`docs/5G.md`, the twelfth step). It
is not the cause.

**The cause: ModemManager drops the modem's notice of the call.** On the
next call ModemManager's debug log had three lines, two as the call
arrived and one 30 s later as it ended: "Ignoring All Call Status
indication. Remote party number or call information not available".
`tools/5g/voice-watch.py` then read the notices straight from the modem's
voice service, over QRTR and beside ModemManager, on two more calls:

| When | The modem's notice |
|---|---|
| The call arrives | "All Call Status": call 1, incoming, voice (IP), on LTE. Fields 0x01 (the calls), 0x22, 0x27, 0x32, 0x38, 0x39, and 0x2d in a second notice at the same moment. No field 0x10, the remote party number, and not a digit in any field |
| The same moment | 0x0053: the speech codec (narrow-band AMR at 8 kHz) |
| 28 to 30 s later | "All Call Status": call 1, end. Fields 0x14 (the reason) and 0x2e (the reason as text) |

The notices were the same with the modem on `ROW_Commercial` and on
Three's own file, `H3G_UK_Commercial`.

ModemManager used such a notice only if it had both the list of calls and
the list of remote party numbers, and reported a call only if the number
list had an entry for it (`src/mm-broadband-modem-qmi.c`,
`all_call_status_indication_cb` and `process_get_all_call_info`). An
outgoing call has the dialled number in field 0x10, which is why those
work. These incoming calls had no field 0x10, so the whole notice was
dropped: no call existed for GNOME Calls to show, and the call ended
unanswered half a minute later. Why the modem leaves the field out is the
subject of "The caller's number" below.

**The fix: ModemManager with one patch.** `pmaports/temp/modemmanager` is
Alpine's package of the snapshot the phone had (1.25.95 of 17 November
2026, the same commit) with
`0002-broadband-modem-qmi-keep-calls-reported-without-a-rem.patch`: the
remote party number is optional, and every call in the list of calls is
reported, with its number when the modem gives one. ModemManager's own
voice code already handles a call without a number. Built as release 10
and installed on 8 December:

```sh
sudo apk add --no-network -u modemmanager libmm-glib modemmanager-lang \
	modemmanager-systemd modemmanager-udev
```

Of the 122 files in those five packages all but three are identical to
the stock ones: the two programs and the library, rebuilt. The stock
packages are still in apk's cache, so the way back is the same command
with `=1.25.95_git20261117-r0` after each name. A newer ModemManager from
Alpine replaces the package and the patch with it, until the patch is
upstream: after an upgrade, check that an incoming call still rings.

After the restart of ModemManager the modem was connected, mobile data
was up on its profile and 5G was offered, as before.

**Tried with a call the same evening: it arrives.** The owner called the
phone and took the call on it.

| Time after the kernel's start | What |
|---|---|
| 4066.4 s | ModemManager: "call state changed: unknown -> ringing-in (incoming-new)". GNOME Calls: "New incoming call from (null)", and its ring is asked for |
| 4069.7 s | the owner takes the call on the lock screen; `call-audio`: "call mode: earpiece" |
| 4071.3 s | the speaker button on the call screen: "speaker on", the speaker's profile |
| 4175.4 s | the call ends after 106 s; "default mode", the profile back, the routes off, the voice device closed |

The owner's word: the call was received, and it was shown as from an
unknown caller, not with the number that called.

Two things about it:

- **No number.** The modem gives none (above), so ModemManager has none
  and GNOME Calls shows an unknown caller. Where the caller's number is to
  be had on this modem is not known: no field of its notice has a digit.
  During a second incoming call, ten minutes later and also taken, the
  modem was asked for its list of calls (`voice-watch.py --ask`): the
  answer has the call (conversation, voice (IP), incoming) and again no
  remote party number and no digit. See "The caller's number" below.
- **No ring was heard by the microphone, and that is the alert slider.**
  GNOME Calls asked for its ring ("Feedback 'phone-incoming-call'
  triggered successfully") and it ended at once: the feedback profile is
  "silent". This document first put that down to the owner's settings;
  it is the phone's alert slider, the three-way switch on its side, which
  sets the profile (`fbd-alert-slider`, part of feedbackd): top is
  "silent" (no ring, no vibration, no taps from the keyboard either),
  middle "quiet" (vibration only), bottom "full" (the ring tone as well).
  The slider stood at the top. Neither of the other two was tried.

**A restart of ModemManager alone loses calls over 4G.** Found when the
patched one was started. 81voltd, which sets up the data connection for
calls (the access point `ims`) when the modem asks for it, made its one
try while ModemManager was still starting, got "operation cancelled" and
did not try again. The modem said "not registered" for calls for the next
five minutes, until `systemctl restart 81voltd`; it was registered again
26 s after that. A start of the phone does not have the problem. After
any restart of ModemManager on a running phone, restart 81voltd.

## The screen during a call (8 December 2026)

The shell turns the screen off and locks after a while without a touch:
after the time the Auto-lock tile sets, and after ten seconds on the lock
screen. It knew nothing of calls. A call on the loudspeaker went dark and
locked while it was still up; a call answered from the lock screen had ten
seconds of screen; and at the ear the screen stayed on under the cheek.
The owner, that evening: "phone doesn't stay always on when in
speakerphone mode", "screen should dim when placed near an ear", the
screen "can dim if not tapped".

`call-screen@myeos`, a shell extension in `myeos-call-audio` (1-r2),
switched on with the other MyeOS extensions by `myeos-power`'s settings
override (1-r10). While a call rings, is being made or is up:

- the screen does not turn off or lock for want of a touch, and the phone
  does not sleep. It may dim, as always; a tap brings it back. What a
  timer asked for during the call is asked for again when it is over.
- at the ear the screen is off: the proximity sensor is asked for while a
  call is being made or is up (not while one only rings in), the screen
  goes off while it is covered and comes back 0.35 s after it is not. Off,
  the screen takes no touch.
- on the loudspeaker the sensor is let go, and the screen stays on
  whatever covers it.
- the power button keeps its say: it turns the screen off, and the sensor
  then leaves it off; at the ear it turns the screen on, and the sensor
  leaves it on until the phone has been taken away.

How it knows: the calls and their states from ModemManager, the
loudspeaker from `call-audio` (`SpeakerState`), the sensor from
iio-sensor-proxy (`ClaimProximity`, `ProximityNear`; the phone has one,
through the sensor hub). How it acts: on the shell's own power manager
(`Main.powerManager`, part of the phone's shell and not of GNOME's). Its
timers ask it for an action, and the ones that come from a timer are held
back while a call is up; the screen is turned off and on with the
functions it uses itself when a notification lights the lock screen, and
its ten-second timer for that is taken away during a call and set again
after. Those functions are not a public interface: the extension looks
for each before it starts and does nothing without them.

What decides is in one small file without the shell in it
(`call-screen-logic.js`), and `test-call-screen.js` checks it, 19 cases,
under node and under gjs (`tools/check.py`, on the phone too).

**Tried that night, with the owner calling.**

- *It stays on.* On a call answered from the lock screen the shell's
  ten-second timer asked for its blank twice and was held back twice ("a
  call is up: no 'idle-blank' for want of a touch"); the owner's power
  button turned the screen off and on again as it should; and when the
  call ended the blank that had been held came at once, with the lock.
- *It does not go off at the ear: the proximity sensor never says
  "near".* The extension asks for the sensor as soon as a call is up, and
  iio-sensor-proxy has one. It is a Sensortek STK2232 behind the display,
  read by the phone's sensor hub (the SLPI, with Qualcomm's own firmware;
  Linux has no driver of its own for it and asks through libssc). The hub
  finds it, takes the request, and reports "far", and goes on reporting
  "far" with the phone at the ear and with a hand over the whole screen
  (touches all over the screen were recorded at the same moments). The
  light sensor of the same chip works. Its settings files are there, the
  proximity thresholds among them. **Why it never reads "near" is not
  known**, and until it does the screen stays on at the ear. Next: whether
  it works in MyeOS Android on this phone, which uses the same hub.
  (Answered the next day: "The screen at the ear", below.)
- *The first try saw no call at all.* That start began with the SIM
  waiting for its PIN, when the modem has no calls interface yet, and
  nothing told the extension of it afterwards. It now also looks again at
  every change of the modem's state and every 15 s while it has none
  (1-r3; not yet tried with a locked SIM). And what it says is said with
  `log()`: nothing it said with the console's functions reached the
  journal.

**Two things to know when working on it.** Extension code is loaded when
the session starts: `sudo systemctl restart gdm` starts a new session
without touching the modem, so the SIM stays unlocked. But a second
restart within a minute of the first is taken for a crash: the guard
switches the shell fixes off (`40-myeos-shell-fixes.conf.off`), GNOME
switches every extension off (`org.gnome.shell disable-user-extensions`),
and gdm may show its login screen instead of logging in. All three
happened that night and were put back by hand.

## The screen at the ear (9 December 2026)

The phone has no proximity sensor that Linux can read. This is what it
has, what each part was found to do that night and the next morning, and
what `call-screen@myeos` does instead since `myeos-call-audio` 1-r4.

**MyeOS Android uses ultrasound.** There the screen does go off at the ear
(the owner, on a call that night: "works great in myeos android"), and the
log of a call in it says how: its sensor library reports
`isUseUltrasound : 1` and `UltrasoundProximity:: Activate`, and the audio
service starts its `ultrasound_extn`. The earpiece plays a tone too high
to hear, the microphone takes what comes back, and a program in the audio
DSP (Elliptic Labs') decides near or far; the kernel hands its answers on
(`techpack/audio/dsp/elliptic` in Android's kernel,
`/dev/sensor_ultrasound`). The library can also go by infrared or by the
touchscreen; on this phone it goes by ultrasound. Mainline Linux has none
of it: nothing switches the DSP's module on and nothing takes its answers.

**The infrared sensor gives nothing.** The STK2232's proximity reading,
asked of the sensor hub once a second (`tools/proximity/ssc-watch.py
--poll`), is 0 to 13 with the phone open to the room, at the ear and under
a hand ("im literally covering the whole phone", the owner). It stays so
with the supply of its light switched on the way Android's kernel does it
(`infrared_power_control.c`: PM8150L's LDO9 at 2.96 V, for 20 mA;
`tools/proximity/myeos_ir.c` does the same from a module). Android did not
use it either: that supply stayed off through the call in MyeOS Android.
Nothing is missing on the Linux side: both systems run the same build of
the sensor hub's firmware, with the same registry entries for the chip,
the factory's thresholds among them.

**The touchscreen does not report an ear.** In its ear-detect mode
(register 0xEE set to 1) it reported nothing at all while the phone was at
the ear, not a touch and not a status; in its normal mode an ear gave no
touch either, only fingertips did. Android's face detection by touch is
in a panel driver that this phone's Android kernel does not have
(`/proc/touchpanel/fd_enable` is absent).

**The light sensor sees the display.** It sits behind it as well. With
the screen off it read 7; with the lock screen lit for ten seconds it read
70, in the same room in the same minute; on a call with the screen dim it
read about 20. A fall in light cannot say that something covers the phone.

**What the call screen does: the phone's tilt.** `ear-watch`
(`/usr/libexec/myeos/ear-watch`, started by the extension while a call is
up and off the loudspeaker) reads gravity from the sensor hub ten times a
second, as an ordinary user, and prints `near` or `far`:

- near: the screen stands within 30° of upright (the part of gravity that
  goes through the screen is under half of it) for 0.4 s;
- far: the screen is leant back past 45° or lies flat (over 0.7 of it),
  or the phone is upside down, for 0.25 s;
- between the two, and while the phone is shaken, it keeps what it said.

The extension turns the screen off on `near` and on again on `far`; the
power button and the loudspeaker keep their say as before. Each decision
is in the journal with the tilt it was made from. `ear-watch --selftest`
checks the deciding (13 cases) and `tools/check.py` runs it.

It is a stand-in, with two holes. A phone that lies flat is "far" whatever
covers it. A phone held upright in front of the eyes is "near": leaning it
back, or the power button, brings the screen back.

**On a call, 9 December 10:31.** The call came, the extension said "the
tilt is watched, for the ear", and `ear-watch` said "far (tilt x 0.2 y
-0.1 z 9.8)" and nothing after it: the phone lay flat for the call's two
minutes, and the hub's sensors read live beside it said the same. The
owner: "prox sensor still isnt working in linux". Not tried: the phone
held at an ear.

**A real one means the ultrasound.** What Android's kernel does for it is
small: it sets parameters on two modules of the DSP's audio front end
(`0x0F010201` on the microphone's side, `0x0FF10202` on the earpiece's)
and takes the engine's answers as messages with one opcode
(`0x0FF10204`). What is around it is not: the two audio paths have to run
with those modules in them while a call is up, the engine takes
calibration data and some forty settings (the driver's "Ultrasound ..."
mixer controls), Android's audio service starts all of it, and mainline's
driver for the audio front end has a call for none of it.

**The engine answers in MyeOS Linux (9 December, later).** It is in the
audio DSP's firmware that Linux loads as well. `tools/ultrasound/myeos_elus.c`
sends commands to the audio front end beside the kernel's driver and reads
what comes back. With a recording running, a request for the engine's
version, sent to the microphone's port (SLIMBUS_0_TX), was accepted and
answered at once: version 1.5.10822.14, branch `servicing/fulla/ed103`. Its
mode (693, Android's for the earpiece), its microphone index, the start of
its output pseudo-port (`0x8001`) and "on" were all accepted as well. No
reading followed: no engine data, no near or far (parameter 16; Android's
kernel takes byte 12 of that message, 0 for near). So the engine takes
commands and is not yet working on sound.

**What Android does for it, read on a call in MyeOS Android.** Its sensor
library asks for proximity when the call is up, and its audio service
(`ultrasound_extn`) then does four things, in this order: it switches the
engine on ("Ultrasound Enable"); it starts the engine's output pseudo-port
("Ultrasound Rx Port", the audio front end's port `0x8001`); it gives the
engine a microphone, the top one (the codec's ADC3 through decimator 2
to SLIM TX2, one channel at 48 kHz), and starts a sound device
nobody reads, "SLIMBUS_2 Hostless Capture", which starts the DSP's port
SLIMBUS_2_TX; and it starts another, "Quaternary MI2S_RX Hostless
Playback", on the earpiece's port. 175 ms later the engine's first answer
is there, "far". The engine's mode is 693 with the earpiece and 699
otherwise. No calibration is sent and no processing chain is set for the
port: the kernel says there is none for it.

**The engine is tied to the port SLIMBUS_2_TX.** Tried from MyeOS Linux
with `myeos_elus`. The same commands in the same order with the ordinary
microphone port (SLIMBUS_0_TX) started after them: nothing. The port
SLIMBUS_2_TX configured and started by hand from the helper, with nothing
on it: 0.3 s later the engine's start report (mode 693, band 21000 to
23000 Hz). So the engine starts when that port starts, if it has been
switched on by then; switched on afterwards it stays idle, which is what
the first tries had done. A second port on the slim channel the ordinary
recording uses is refused, so the engine cannot share that microphone
path: it needs the codec to send on a channel of its own, and for that the
sound card needs a second capture link, which this phone's device tree for
Linux did not have.

**The link, and a sound device for it** (`tools/ultrasound/us-link-image.py`,
which `tools/5g/boot-a-image.sh` now runs). The device tree gets "SLIM
Capture 2", the codec's AIF2_CAP into SLIMBUS_2_TX, and a sound device to
open it with, "MultiMedia3", for recording only and after the three there
are, so that those keep their numbers. A device of its own because
mainline's routing keeps one source for each sound device: a recording on
MultiMedia1 while PulseAudio plays on it fails and takes PulseAudio's
route with it, and a source switched on and off out of order stays
connected. The front end has to be named in two places, as a link of the
sound card and in the list the kernel's driver registers its front ends
from; with the first alone the sound card does not start at all. Tried as
images started from memory (`fastboot boot`).

**With the link the sensor works.** A recording through the new link has
the top microphone on it, as loud as the ordinary one. With the engine
switched on first, starting it brings the engine's start report and, 0.2 s
after, its first answer: far. The tone is there: recorded through the same
microphone, the band from 21 to 23 kHz is at 238 with the engine on and at
0.21 with it off, with the earpiece's port running (with that port stopped
nothing comes out and the band stays at 0.2). Over a run of ten minutes
two of the engine's own counters went to about 600,000.

**`myeos_us` and `ear-watch`.** The module `tools/ultrasound/myeos_us.c`
is the sensor for the rest of the system: `/dev/myeos-ultrasound` takes
`on` and `off` and gives `near` or `far` as the engine says them. It talks
to the audio front end beside the kernel's driver, as the helper does.
`ear-watch` (`myeos-call-audio` 1-r8) uses it: it routes the top microphone
to the link, writes `on`, opens MultiMedia3 without reading from it, and
passes the answers on. The tilt stays beside it for now: "near" while
either says near. Run by hand outside a call, with a silent playback on the
earpiece to keep its port running, it said "the ultrasound sensor is on",
"ultrasound says far", `far`. The package's udev rules load the module and
give the person at the phone its device (with the mode as well: the access
list entry alone is masked out by the device's 0600). The module is built
on the phone, by hand until the kernel is a package here
(`tools/ultrasound/README.md`).

**Installed, 9 December.** `boot_a` has the image with the link and the
sound device since 12:45 (built by `boot-a-image.sh`; the same bytes came
out of the image that was on `boot_a` with the tool run on it). Before
that it was started from memory, and its rescue shell and the way back
were rehearsed on it, 51 of 51. The image it replaced is on the phone,
`/var/lib/boot_a-before-ultrasound.img`. After a restart from flash the
four sound devices are there, the module is loaded and `ear-watch` gets
the sensor going.

**Two things that went wrong on the way, and are now part of the design.**

- *The module must not be loaded at start-up.* It needs the kernel's
  driver for the audio front end (q6afe) loaded, for its probe. Listed in
  `/etc/modules-load.d`, it brought q6afe in before the audio DSP had
  started; q6afe then spoke to the DSP the moment it appeared, and the DSP
  hung: no sound card (`slim-ngd: QMI TXN wait fail`, `audio_pd register
  listener txn wait failed`), and a shutdown that waited eight minutes on
  the dead DSP before the phone restarted. Two starts in two went that way;
  with the entry gone the next start had its sound again. The module is
  now loaded by a udev rule when the sound card appears.
- *The codec's microphone port has one owner.* SLIM TX2 belongs to one of
  the codec's three capture links, the first that asked for it, and its
  switch reads "on" at all three from then on. The mixer state saved at
  shutdown and put back at the next start therefore hands the port to the
  first link, the ordinary recording's; the sensor's link then has no
  channel, and the DSP refuses to start its port (error 9). `ear-watch`
  takes the port from all three links before it gives it to the sensor's.

**Not seen yet: "near", and a call.** The engine has said only "far" in
MyeOS Linux, with the phone lying on a table and nobody at it. Whether it
says near with a hand or an ear at the phone is the next thing to see, and
then the whole of it on a call, where `call-screen@myeos` starts
`ear-watch` by itself.

## The alert slider was read upside down (8 December 2026)

The switch on the phone's side has three positions: ring at the bottom,
vibrate in the middle, silent at the top. feedbackd sets its profile from
it since the upgrade of that day (`fbd-alert-slider`), and the phone had
no ring tone, no vibration and no taps from the keyboard since. The owner
had the slider at the bottom.

The phone's device tree has the three pins the wrong way round: it calls
the pin that is closed at the bottom "Silent" (value 0) and the one that
is closed at the top "Ring" (value 2). The phone's Android kernel reads
the same three pins as down, middle and up (`tri_state_key.c`: the first
pin low is "down"). So with the slider at ring the kernel said silent.

`alert-slider` in `myeos-call-audio` (1-r3) takes the handler's place: it
reads the same input device and sets the profile by what the positions
really are (0 ring, 1 vibrate, 2 silent), and the package masks
`fbd-alert-slider.service`. Started on the running phone: "the slider is
at the bottom: ring", profile "full". The device tree itself is still
wrong and is to be put right with the next kernel work; then this goes.

Heard by the owner at a call a few minutes later: "It rings". Not tried:
the top position, whose pin has not been seen to close.

## The caller's number (8 December 2026)

Every incoming call showed as from an unknown caller. The cause was in
the modem's settings, not in ModemManager or GNOME Calls, and it is
fixed in MyeOS Linux by `myeos-modem` 1-r10: the caller's number shows,
with 5G as before. MyeOS Android still has the fault (below).

This document said for a few hours that the phone the calls came from
withholds its number. That rested on a misreading of the owner's answer
and is withdrawn.

### What it looked like

- The modem's voice service had no number for the call, anywhere: not in
  its notices as the call rings, is taken and ends, not in its answer for
  that one call ("Get Call Info") and not in its list of calls
  (`tools/5g/voice-watch.py --all`).
- **MyeOS Android showed the same.** The phone was restarted into MyeOS
  Android (build 20261208, Qualcomm's own telephony from the modem up)
  and called: it rang with no number. Qualcomm's IMS service logged the
  call with an empty number and presentation 3, and Android's call log
  has it the same way. 3 is "unknown"; a caller who withholds the number
  is 2, "restricted".
- The same is reported for other Qualcomm phones with calls over 4G on a
  network whose settings the modem's carrier file does not carry, Three
  in the United Kingdom among them (for instance LineageOS's issue 4480,
  and the /e/OS forum's "Activating VoLTE on Fairphone 6 results in
  Unknown caller ID"). None of those reports ends in a fix on the phone.

### What Three sends

Calls over 4G are SIP messages between the modem and the network, and the
modem can log each one (log 0x156E). `tools/5g/diag-direct.py --logs
0x156E` asks for that log, `sip-log-boot.service` runs it for one boot
(it has to be there when the modem starts), and `sip-log.py` prints each
message's first line and the lines that say who is calling, every digit
as "d". An incoming call's INVITE, the same in every call recorded:

```
INVITE sip:...@[...]:ddddd
  from: <tel:ddddddddddd;phone-context=three.co.uk>;tag=...
  to: <tel:+dddddddddddd>
  p-called-party-id: <sip:+dddddddddddd@three.co.uk;user=phone>
```

So **Three sends the caller's number**: in the From line, as a local
number (eleven digits, no country code) marked with
`phone-context=three.co.uk`. There is no P-Asserted-Identity line and no
Privacy line. The modem's own debug messages for the call say "No
P-Asserted-Identity value" and then work from the From line.

### What decides: the carrier file's settings for calls

The same message gave a number or none, by the carrier file the modem ran
on. A carrier file holds two kinds of things: the radio policy, which is
why `carrier-config` replaces Three's file (`H3G_UK_Commercial`) with the
general one (`ROW_Commercial`): Three's leaves 5G out. And the operator's
IMS settings, which say how the modem registers for calls and how it
reads a call's messages. With the file went those: the general file's are
general (no name for the phone, no phone-context, other timers and
services). The calls of that evening, all from the same phone:

| Time | The modem ran on | Caller shown |
|---|---|---|
| 20:18 | MyeOS Android, the general file | unknown |
| 20:53 | MyeOS Linux, the general file | unknown |
| 21:09 | the general file, with Three's phone-context and switches of the common group written over it | unknown |
| 21:30 | Three's own file, whole (no 5G) | **the number** |
| 21:36 | the general file, with all of Three's IMS settings that differ written over it; on 4G and 5G | **the number** |

The settings are read and written over QMI, at the modem's IMS settings
service (service 18), which keeps them in groups (voice, codecs, common,
which services are on, and others), each with a "get" and a "set"
message. Three's file and the general one differ in 25 of 115 settings,
in 8 of 14 groups: session and ringing timers, the address for
conference calls, the phone-context and a set of switches in the common
group (the general file has none), the format and phone-context for
texts, and which services are on (video calls off, for one). **Which of
the 25 gives the number is not worked out**: the common group's two alone
did not, all 25 do. A write is taken up at once: the modem tells its call
and registration parts of the change (its debug messages show it), and
registers again where a service was switched.

Two things that were looked at and left:

- A carrier file of our own (the general one's radio policy with Three's
  IMS settings) is not possible: the files carry a signature.
- Holding Three's file by hand only worked once `carrier-config` had
  stopped watching (ten minutes after the SIM unlocks); before that it
  put the general file back within 20 s, as it is meant to.

### The fix

`pmaports/main/myeos-modem`, 1-r10:

- **`ims-settings`** (`/usr/libexec/myeos/ims-settings`, Python) reads
  every settings group into a file (`save`), and writes the settings that
  differ from such a file back and reads them again to check (`apply`).
  `diff -v` names what differs, digits hidden. `--selftest` checks its
  logic against a made-up modem.
- **`carrier-config`** uses it: just before it replaces the file the
  modem chose by the SIM, it keeps that file's IMS settings
  (`/var/lib/myeos-modem/ims-NAME.json`, root only); on its next round,
  30 s after the general file was activated, it writes them back. A
  switch to another file puts that file's own settings in place;
  activating the file that is already active leaves them as they are
  (tried: nothing differed for a minute after it), and they are looked at
  after one all the same. If the settings cannot be read at a start, the set
  kept at an earlier one is used. Five tries, then it is left. A modem
  that starts on the general file already is left alone: nothing is known
  then about the SIM's operator. `CARRY_IMS="no"` in
  `/etc/myeos/carrier.conf` switches it off.
- Since 1-r11 it does not wait for the next round: after the switch it
  looks every 3 s, and writes once the modem shows the general file's own
  settings at two looks running (they are in place 2 s after a switch,
  measured), then looks once more a round later in case the modem was not
  done. The first start with 1-r10 showed why: see below.
- `test-carrier-switch.sh` plays all of that out against a made-up modem
  (43 checks).

Nothing in it is Three's alone: for a Vodafone or O2 SIM the modem's own
choice is kept in the same way. Only Three was tried.

### Checked, and not yet

- Checked by the owner on the phone, 8 December: the 21:36 call above
  showed the number, with the settings written by hand through the same
  tool, and the phone on 4G and 5G.
- **A start, 8 December 22:09 (1-r10).** The owner typed the SIM's PIN
  23 s before; `carrier-config` said "kept H3G_UK_Commercial's settings
  for calls (saved 14 groups, 115 settings)", switched, and 31 s later
  "H3G_UK_Commercial's settings for calls are on ROW_Commercial (wrote 25
  settings in 8 groups; all read back as saved)". So it does it by
  itself. The owner's call rang inside those 31 s and showed "unknown":
  the reason for 1-r11's sooner write. At 22:28, in that same start, the
  owner called again: "i can see the number", and ModemManager had it, on
  4G and 5G.
- **A start with 1-r11, 9 December 00:51.** The settings were kept at the
  switch and were on the general file 7 s after it ("wrote 25 settings in
  8 groups; all read back as saved"). The next call in that start, at
  10:31, was recorded with its number.
- **MyeOS Android: the number shows (9 December).** Its switch of the
  carrier file is a program of its own (`myeos-carrier`, in Rust). It
  keeps and writes the settings in the same way since commit 7e82007,
  with the sooner write as well; its write was first tried from MyeOS
  Linux (`myeos-carrier ims apply`, after a switch by hand): 25 settings
  written 4 s after the switch, all read back, checked with
  `ims-settings`. With the build that has it installed (20261208-2), a
  call taken in MyeOS Android that night went into Android's call log
  with its number, marked as allowed to be shown.
- Not tried: a Vodafone or an O2 SIM; a call from a number that is
  withheld (it should show as withheld, which is 2, not 3).

### The tools

| Tool | What it is for |
|---|---|
| `tools/5g/voice-watch.py --all` | what the modem's voice service has on a call |
| `tools/5g/diag-direct.py --logs 0x156E`, `sip-log-boot.service` | record the modem's SIP messages for one boot |
| `tools/5g/sip-log.py` | read them, digits hidden |
| `tools/5g/diag-send.py f3-ssids 0-130:51` | switch the modem's debug messages for IMS on in a running capture (`off` at the end); `f3-decode.py` reads them with the modem's own string database |
| `ims-settings diff -v FILE` | which IMS settings differ from a kept set |
