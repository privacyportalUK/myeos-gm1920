# Helpers from the first bring-up

The scripts the port was first brought up with, in late November 2026, on
the Windows build machine (WSL for the kernel, Git Bash for fastboot and
adb). They are kept as a record of how that was done and are not maintained:
they carry that machine's own paths (the kernel tree in `/root/nura`, the
output folder on its Windows drive) and two commands it had on its PATH, `p`
and `prun`, which are `phone-ssh.sh` and `phone-run.sh`. On another machine
they need those paths changed first.

For the same jobs today, see the index in `../README.md`: test images are
made with `../5g/pcie1-test-image.py` and started with `../5g/testboot.sh`,
and modules are built on the phone (`docs/5G.md`, "Building a module on the
phone").

| File | Ran on | What it did |
|---|---|---|
| `phone-ssh.sh` | WSL | `p`: one command on the phone over SSH on the USB link |
| `phone-run.sh` | WSL | `prun`: copies a local script to the phone and runs it there as root |
| `mkb.sh NAME [SNIPPET.dtsi]` | WSL | Builds a test device tree (the phone's, with an optional snippet appended) and a boot image around it with a verbose command line and the initramfs debug shell |
| `reboot-nura.sh [IMAGE]` | Git Bash | Waits for the phone in fastboot, starts a boot image from memory and waits for SSH |
| `modinst.sh MODULE...` | WSL | Compresses built kernel modules and installs them over the phone's own |
| `modcycle.sh MODULE [IMAGE]` | WSL | Rebuilds one module's folder, installs it and restarts the phone into the bootloader |
| `pull-journal.sh NAME` | Git Bash | From Android on slot B: mounts the Linux root filesystem read-only, copies its journal out and decodes it into a text file |
| `dtq.py DTB path\|phandle\|find ...` | anywhere (needs `libfdt`) | Looks nodes up in Android's device tree by path, phandle or name, with phandle references shown as paths, to read off supplies and GPIOs |
| `memcheck.py DOWNSTREAM.dtb MAINLINE.dtb` | anywhere (needs `libfdt`) | Lists memory Android's device tree reserves that a mainline one leaves to Linux |
