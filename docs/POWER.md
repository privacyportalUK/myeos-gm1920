# Power: the charge hold and Low Power Mode

Suspend is disabled on this phone (see STATUS.md), so it drains whenever it is
on, and a computer's USB port (500 mA) supplies less than the running system
can use. Two things in `pmaports/main/myeos-power` deal with that.

## What went wrong on 28 November 2026

The phone restarted about every 50 seconds and could not be used. It was not a
crash:

1. The battery had run down to 1 % and the phone was on a 500 mA port.
2. Starting up draws more than that, so the battery was discharging.
3. UPower takes its critical action at 2 % or below while discharging: after
   20 seconds it asks for a power-off. The journal of every one of those boots
   has `poweroff requested from client ('upowerd')` 33 seconds in.
4. With the cable connected the phone switches itself on again.

The filesystem was intact throughout; the shutdowns were clean.

## Charge hold

`20-myeos-charge-hold.sh` is an initramfs hook. It runs about 1.3 seconds
into boot (2.8 s before 6 December 2026, when the initramfs still waited for
udev and for the boot animation first), before the root filesystem is
mounted. The animation is then still on its way up: before the hook shows a
message, it waits until the initramfs's own "Loading" has reached the screen,
so that its message stays.

| Battery | Charger | What happens |
|---|---|---|
| Above 3 % | either | Starts normally. The hook adds no measurable delay |
| 3 % or below | connected | Waits, showing `Charging N%` and `MyeOS starts at 5%` under the logo, until 5 % |
| 3 % | none | Starts normally |
| 2 % or below | none | Shows `Battery empty`, `Connect a charger`; powers off after 15 seconds |

Holding the power button or a volume button for a second ends the wait. If the
battery is still losing charge after two minutes of waiting, the screen adds
that the charger is too weak. If there is no fuel gauge, or its value cannot be
read, the phone starts normally.

Measured on the phone, on a 500 mA port, with the boot animation running: the
battery gains about 300 mA while holding (seven readings between 294 and
335 mA). From 2 % to 5 % is then about 20 minutes on such a port; on a wall
charger (about 1.9 A measured) it is a few minutes.

The hold does not change what UPower does at 2 %. A phone used heavily on a
weak port still powers off there, comes back on, and then waits at the hold
screen until it has charged, instead of looping.

## Low Power Mode

Low Power Mode is the `power-saver` power profile. The **Power Saver** switch
in quick settings turns it on and off; `tuned` applies the system half, and
`low-power-session` (a user service) applies the session half and decides when
to switch by itself. The model is the iPhone's.

**When it switches by itself**

- On when the battery, while draining, falls to 20 %. If you switch it off
  after that, on once more at 10 %. A notification says so and has a
  *Turn Off* button.
- Off when the battery charges past 80 %.
- Switching it on yourself above 80 % is respected.

**What it changes** (each is put back when the mode ends, unless you changed
that setting yourself meanwhile)

| | Normal | Low Power Mode |
|---|---|---|
| Big cores (3) | up to 2.42 GHz | up to 1.61 GHz |
| Prime core | up to 2.84 GHz | up to 1.61 GHz |
| Small cores (4) | up to 1.79 GHz | unchanged |
| GPU | up to 585 MHz | up to 427 MHz |
| CPU floor for the session (see PERFORMANCE.md) | 30 % | none |
| Screen brightness | as set | 70 % of that |
| Blank and lock | as set (5 minutes by default) | 30 seconds, unless you chose a time with the Auto-lock tile (below) |
| Interface animations | on | off |

The numbers are in `/etc/myeos/low-power.conf`.

**Measured** (battery current with the phone on a 500 mA port, so the port's
contribution is the same in both columns)

| | Normal | Low Power Mode |
|---|---|---|
| All eight cores busy, 14 s average | -1395 and -1259 mA (two runs) | -541 mA |
| Work done in 20 s by that load | 1628 and 1542 million loops | 1153 million |
| Idle at the login screen, 15 s average | +151 mA | +209 mA (within the noise) |

Under full load the phone draws roughly 800 mA less and does about 27 % less
work. Idle, the system half makes no measurable difference; there the saving
comes from the dimmer screen and the 30-second blanking, which have not been
measured.

**Not the same as an iPhone**

- The refresh rate stays at 90 Hz. The panel driver offers one mode, chosen by
  a module parameter at boot; switching at run time needs a kernel change.
- Nothing pauses background work in apps or in the Android container.
- GNOME's own "power saver below 20 %" is turned off (a gschema override),
  because it lets go of the profile the moment a charger is connected and
  would fight the 80 % rule.

**Not yet seen happening**: the automatic switch at 20 % and at 80 % on a real
discharge and charge. The decision logic has 22 tests, a service of the
session was confirmed able to switch the profile, and the notification was
sent once as a test.

## Auto-lock (screen timeout)

The **Auto-lock** tile in quick settings sets how long the screen stays on
before it turns off and locks: 30 seconds, 1, 2, 5, 10 or 30 minutes, or never
(the screen stays on until the power button is pressed; the tile is lit then,
as it costs battery). Tapping the tile opens the list. It is a GNOME Shell
extension, `screen-timeout@myeos`, in myeos-power, switched on by its gschema
override.

It sets the same thing as *Blank Screen Delay* in Settings (`idle-delay`), so
each shows the other's choice; Settings stops at 15 minutes. Locking follows
the screen going off, as before.

A time chosen with the tile is yours, also in Low Power Mode: the tile writes
`~/.config/myeos/screen-timeout`, and while that file exists Low Power Mode
leaves the timeout alone instead of shortening it to 30 seconds. Delete the
file to let Low Power Mode shorten it again.

Added on 2 December, after the owner found no way to change the timeout: the
battery was at 6 %, Low Power Mode was on, and the screen locked after 30
seconds. Checked off-screen (choosing a time sets it, Settings' changes show
on the tile, the file is written) and installed on the phone; not yet used by
the owner.

## Charging on the lock screen

While the phone charges, the lock screen shows a ring under the clock with
the level to a tenth of a percent, and "Warp charging" during Warp; a
charger plugged in while locked lights the screen. It is the
`charging@myeos` extension in myeos-power; how it works is in
`docs/WARP.md`, "On the lock screen". Without the Warp module it shows
whole percents.

## Installing by hand

The package has not been built. The files are on the phone at the paths in the
APKBUILD. After changing the hook:

    mkinitfs

`mkinitfs` builds `/boot/boot.img` but does not write it to the partition.
Do not write `/boot/boot.img` to `boot_a` as it is: since 2 December 2026
`boot_a` also carries the 5G modem's device tree changes (and since 4
December a kernel without its PCIe link wait), which `/boot/boot.img` does
not have. Build `boot_a`'s image from it with `tools/5g/boot-a-image.sh` as
in `docs/MYEOS-ANDROID.md`, "How long a switch takes". The boot image from before the hook was kept on the
phone as `/var/lib/boot_a-before-charge-hold.img` (on the Mac since 7 December, see
`tools/boot/README.md`, "Where the boot images from before are"); it is older than the 5G
work, so it has neither.

## Getting in when the phone will not stay up

Hold Volume Up while it starts: the initramfs stops in its rescue shell, which
gives a root shell over USB (`telnet 172.16.42.1`) with no password and draws
little enough for the battery to charge. Since 6 December 2026 MyeOS's
`linux` in that shell goes on into MyeOS (see docs/MYEOS-ANDROID.md, the
rescue shell); postmarketOS's own `pmos_continue_boot` there could wait for
ever (its USB serial port is removed while still open). `reboot -f` restarts. The root filesystem is partition 2 of the image on
`userdata` (byte offset 511705088), not `system_a`, which is empty.
