# IPA changes for the 5G modem's link (stage 5 of docs/5G.md)

Patches for `drivers/net/ipa`, on top of the SM8150 fork's 7.4 branch with
`kernel/patches/0034` applied. That is the source the phone's own driver
is built from; `docs/5G.md` says how that was established and how the
result is built on the phone and run for one boot.

| Patch | What it does | State |
|---|---|---|
| 0001 | Sends the microcontroller a command and waits for its answer; adds the command that passes a mailbox on to a register elsewhere (`REMOTE_IPA_INFO`) | Tried on the phone: the four doorbells of the 5G modem are accepted |
| 0002 | A `uc_test` attribute to try that by hand | For experiments only |

They are not in `kernel/patches` because they are not finished: nothing
calls the new command yet except the test attribute, and it needs the IPA
node to list the microcontroller's IOMMU stream, which only the test image
made with `pcie1-test-image.py --uc-stream` does.
