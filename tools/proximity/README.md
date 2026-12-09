# Proximity: what was looked at

The phone has no proximity sensor that Linux can read; `docs/CALLS.md`,
"The screen at the ear", says what was found and what the call screen does
instead (`ear-watch`, in `pmaports/main/myeos-call-audio`). These are the
tools that finding was made with. They run on the phone.

| File | What it is |
|---|---|
| `ssc-watch.py` | Talks to the sensor hub directly (QMI over QRTR, as an ordinary user): lists its sensors with their attributes, and prints what the chosen ones report. `--poll` asks the proximity sensor afresh every second, which is the only way to get more than its first answer; `--stream HZ` reads the steady ones (gravity, accelerometer, light). `--selftest` checks its own encoding and decoding (13 cases, run by `tools/check.py`) |
| `myeos_ir.c` | A module that switches on the supply of the infrared light the way Android's kernel does (PM8150L's LDO9, 2.96 V, 20 mA), and off again when it is removed. With it loaded the proximity reading stayed what it was |
| `Makefile` | Builds the module out of tree against the kernel tree prepared on the phone: `make KDIR=/home/user/kbuild/linux-7.4-rc1` |

```
python3 ssc-watch.py                      # the sensors the hub has
python3 ssc-watch.py --types proximity --poll --secs 30
python3 ssc-watch.py --types gravity,ambient_light --stream 5 --secs 10
```
