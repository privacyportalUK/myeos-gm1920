#!/bin/bash
# Wait for the phone in fastboot, boot a Nura boot image from RAM and wait for SSH.
# usage: reboot-nura.sh [boot image under out/, default boot.img]
IMG=${1:-boot.img}
cd "/c/Users/Privacy Portal/OnePlus 7 Pro 5G GNOME/out" || exit 1
for i in $(seq 1 25); do fastboot devices | grep -q fastboot && break; sleep 8; done
fastboot devices | grep -q fastboot || { echo "phone not in fastboot"; exit 3; }
# A crash can leave fastboot in a state where "boot" fails: always re-enter it.
fastboot reboot bootloader >/dev/null 2>&1; sleep 8
fastboot --set-active=a >/dev/null 2>&1
fastboot boot "$IMG" 2>&1 | tail -1
MSYS_NO_PATHCONV=1 wsl -d Ubuntu-24.04 --exec bash -c 'for i in $(seq 1 40); do p true 2>/dev/null && { echo ssh-up; exit 0; }; sleep 4; done; echo ssh-timeout; exit 1'
