# Warp charging

Warp Charge 30 is OnePlus's fast charging: 5 V at up to 6 A, with a Warp
adapter and a Warp cable. MyeOS charges at normal speed through the PM8150B
until this works. This page is how Warp works on the GM1920, what is in
place for it under mainline, and how to try it.

**State on 2 December 2026: Warp charging works.** The kernel module
`tools/warp/myeos_warp.c` runs the phone's side. With the owner's Warp
adapter (it reports id 0x14) and cable it charged from 18 % to 31 % in nine
minutes, at 2.6 to 2.8 A into the battery against 1.95 A without it, with
the battery going from 28.4 to 32.0 °C, and again after a replug. It loads
at start-up, switched on. The lock screen shows the level to a tenth of a
percent and "Warp charging" (see "On the lock screen").

## The hardware

Warp does not go through the PMIC. A small microcontroller on the board
talks to the adapter over the USB data lines, agrees on the current with
it, and charges the battery over a path of its own, setting the current
itself. The application processor only connects it, answers it, and keeps
it within limits.

From this phone's own device tree (`dtbo_b`, entry 7, "SDX50M MTP 18827 15"):

| Part | Where |
|---|---|
| Fast-charge MCU | I2C bus QUP SE8 (`a80000.i2c`, `i2c-2` under mainline), address 0x26; `compatible = "microchip,oneplus_fastchg"`, though OnePlus's later kernels drive it as an ST STM8S |
| Battery gauge | the same bus, 0x55 (bq27411 under mainline) |
| MCU reset | GPIO 10: high holds the MCU in reset |
| USB data lines to the MCU | GPIOs 94 and 59, together: high gives D+ and D- to the MCU, low to the PMIC |
| Clock | GPIO 92, always driven by the phone, idles high |
| Data | GPIO 93, both ways; the MCU raises it to start a message |

None of these is among the GPIOs reserved for TrustZone (0-5, 83-84,
126-129). Under mainline all five were unclaimed.

The MCU's firmware is in its own flash and stays there. Android checked it
and reflashed it only when it differed. MyeOS never touches it, and never
updates an adapter's firmware either.

## How the phone and the MCU talk

From OnePlus's kernels for this phone (`oneplus/SM8150_SDX50M_Q_10.0`,
`oneplus_fastchg.c`, whose decisions were taken by a closed daemon) and for
the 7 Pro 4G on Android 12 (`oneplus/sm8150_s_12.1_op7pro`, where the whole
protocol is in the kernel, as OPPO's VOOC driver):

- The MCU raises the data line. The phone clocks 7 bits out of it, most
  significant first: clock low for 1 ms, high for 19 ms, then reads the bit.
  Every message starts `101`.
- The phone answers with 3 bits, clocked the same way: two that say allow
  (`10`) or limit (`01`), and one for the gauge type (1 for a bq27411).
- The messages: a Warp adapter answered (0x52), the phone may read the
  gauge now (0x58, every few seconds in a session), battery full (0x53,
  0x5a), adapter gone (0x54), bad connection (0x55, 0x59), battery or
  connector too hot or cold (0x5c, 0x5d), firmware versions (0x56), adapter
  model (0x5e), adapter firmware update (0x5b).
- While the MCU charges it reads the gauge itself, on the shared bus. The
  phone keeps off that bus except after a 0x58.
- The PMIC keeps powering the phone; only its own battery charging is
  turned off for the session (register 0x1042).

## What the module does

`myeos_warp` runs the phone's side from a kernel thread.

**When it starts a session.** All of these must hold:
- `enable` is set;
- a charger is plugged in, and it is a dedicated one, not a computer;
- the battery is between 12.5 and 43.0 °C, at 85 % or less, and below 4.40 V;
- this plug-in has not ended a session already.

It then holds the MCU in reset, gives it the data lines, and lets it start.

**What it answers.**
- **0x52, adapter present:** allowed only if the battery checks pass again.
  The gauge's bus is then locked against everything else on the phone.
- **0x58, gauge window:** the bus is unlocked, the battery is read and
  logged, the PMIC's charging is turned off the first time, and the bus is
  locked again. The answer is "limit" while `limit` is set (the default),
  otherwise "allow".
- **0x56 and 0x5e, firmware and model:** "same version, no update", so no
  firmware is ever written.
- **Anything else:** ends the session.

**When it ends a session.** It ends, and stays ended until the charger is
unplugged, when:
- the MCU reports full, too hot, a bad connection or the adapter gone;
- the battery leaves 12.0 to 43.0 °C or goes above 4.45 V;
- the MCU is silent for 15 seconds;
- no adapter answers within 10 seconds of starting (not a Warp charger);
- a message comes through garbled three times;
- the adapter asks for a firmware update;
- it cannot read the battery or switch the PMIC.

It also ends, without that hold, when the charger is unplugged, `enable` is
cleared, or the module is removed. Ending gives the data lines back to the
PMIC, unlocks the bus and turns the PMIC's charging back on.

**A second safeguard.** A timer, apart from the thread, cuts the MCU off
(data lines to the PMIC, MCU held in reset) if the thread has not tended
the link for 5 seconds.

**What it reports.** `/sys/module/myeos_warp/parameters/state` says what it
is doing or why it stopped, with counts in `sessions` and `messages`. The
kernel log (`dmesg | grep warp`) has every message, and the battery's
temperature, voltage, current and charge at each gauge window.

## What the first tries showed

**First try.** Every session ended within 8 seconds:

- After the adapter's model and id, the PMIC reported the charger gone for
  about half a second. The module took that as an unplug.
- When it went on, the MCU sent 0x58 and, once answered "limit", 0x54
  (adapter gone).
- The charger's dropout also cleared the hold, so a new session began every
  12 seconds.

Nothing above normal current flowed.

**What OnePlus's code showed.** Three things differ from the first version:

- **PMIC input.** At "adapter present" Android sets the input to 1200 mA and
  changes the input's collapse and AICL settings (`op_set_collapse_fet()`:
  0x1381, 0x1384 and 0x1365 bits 1:0 set; 0x1380 collapse response on,
  periodic AICL off).
- **Gauge-window reply.** For the 7 and 7 Pro, Android answers every gauge
  window "allow"; the MCU sets the current itself.
- **Unplug.** Android ends a session on VBUS below 2 V, not on the PMIC's
  "online".

**Second try,** with all three: the session went on for the whole nine
minutes until the module was reloaded, with a gauge window every 6.3 s and
no charger dropout. The PMIC drew nothing from the adapter during it (0 mA
in); the current came over the MCU's path.

**After a session the adapter needs a replug.** After the module was
reloaded the adapter did not answer a new session until it had been
unplugged; the module waits for an unplug of 3 s before trying again.

## On the lock screen

While the phone charges, the lock screen shows a ring under the clock with
the battery level to a tenth of a percent and a bolt:
- **"Warp charging"** while a session runs: the bolt and the words in the
  accent colour, and a bright stretch running round the ring;
- **"Charging"** or **"Charged"** otherwise.

Plugging a charger in while the phone is locked lights the screen to show it.

The tenths come from the gauge's remaining capacity over its full capacity,
the two its own percentage is worked out from. The module reads them every
5 s and in each gauge window, as `soc_tenths`; reading the gauge from the
shell during a session would stall it. The view keeps to the percent the
top bar shows and does not step back while charging. It is a GNOME Shell
extension, `charging@myeos`, in myeos-power; it was checked on an
off-screen copy of the shell, locked, and the owner saw it on the phone's
lock screen during a Warp session on 2 December.

## Trying it

On the phone it is installed by hand: the module in
`/lib/modules/$(uname -r)/extra/`, loaded at start-up by
`/etc/modules-load.d/myeos-warp.conf`, switched on by
`/etc/modprobe.d/myeos-warp.conf` (`tools/warp/myeos-warp.conf`). After
changing it, as root on the phone:

    cd /home/user/kbuild/warp && make KDIR=/home/user/kbuild/linux-7.4-rc1
    rmmod myeos_warp; insmod myeos_warp.ko enable=1
    dmesg -w | grep warp                 # every message and gauge reading

`/home/user/kbuild` (the kernel tree the modules are built against, 2.5 GB)
holds a `.trackerignore`, so GNOME's file indexer leaves it alone; without
it the indexer rechecked its 110,000 files at every start
(`docs/PERFORMANCE.md`, 7 December 2026).

To stop it: unplug, `echo 0 > /sys/module/myeos_warp/parameters/enable`,
or `rmmod myeos_warp`; to keep it off from start-up, delete the
modules-load file. `tools/warp/` has no package yet: the module has to be
rebuilt for each kernel.

## Not known yet

- Why the current stays near 2.7 A rather than the 6 A Warp can give. The
  MCU sets it: Android's own driver for this phone answers every gauge
  window "allow" (or "limit" for a hot skin or a call) and sets no current,
  as this module does. What is left is the MCU's firmware, the adapter
  (its id 0x14 is listed as a 65 W SuperVOOC id in OPPO's later table, for
  a different charger family), the cable and the battery's age (3.38 of
  4.0 Ah: its voltage rises to 4.15 V at 2.7 A, where a CC-CV charger
  holds back). The owner chose on 2 December to leave it at 2.7 A.
- A session to the end: the MCU's "full" message has not been seen yet.
- What the MCU does if the phone stops answering. Both of OnePlus's kernels
  treat taking the data lines away as the way to stop it, as this module
  does.
- Whether the MCU really uses the gauge's bus, or only might. The bus is
  kept quiet either way.

## Not done

- **Pin settings.** OnePlus sets a pull-up on the data line and 16 mA on the
  outputs. Mainline's GPIO chip for the TLMM does not accept pin settings
  (`-ENOTSUPP`). The defaults (pull-down, 2 mA) work: the MCU drives the data
  line, and the edges are 20 ms apart.
- **No device tree.** The module finds its pins by number. The finished
  driver belongs in the kernel tree, with a device tree node for the MCU,
  built on the build machine.
- **The top bar** still shows the ordinary charging icon during Warp.
