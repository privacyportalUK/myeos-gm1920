#!/bin/sh
# MyeOS (myeos-boost), an initramfs hook run once the root filesystem is mounted, just before the switch
# to it: starts reading into memory, beside the switch, the files systemd itself needs first (its program
# and libraries, then every unit file) and then what the services and the session open on the way to the
# shell. systemd reads its files one at a time as it starts and waited for the disk at each (0.37 s of
# its first second, 7 December 2026), and each service it starts waited for its own code.
#
# The reader is the root filesystem's own myeos-warm, run inside it (`myeos-warm early`: the lists are in
# /var/lib/myeos-warm); it is not a shell, so it outlives the initramfs's last clean-up. Without it, the
# first list is read here.
if [ -x /sysroot/usr/libexec/myeos/myeos-warm ]; then
	chroot /sysroot /usr/libexec/myeos/myeos-warm early > /dev/null 2>&1 &
elif [ -r /sysroot/var/lib/myeos-warm/init.list ]; then
	cd /sysroot || exit 0
	xargs cat < var/lib/myeos-warm/init.list > /dev/null 2>&1 &
fi
exit 0
