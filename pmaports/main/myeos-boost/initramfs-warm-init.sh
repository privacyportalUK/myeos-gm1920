#!/bin/sh
# MyeOS (myeos-boost), an initramfs hook run once the root filesystem is mounted, just before the switch
# to it: starts reading the files systemd itself needs first (its program and libraries, then every unit
# file) into memory, beside the switch. systemd reads them one at a time as it starts, and waited for the
# disk at each: 0.37 s of its first second (7 December 2026). The list is /var/lib/myeos-warm/init.list on
# the root filesystem, one path a line without the leading slash, written by myeos-warm-init-list; without
# it this does nothing. The reader is not a shell, so it outlives the initramfs's last clean-up.
[ -r /sysroot/var/lib/myeos-warm/init.list ] || exit 0
cd /sysroot || exit 0
xargs cat < var/lib/myeos-warm/init.list > /dev/null 2>&1 &
exit 0
