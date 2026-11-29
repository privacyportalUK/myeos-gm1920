#!/usr/bin/env python3
"""Make a test boot image with the second PCIe controller switched on.

usage: pcie1-test-image.py [--ipa-test] [--uc-stream] /boot/boot.img out.img

Takes the phone's own boot image (kernel, initramfs and device tree as built
by mkinitfs) and changes only the device tree: pcie1 and its PHY get
status = "okay", and the PHY gets the same two supplies as the UFS PHY. Start
the result from memory, nothing is flashed:

    sudo systemctl reboot --reboot-argument=bootloader     (on the phone)
    fastboot boot out.img                                   (on the computer)

Every image made here also carries the kernel option myeos.testboot. With
testboot-guard installed on the phone, that makes a test boot the computer
cannot reach over USB restart by itself into the installed system.

See docs/5G.md, stage 1.

--ipa-test makes an image for trying a rebuilt IPA driver (stage 5). The IPA
has to be up before the main modem starts, so a rebuilt driver cannot simply
replace the running one. This image therefore starts with neither: two
kernel options keep the phone's own IPA driver from loading by itself and
keep the service that starts the main modem (rmtfs) from running. ipa-test.sh
then loads the rebuilt driver and starts the modem.

--uc-stream gives the IPA's microcontroller its IOMMU stream (0x522), which
the device tree leaves out.
"""
import struct
import sys

import fdt

args = [a for a in sys.argv[1:] if not a.startswith("--")]
ipa_test = "--ipa-test" in sys.argv
uc_stream = "--uc-stream" in sys.argv
src, dst = args[0], args[1]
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
options = b" myeos.testboot"
if uc_stream:
    ipa = soc.get("ipa@1e00000")
    smmu = ipa.props["iommus"][:4]
    assert ipa.props["iommus"] == smmu + struct.pack(">2I", 0x520, 0) + smmu + struct.pack(">2I", 0x521, 0), \
        "the IPA's IOMMU streams are not what this expects"
    ipa.props["iommus"] += smmu + struct.pack(">2I", 0x522, 0)
if ipa_test:
    options += b" modprobe.blacklist=ipa systemd.mask=rmtfs.service"
cmdline = bytes(img[64:576]).rstrip(b"\0") + options
assert len(cmdline) < 512, "no room for the kernel options"
img[64:576] = cmdline + b"\0" * (512 - len(cmdline))
new = fdt.serialize(root, blob)

out = bytearray(img[:dtb_off]) + new
out += b"\0" * (page(len(out)) - len(out))
out[1648:1652] = struct.pack("<I", len(new))
open(dst, "wb").write(out)
print("wrote %s: device tree %d -> %d bytes, kernel and initramfs untouched%s" % (
    dst, dtb_size, len(new), ("; IPA driver and main modem held back at boot" if ipa_test else "") +
    ("; IPA microcontroller IOMMU stream added" if uc_stream else "")))
