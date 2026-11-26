#!/bin/bash
# modinst.sh <module path relative to tree>... : install built modules on the phone
cd /root/nura/linux-sm8150
for m in "$@"; do
  zstd -q -f "$m" -o /tmp/f.zst
  scp -q -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR /tmp/f.zst user@172.16.42.1:/tmp/f.zst
  echo "M=/lib/modules/\$(uname -r)/kernel/$m.zst; cp /tmp/f.zst \$M && echo installed \$M" > /tmp/i.sh
  prun /tmp/i.sh
done
p sync
