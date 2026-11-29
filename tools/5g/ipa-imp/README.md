# IPA changes for the 5G modem's link (stage 5 of docs/5G.md)

Patches for `drivers/net/ipa`, on top of the SM8150 fork's 7.4 branch with
`kernel/patches/0034` applied. That is the source the phone's own driver
is built from; `docs/5G.md` says how that was established and how the
result is built on the phone and run for one boot.

| Patch | What it does | State |
|---|---|---|
| 0001 | Sends the microcontroller a command and waits for its answer; adds the command that passes a mailbox on to a register elsewhere (`REMOTE_IPA_INFO`) | Tried on the phone: the four doorbells of the 5G modem are accepted |
| 0002 | A `uc_test` attribute to try that by hand, and to print memory that is not the kernel's | For experiments only |
| 0003 | The proxy for the 5G modem's link: tells the microcontroller and the main modem of the 5G modem, maps the memory the main modem names, writes its rings into the two channels' contexts, starts them, answers the clock votes | Tried on the phone: every step works; the link does not run yet, the phone resets when the 5G modem reads the rings (`docs/5G.md`, stage 5, fourth step) |

They are not in `kernel/patches` because they are not finished: the link
does not run yet, 0003 reaches into the MHI core's internals, and all of it
needs the IPA node to list the microcontroller's IOMMU stream, which only
the test image made with `pcie1-test-image.py --uc-stream` does. 0003 goes
with the 5G modem's driver entry in `../mhi-sdx50m`, and `../imp-test.sh`
runs the two together.
