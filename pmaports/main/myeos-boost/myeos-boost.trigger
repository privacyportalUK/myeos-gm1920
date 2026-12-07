#!/bin/sh
/usr/libexec/myeos/myeos-udev-systemd-rules
# the files the initramfs reads ahead for systemd: its unit files may have changed
/usr/libexec/myeos/myeos-warm-init-list || true
exit 0
