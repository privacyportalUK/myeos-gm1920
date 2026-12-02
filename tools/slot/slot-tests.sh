#!/bin/sh
# myeos-slot's tests, on sparse copies of the phone's GPTs in /tmp (RAM); /dev is never opened for writing.
# Needs on the phone: /tmp/gpt-save from `sudo gpt-read.py /tmp/gpt-save`, /tmp/gpt-check.py, and
# myeos-slot built in ~/myeos-slot-src (cargo build --release). Run: sh slot-tests.sh
#
# Expected:
#  1  refused (running slot)               5  refused (no boot image in boot_b)
#  2  dry run: no change                   6  boot_b 0x3f, the other boot 0x7a -> 0x3a... see below
#  3  only boot_b: 0x7a -> 0xfa            7  type GUIDs exactly as at the start
#  3b nothing to change                    8  only boot_a back to successful; boot_b 0x7a -> 0x3a remains
#  4  no change from the start             9  refused, GPT regions unchanged
cd /tmp
S="$HOME/myeos-slot-src/target/release/myeos-slot"; C="--config $HOME/myeos-slot-src/slot.conf"
T() { echo; echo "######## $*"; }
fresh() { rm -rf t1; python3 gpt-check.py make gpt-save t1 >/dev/null; }
[ -d t0 ] || python3 gpt-check.py make gpt-save t0 >/dev/null
stamp() { python3 - "$@" <<'PY'
import sys, struct
img, part, magic = sys.argv[1], sys.argv[2], sys.argv[3].encode()
BS = 4096
with open(img, 'r+b') as f:
    f.seek(BS); h = f.read(BS); pe, n, esz = struct.unpack_from('<QII', h, 72)
    f.seek(pe * BS); arr = f.read(n * esz)
    for i in range(n):
        e = arr[i*esz:(i+1)*esz]
        if e[56:128].decode('utf-16-le').rstrip('\0') == part:
            f.seek(struct.unpack_from('<Q', e, 32)[0] * BS); f.write(magic); print('stamped', part, magic.decode()); break
PY
}
gpthash() { python3 - <<'PY'
import glob, hashlib, os
h = hashlib.sha256()
for p in sorted(glob.glob('/tmp/t1/sd?.img')):
    n = os.path.getsize(p) // 4096
    with open(p, 'rb') as f:
        h.update(f.read(6 * 4096)); f.seek((n - 5) * 4096); h.update(f.read(5 * 4096))
print(h.hexdigest())
PY
}
fresh
T "1. unbootable a (the running slot): must be refused";  $S --images t1 $C unbootable a; echo "exit $?"
T "2. unbootable b --dry-run: nothing written";           $S --images t1 $C --dry-run unbootable b; python3 gpt-check.py diff t0 t1
T "3. unbootable b";                                      $S --images t1 $C unbootable b; python3 gpt-check.py diff t0 t1
T "3b. running it again changes nothing";                 $S --images t1 $C unbootable b | tail -1
T "4. bootable b: back to the original";                  $S --images t1 $C bootable b | tail -1; python3 gpt-check.py diff t0 t1
T "5. set-active b with no boot image in boot_b: must be refused"; $S --images t1 $C set-active b; echo "exit $?"
T "6. unbootable b again, then set-active b with a boot image and vbmeta in slot B"
$S --images t1 $C unbootable b | tail -1
stamp t1/sde.img boot_b 'ANDROID!'; stamp t1/sde.img vbmeta_b AVB0
$S --images t1 $C set-active b | grep -E "boot_|written|LUN|type: slot a"; echo "exit $?"; python3 gpt-check.py diff t0 t1 | grep -vE " ab 0x7b -> 0x7f| ab 0x7f -> 0x7b"
$S --images t1 $C --current b status | sed -n '2,8p'
T "7. set-active a: type GUIDs exactly as at the start"
stamp t1/sde.img boot_a 'ANDROID!'; stamp t1/sde.img vbmeta_a AVB0
$S --images t1 $C --current b set-active a | grep -E "boot_|written|LUN"; python3 gpt-check.py diff t0 t1
T "8. successful a"; $S --images t1 $C successful a; python3 gpt-check.py diff t0 t1
T "9. a corrupted backup table: must refuse and write nothing"
fresh; python3 - <<'PY'
f = open('/tmp/t1/sde.img', 'r+b'); f.seek(1048571 * 4096 + 200); b = f.read(1); f.seek(-1, 1); f.write(bytes([b[0] ^ 1])); f.close()
PY
before=$(gpthash); $S --images t1 $C unbootable b; echo "exit $?"; after=$(gpthash)
[ "$before" = "$after" ] && echo "GPT regions unchanged" || echo "GPT REGIONS CHANGED"
rm -rf t1
