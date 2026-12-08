# IPA changes for the 5G modem's link (stage 5 of docs/5G.md)

Patches for `drivers/net/ipa`, on top of the SM8150 fork's 7.4 branch with
`kernel/patches/0034` applied. That is the source the phone's own driver
is built from; `docs/5G.md` says how that was established and how the
result is built on the phone and run for one boot.

| Patch | What it does | State |
|---|---|---|
| 0001 | Sends the microcontroller a command and waits for its answer; adds the command that passes a mailbox on to a register elsewhere (`REMOTE_IPA_INFO`) | Tried on the phone: the four doorbells of the 5G modem are accepted |
| 0002 | A `uc_test` attribute to try that by hand, and to print memory that is not the kernel's | For experiments only |
| 0003 | The proxy for the 5G modem's link: tells the microcontroller and the main modem of the 5G modem, writes the main modem's rings into the two channels' contexts, starts them, answers the clock votes | Tried on the phone: the link comes up and stays up (`docs/5G.md`, stage 5, fourth step). Data first crossed it on 8 December 2026, with a 5G leg on Three's network ("5G connects") |

| 0004 | Answers the main modem's filter rules (0x23) and link settings (0x27), as Android does, and takes requests of up to 33705 bytes | Tried on the phone: both answered at start-up; 5G did not come of it. Not installed (`docs/5G.md`, thirteenth step) |

They are not in `kernel/patches` because they are not finished: the link
has carried data only in a few short downloads, 0003 reaches into the MHI
core's internals and does not handle the 5G modem going away, and all of it needs device tree
changes that only the test image has (`pcie1-test-image.py --ipa-test
--uc-stream --mhi-region --modem-sid`). 0003 goes with the 5G modem's
driver entry in `../mhi-sdx50m`, and `../imp-test.sh` runs the two
together.
