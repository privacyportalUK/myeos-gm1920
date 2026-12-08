# The slot tool's tests, the Android installer, the rescue shell

`myeos-slot` itself is `pmaports/main/myeos-slot` (one Rust source for both
systems). This folder has what proves it on copies before it touches the
phone, the installer for MyeOS Android, and the rescue shell driven from the
computer. The reasoning is in `docs/MYEOS-ANDROID.md`: "The slot tool,
`myeos-slot`", "The userdata split", "Installing MyeOS Android".

## Tests on copies of the partition tables

None of these writes the phone's disks: the tables are saved, made into
sparse images in RAM, and `myeos-slot` works on the images.

| File | Runs on | What it does |
|---|---|---|
| `gpt-read.py [SAVE-DIR]` | Phone, as root | Read-only: prints every LUN's partition table (both copies), checks the CRCs, lists the A/B pairs, and can save the raw tables |
| `gpt-check.py make\|check\|diff ...` | Phone | A check that shares no code with `myeos-slot`: builds sparse images from saved tables, validates both copies of each, and lists every field that changed between two sets |
| `slot-tests.sh` | Phone | `myeos-slot`'s tests on those images: each change is made, then checked by `gpt-check.py` |
| `output-tests.py NEW_BIN CONF [OLD_BIN]` | Phone | A slot change must finish whatever happens to its output: with nobody reading it, and with the reader leaving part way (the fault fixed on 7 December 2026, `docs/FAULTS.md`) |
| `split-tests.sh MYEOS_SLOT_BINARY` | Phone, as root | Tests for `myeos-slot split-userdata` on copies |
| `split-check.py` | Phone | The independent check for the split: parses the tables before and after and lists every difference |
| `split-rescue.sh check\|shrink\|write` | Phone, in the rescue shell | The userdata split as it was run for real, where the root filesystem is not mounted. Done once, on 3 December 2026; kept as the record |

## Installing MyeOS Android

| File | Runs on | What it does |
|---|---|---|
| `install-android.sh DIR [--update] [--write]` | Phone, as root | Installs or updates MyeOS Android on slot B from MyeOS Linux. Without `--write` it only checks and prints its plan. It stops unless MyeOS runs on slot A, every image matches its checksum and fits its partition; it never changes what slot A starts with |

## The rescue shell

MyeOS's rescue shell is the initramfs's shell, open before anything is
mounted. It is entered by a restart in recovery mode, with no key to hold.

| File | Runs on | What it does |
|---|---|---|
| `rescue.sh enter [BOOT_A.IMG]` | Computer | Restarts the phone into the rescue shell and waits for it. From the bootloader, for when MyeOS does not start, give a copy of the `boot_a` image: it is started from memory and nothing on the phone is written |
| `rescue.sh run 'COMMAND'` | Computer | Runs one command there and prints its output |
| `rescue.sh linux` | Computer | Leaves the shell: the start goes on into MyeOS |
| `rescue.sh status` | Computer | Says where the phone is: MyeOS, the rescue shell, the bootloader, or not reachable |
| `rescue-image.py BOOT_A.IMG RESCUE.IMG` | Computer | Copies a `boot_a` image with the recovery request added to its command line; `enter` uses it |
| `rescue-run.py` | Computer | One command over the shell's telnet server on the USB network; `run` uses it |
| `rescue-serial.py` | Computer | The same over the serial port the shell shows beside its network, for when the network does not come up |

**Do not enter the rescue shell while the Mac's screen is locked.** macOS
then sets up the shell's serial port but not its network, and unlocking
afterwards does not bring the network back: only `rescue-serial.py` reaches
the phone until it restarts. An ordinary MyeOS restart is not affected.
