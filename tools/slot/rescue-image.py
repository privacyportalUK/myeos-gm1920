#!/usr/bin/env python3
"""rescue-image.py BOOT_A.IMG RESCUE.IMG

Copies a MyeOS boot_a image (as tools/5g/boot-a-image.sh writes it) with androidboot.mode=recovery added to
the command line in its header. Started from memory with `fastboot boot RESCUE.IMG`, it opens MyeOS's
rescue shell whatever the bootloader's own mode: the way in from the bootloader when MyeOS does not start.
Nothing on the phone is written. `rescue.sh enter BOOT_A.IMG` does both steps.
"""
import sys

WORD = b'androidboot.mode=recovery'


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    b = bytearray(open(sys.argv[1], 'rb').read())
    if b[:8] != b'ANDROID!':
        sys.exit('not an Android boot image')
    cmd = bytes(b[64:576]).split(b'\0', 1)[0]      # the header's 512-byte command line
    if WORD not in cmd.split():
        cmd += b' ' + WORD
    if len(cmd) >= 512:
        sys.exit('no room in the image\'s command line')
    b[64:576] = cmd + b'\0' * (512 - len(cmd))
    open(sys.argv[2], 'wb').write(b)


if __name__ == '__main__':
    main()
