# The ultrasound proximity sensor in MyeOS Linux

The phone's proximity sensor is ultrasound: a program in the audio DSP
(Elliptic Labs') plays a tone of 21 to 23 kHz through the earpiece, listens
with the top microphone and says near or far. MyeOS Android uses it;
mainline Linux has no part of it. `docs/CALLS.md`, "The screen at the ear",
has how it was found and what it needs. These are the parts that MyeOS
Linux adds.

| File | What it is |
|---|---|
| `us-link-image.py` | Adds to a boot image's device tree what the engine needs from the sound card: the link "SLIM Capture 2" (the codec's AIF2_CAP into the DSP's port SLIMBUS_2_TX, the only port the engine starts with) and a sound device to open it with, "MultiMedia3". Without `--release` it makes a test image to start with `fastboot boot`. `tools/5g/boot-a-image.sh` runs it, so every image built for `boot_a` has both |
| `myeos_us.c` | The module. `/dev/myeos-ultrasound`: write `on` (before the port starts) and `off`, read `near` or `far`. It sends the engine's commands to the DSP's audio front end beside the kernel's own driver for it (q6afe), and reads the engine's messages with a kprobe on that driver's handler |
| `myeos_elus.c` | The tool the above was found with: sends any command to the audio front end and keeps what comes back. `/sys/kernel/debug/myeos_elus/send` takes `set PORT MODULE PARAM HEXBYTES` (a set-parameter command, numbers in hex) or `raw OPCODE HEXBYTES`; `log` shows the answers. Not for leaving loaded |
| `Makefile` | Builds both modules out of tree against the kernel tree prepared on the phone: `make KDIR=/home/user/kbuild/linux-7.4-rc1` |

`ear-watch` in `pmaports/main/myeos-call-audio` is what uses the sensor: it
routes the top microphone to the link, writes `on`, opens MultiMedia3 and
reads the answers, while a call is up. The package's udev rules load the
module when the sound card appears and give the person at the phone its
device.

## Installing the module

Until the kernel is a package of this repository, by hand:

```
make KDIR=/home/user/kbuild/linux-7.4-rc1
sudo install -Dm644 myeos_us.ko -t /lib/modules/$(uname -r)/extra/
sudo depmod
```

It is not put in `/etc/modules-load.d`. Loaded at start-up it brings the
kernel's driver for the audio front end (q6afe) in before the audio DSP is
ready, and the DSP then hangs: no sound card, and a shutdown that waits
eight minutes for it. `myeos-call-audio`'s udev rule loads the module when
the sound card appears.

## Trying the engine by hand

With `myeos_elus` loaded and a recording running on MultiMedia3 from
SLIMBUS_2_TX. The order matters: the engine starts when its port starts,
and only if it is on by then.

```
echo "set 4005 0F010201 2 05000000b502000000000000" > /sys/kernel/debug/myeos_elus/send          # mode 693, the earpiece's
echo "set 4005 0F010201 2 01000000000000000000000000000000" > /sys/kernel/debug/myeos_elus/send  # on
echo "raw 000100cf 01800100" > /sys/kernel/debug/myeos_elus/send                                 # its output pseudo-port
# now start the recording; then
cat /sys/kernel/debug/myeos_elus/log
```

A line `engine opcode 0ff10204 ...` is a message of the engine: the module
(`0102010f`), the parameter (3 engine data, 12 version, 14 branch, 16 near
or far, 17 diagnostics), the size, the data. In a near-or-far message the
first data byte is 0 for near.
