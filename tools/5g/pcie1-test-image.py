#!/usr/bin/env python3
"""Make a test boot image with the second PCIe controller switched on.

usage: pcie1-test-image.py /boot/boot.img out.img

Takes the phone's own boot image (kernel, initramfs and device tree as built
by mkinitfs) and changes only the device tree: pcie1 and its PHY get
status = "okay", and the PHY gets the same two supplies as the UFS PHY. Start
the result from memory, nothing is flashed:

    sudo systemctl reboot --reboot-argument=bootloader     (on the phone)
    fastboot boot out.img                                   (on the computer)

See docs/5G.md, stage 1.
"""
import struct
import sys

import fdt

src, dst = sys.argv[1], sys.argv[2]
img = bytearray(open(src, "rb").read())
assert img[:8] == b"ANDROID!", "not an Android boot image"
ks, _ka, rs, _ra, ss, _sa, _ta, ps, hv, _os = struct.unpack("<10I", img[8:48])
assert hv == 2, "expected boot image header version 2"
rdo_size = struct.unpack("<I", img[1632:1636])[0]
dtb_size = struct.unpack("<I", img[1648:1652])[0]
page = lambda n: (n + ps - 1) // ps * ps
dtb_off = ps + page(ks) + page(rs) + page(ss) + page(rdo_size)
blob = bytes(img[dtb_off:dtb_off + dtb_size])

root = fdt.parse(blob)
soc = root.get("soc@0")
pcie, phy, ufs_phy = soc.get("pcie@1c08000"), soc.get("phy@1c0e000"), soc.get("phy@1d87000")
pcie.props["status"] = b"okay\0"
phy.props["status"] = b"okay\0"
phy.props["vdda-phy-supply"] = ufs_phy.props["vdda-phy-supply"]
phy.props["vdda-pll-supply"] = ufs_phy.props["vdda-pll-supply"]
root.props["model"] = root.props["model"].rstrip(b"\0") + b" (pcie1 test)\0"
new = fdt.serialize(root, blob)

out = bytearray(img[:dtb_off]) + new
out += b"\0" * (page(len(out)) - len(out))
out[1648:1652] = struct.pack("<I", len(new))
open(dst, "wb").write(out)
print("wrote %s: device tree %d -> %d bytes, kernel and initramfs untouched" % (dst, dtb_size, len(new)))
