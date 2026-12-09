# Ultrasound proximity: trying the engine from MyeOS Linux

The phone's proximity sensor is ultrasound: a program in the audio DSP
(Elliptic Labs') that plays a tone through the earpiece and listens with a
microphone. MyeOS Android uses it; mainline Linux has no part of it
(`docs/CALLS.md`, "The screen at the ear"). This is the tool for finding out
what it takes. It runs on the phone.

| File | What it is |
|---|---|
| `myeos_elus.c` | A module that lets a root user send commands to the DSP's audio front end (AFE) and read what comes back, without touching the kernel's own driver for it (q6afe): a kprobe on q6afe's handler copies the engine's messages and the results of commands sent from here, and commands go out through the kernel's `apr_send_pkt` with a token q6afe ignores. `/sys/kernel/debug/myeos_elus/send` takes `set PORT MODULE PARAM HEXBYTES` (a set-parameter command, numbers in hex) or `raw OPCODE HEXBYTES`; `log` shows what came back |
| `Makefile` | Builds it out of tree against the kernel tree prepared on the phone: `make KDIR=/home/user/kbuild/linux-7.4-rc1` |

The engine's microphone-side module is `0F010201`; everything is sent to it
as parameter 2 on the microphone's port. With a recording running (the port
is then `4001`, SLIMBUS_0_TX):

```
echo "set 4001 0F010201 2 090000000000000000000000" > /sys/kernel/debug/myeos_elus/send   # its version
echo "set 4001 0F010201 2 01000000000000000000000000000000" > .../send                    # on
echo "set 4001 0F010201 2 00000000000000000000000000000000" > .../send                    # off
cat /sys/kernel/debug/myeos_elus/log
```

An answer of the engine is a line `engine opcode 0ff10204 ...`: the module,
the parameter (12 version, 14 branch, 16 near or far, 17 diagnostics, 3
engine data), the size, the data. Do not leave it loaded: `rmmod myeos_elus`.
