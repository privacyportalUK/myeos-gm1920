# myeos-power

The flat-battery charge hold and Low Power Mode. What they do, why, and the
measurements are in [docs/POWER.md](../../../docs/POWER.md).

## Tests

Both run anywhere and touch nothing:

    sh test-charge-hold.sh              # 14 scenarios against a pretend battery
    ./low-power-session --selftest      # 21 checks of the decision logic

Run the first with the shell the initramfs uses (`busybox ash`, which is `sh`
on the phone).

## Seeing the charge hold on a charged phone

Create `/etc/myeos/charge-hold.test`:

    FAKE_CAPACITY=2
    TEST_SECONDS=75

then `mkinitfs`, write `/boot/boot.img` to `boot_a` and restart. The phone
holds for 75 seconds as if it were at 2 % and logs the charge current every
ten seconds (`dmesg | grep myeos-charge-hold`). Delete the file, run
`mkinitfs` and write the image again afterwards: while the file is in the
initramfs, every boot waits.
