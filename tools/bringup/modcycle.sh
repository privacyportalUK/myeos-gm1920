#!/bin/bash
# modcycle.sh <module path under kbuild, e.g. drivers/misc/fastrpc.ko> [bootimg]
# Rebuild one module dir, install it on the phone, reboot to fastboot.
set -u
MOD=$1
DIR=$(dirname "$MOD")
cd /root/nura/linux-sm8150
make O=/root/nura/kbuild ARCH=arm64 LLVM=1 M="$DIR" modules 2>&1 | grep -E "error|Error" -A6 && exit 1
zstd -q -f "/root/nura/linux-sm8150/$MOD" -o /tmp/f.zst
scp -q -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR /tmp/f.zst user@172.16.42.1:/tmp/ || exit 1
p "M=/lib/modules/\$(uname -r)/kernel/$MOD.zst; sudo cp /tmp/f.zst \$M && sync && echo installed \$M" || exit 1
timeout 20 p "sudo reboot bootloader"
exit 0
