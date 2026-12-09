# The 5G modem's tools

What the stages of `docs/5G.md` were done with, and the tests for mobile data
and 5G that are still run. Unless a row says otherwise, a tool runs as root
on the phone.

## What is still in use

- **At every start** the phone runs `pmaports/main/myeos-5g` (`x50-up`), not
  anything from here. That package carries copies of five files of this
  folder, and they must stay the same byte for byte: `bhi-read.py`,
  `sahara-server.py`, `sdx50m-power.py`, `ssctl-event.py` and `tlmm.py`.
  Change one here and copy it there, then rebuild the package.
- **The four modules** it loads are built on the phone from `ipa-imp/`,
  `mhi-sdx50m/`, `mhi-bridge/` and `qrtr-bridge/` (`docs/5G.md`, "Building a
  module on the phone"). They are not in the kernel package yet.
- **`boot-a-image.sh`** is the only way the image for `boot_a` is built.
- **The tests** under "Mobile data and 5G" and the log readers under "The
  modems' own logs" are what a new SIM or a new place is checked with.

Everything else is the record of the bring-up: it worked on the day its
stage says, on a test image, and has not been run since.

## Take care

- `tlmm.py` writes the pin controller's registers directly. GPIOs 0-5, 83-84
  and 126-129 belong to TrustZone on this phone: reading or setting one
  resets it. The script refuses them; do not work around that.
- `x50-peek.py` has the 5G modem read the phone's memory. An address the
  modem may not read resets the phone. Read its header first.
- A test boot is never left by an ordinary restart: use `testboot.sh leave`
  (`testboot-guard/` says why).
- Never write `/boot/boot.img` to `boot_a`. `boot-a-image.sh` makes the image
  from it; start the result once from memory before writing it.

## Boot images and test boots

| File | Runs on | What it does |
|---|---|---|
| `boot-a-image.sh BOOT.img OUT.img` | Computer | The image for `boot_a` from the phone's `/boot/boot.img`: the 5G modem's device tree changes, no wait for its PCIe link, and the sound card's link and sound device for the ultrasound proximity sensor. Calls `pcie1-test-image.py`, then `../ultrasound/us-link-image.py` |
| `pcie1-test-image.py` | Computer | Makes a test boot image from the phone's own: the second PCIe controller switched on, and by option the changes each later stage needed (`--ipa-test`, `--uc-stream`, `--mhi-region`, `--modem-sid`, `--no-link-wait`, `--release`) |
| `fdt.py` | (library) | Reads and writes flattened device trees without `dtc`; used by `pcie1-test-image.py` |
| `testboot.sh IMAGE\|leave` | Computer | Starts a test image from memory and waits for the phone; `leave` goes back to the installed system the safe way |
| `testboot-guard/` | Phone | `myeos-testboot-guard` and its unit bring the phone back if the computer cannot reach it on a test boot; `myeos-hard-restart` restarts at once, without the shutdown that once hung on a test boot |

## Stage 1 and 2: power, PCIe, the first loader

| File | What it does |
|---|---|
| `sdx50m-power.py on\|off\|dump` | Powers the 5G modem on or off with its control lines |
| `tlmm.py read\|set` | Reads pins, or sets one's output level, from the pin controller's registers |
| `bhi-read.py` | Read-only look at the modem's MHI and BHI registers: what its boot ROM is doing |
| `bhi-watch.py` | Samples those registers for a while and prints each change with the time |
| `mhi-probe.sh on\|off` | Stage 2: brings the modem onto PCIe and has the kernel's MHI driver send it its first loader |

## Stage 3 and 4: firmware, a driver entry, QRTR, storage

| File | What it does |
|---|---|
| `mhi-bridge/` | A module that hands an MHI channel pair to userspace as a character device, so a script can serve it. Still loaded at every start |
| `sahara-server.py` | Answers the modem's requests for the rest of its firmware over the Sahara channel; also its storage sync and crash dump |
| `sahara-selftest.py` | Checks `sahara-server.py` against a pretend modem, with no hardware. Runs anywhere |
| `sahara-boot.sh on\|efs\|qrtr\|dump\|off` | The whole of stages 3 and 4 by hand: power, loader, firmware, storage sync, QRTR, crash dump |
| `mhi-sdx50m/` | A patch that gives the kernel's MHI PCI driver an entry for this modem, and a Makefile that builds the driver with it. Still loaded at every start |
| `check-module.sh` | Before loading a module built on the phone: its symbols are exported by the running kernel and the named structures are laid out the same |
| `loopback-test.py` | Sends data on the modem's loopback channel and checks that the same comes back |
| `modem-watch.py` | Watches the modem's status lines and MHI registers and prints every change |
| `x50-peek.py ADDRESS` | Has the modem read memory of the phone's and send it back over the loopback channel |
| `qrtr-lookup.py` | Lists the services the kernel's QRTR name service knows, by node |

## Stage 5: joining the two modems

| File | What it does |
|---|---|
| `imp-probe.sh`, `imp-probe/` | First step: a helper module that tells the main modem the 5G modem is ready and records what it asks for, without setting anything up |
| `ipa-imp/` | The patches to the IPA driver: microcontroller commands, the proxy for the 5G modem's link, answers to the main modem's filter rules. Its README has their state. Still loaded at every start |
| `ipa-test.sh start\|status` | Runs a rebuilt IPA driver for one boot, on a test image whose own IPA driver does not load |
| `ipa-uc-test.sh` | Tries the IPA microcontroller's commands by hand |
| `imp-test.sh` | Brings the two modems together on a test image: the rebuilt IPA driver with the proxy, then the 5G modem |
| `ssctl-event.py` | Tells one processor that another has started or stopped (the subsystem control service) |
| `qrtr-bridge/` | A patch to the kernel's QRTR that passes service announcements and messages between the two modems (fourteenth step). Its README has the build. Still loaded at every start |
| `qrtr-trace.sh start\|show\|...` | Watches QRTR packets with the kernel's own tracing, changing nothing |
| `qrtr-trace-decode.py` | Turns that trace into a summary and a list of packets; `qrtr-trace.sh` runs it |
| `qrtr-boot-trace.py` | Records QRTR packets from the first moment of a boot, through a probe on a boot image's command line |
| `rmnet-sniff.py` | Shows the raw frames on the modem data link while some traffic is made |

## Carrier files

| File | What it does |
|---|---|
| `pdc-info.py ID-OR-MBN...` | Asks the main modem about its carrier settings files by id |
| `pdc-load.py MBN [--dry]` | Loads a carrier settings file into the main modem over QMI, in place of `qmicli --pdc-load-config`, which crashes on the phone |
| `endc.py` | Reads the main modem's setting for 5G on top of LTE (EN-DC) |

What the phone runs to keep the 5G file active is `pmaports/main/myeos-modem`.

## The modems' own logs

| File | What it does |
|---|---|
| `diag-direct.py SECONDS [OUT.bin] [--logs CODE,CODE]` | Reads the main modem's diagnostic log over QRTR, doing the phone's side of the diag protocol itself. `--logs 0x156E` adds the modem's log of its SIP messages, the call signalling |
| `diag-send.py` | Sends a running `diag-direct.py` one control message: logs, events or debug messages on or off |
| `diag-direct-boot.service` | A unit for one boot of the main modem's log from start-up |
| `sip-log-boot.service` | A unit for one boot with the modem's SIP messages recorded, for a call that is to be looked at (`docs/CALLS.md`) |
| `sip-log.py CAPTURE.bin [--all]` | The SIP messages in such a capture: each one's first line and the lines that say who is calling, digits printed as "d". `--selftest` |
| `x50-diag.py SECONDS OUT.bin` | Reads the 5G modem's own log from its MHI diag channel |
| `rrc-decode.py` | One line per LTE RRC and NAS message in a capture, with what bears on 5G. Prints no identities. Needs `pycrate`; runs anywhere |
| `f3-decode.py CAPTURE.bin DATABASE.txt` | Decodes a modem's debug messages from a capture with its string database. Runs anywhere |
| `diag-capture.py` | The first try, through `diag-router`. With this modem that never gets past the hello; `diag-direct.py` replaced it |

## Mobile data and 5G

| File | What it does |
|---|---|
| `lte-data-test.sh [COUNT]` | Does mobile data carry traffic, and if not, where does it stop: the operator's DNS, pings, a web page, a TLS handshake, and the modem's and the phone's byte counters |
| `nr-watch.sh [SECS]` | Keeps a little traffic going and watches for a 5G leg: the 5G signal, the modem's bands, QRTR between the two modems |
| `walk-test.sh [SECS]` | The same unplugged, for a walk: records the 5G modem's levels and notes a 5G leg |
| `band-survey.sh BAND...` | Camps on each LTE band in turn and says what its cell says about 5G; puts every band back at the end |
| `voice-watch.py [--ask] [--all] [SECS]` | Prints what the main modem itself says about calls, read from its voice service beside ModemManager: each notice, the calls it lists, and the fields it is made of, with every digit as "d". With `--ask` it also asks the modem for its list of calls, for use while one is up. With `--all` it asks for every kind of notice and, when an incoming call first shows, for that call's own details. It showed that an incoming call over 4G comes without the remote party number that ModemManager insisted on (`docs/CALLS.md`). Changes nothing |
| `leg-watch.py SECS [OUT]` | A line a second while something else makes the traffic: is there a 5G leg, the 4G and 5G levels, the rate in and out, the modem's and the hottest core's temperature |
| `mobile-get.py [--wifi] [--keep] [--max BYTES] [--rate MBIT] URL` | Downloads a web address over mobile data (or Wi-Fi) and says how it ended: complete, closed by the far end, or cut without TLS's closing message. Without `--keep` it asks the server to close at the end, which is what shows Three's proxy cutting a download short |
| `via-mobile.py HOST PORT [LOG]` | One TCP connection out over mobile data, its two ends on standard input and output. As ssh's `ProxyCommand` on the computer it puts an ssh session to a server of ours across the phone's mobile data, so both ends can be watched; port 22 is not touched by an operator's web proxy |
