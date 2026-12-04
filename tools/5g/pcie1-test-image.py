#!/usr/bin/env python3
"""Make a test boot image with the second PCIe controller switched on.

usage: pcie1-test-image.py [--ipa-test] [--uc-stream] [--mhi-region] [--modem-sid]
                           [--no-pcie-iommu] [--no-link-wait] [--release] /boot/boot.img out.img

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

--mhi-region gives the 5G modem's MHI driver the 16 MB at 0xa3c00000 that
the device tree sets aside, as Android does ("mhi_region"): the region
becomes a pool for one device, and the modem gets a node of its own below
the PCIe root port that points at it. Everything the driver allocates for
the modem then has its real address, inside the window the modem can reach.

--modem-sid gives the 5G modem the IOMMU stream Android's device tree for
this phone gives it, 0x1e7f. The device tree this kernel runs has 0x1e01.

--release makes the image to install (pmaports/main/myeos-5g, docs/5G.md):
no myeos.testboot and the model left as it is. Use it with --uc-stream
--mhi-region --modem-sid and without --ipa-test.

--no-link-wait changes one instruction in the kernel, the only change to it
here. While the kernel starts, it sets the second PCIe controller up and then
waits for a link (100 ms with the reset held, then up to 10 x 90 ms): about
1.1 s every start, since the 5G modem is still off then; x50-up powers it on
later and rescans the bus itself. This kernel (7.4) waits in every case: no
device tree property, interrupt or option skips it, and it does not start
/init until the probe is done, so in three of four starts all of MyeOS's start
waited (docs/MYEOS-ANDROID.md, "How long a switch takes"). The call to
dw_pcie_wait_for_link() in dw_pcie_host_init() becomes "mov w0, #-19", the
-ENODEV it returns today when no device answers ("Device not found"), so the
setup goes on exactly as it does now, 1.1 s sooner. It is the only DesignWare
PCIe controller this phone has switched on. The instruction is found by the
code around it (mov x0, x20; bl; cmn w0, #0x6e; b.ne; mov w24, #-0x6e), which
must appear exactly once in the kernel, or nothing is written: another kernel
build needs checking first. A kernel built with the change in its source can
drop this. The kernel is unpacked and packed again with gzip.

--no-pcie-iommu takes the second PCIe controller out of the IOMMU's care
altogether, as Android has it for the 5G modem: the controller loses its
"iommu-map", and a kernel option lets traffic the IOMMU has no entry for
pass, which this kernel otherwise refuses. Use with --mhi-region.
"""
import gzip
import struct
import sys

import fdt

args = [a for a in sys.argv[1:] if not a.startswith("--")]
ipa_test = "--ipa-test" in sys.argv
uc_stream = "--uc-stream" in sys.argv
mhi_region = "--mhi-region" in sys.argv
no_pcie_iommu = "--no-pcie-iommu" in sys.argv
modem_sid = "--modem-sid" in sys.argv
release = "--release" in sys.argv
no_link_wait = "--no-link-wait" in sys.argv
assert not (release and ipa_test), "--release is for the installed image, --ipa-test only for test boots"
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
if not release:
    root.props["model"] = root.props["model"].rstrip(b"\0") + b" (pcie1 test)\0"
options = b"" if release else b" myeos.testboot"
if uc_stream:
    ipa = soc.get("ipa@1e00000")
    smmu = ipa.props["iommus"][:4]
    assert ipa.props["iommus"] == smmu + struct.pack(">2I", 0x520, 0) + smmu + struct.pack(">2I", 0x521, 0), \
        "the IPA's IOMMU streams are not what this expects"
    ipa.props["iommus"] += smmu + struct.pack(">2I", 0x522, 0)
if mhi_region:
    region = root.get("reserved-memory").get("memory@a3c00000")
    assert region is not None and "no-map" in region.props and "compatible" not in region.props, \
        "the 16 MB at 0xa3c00000 are not as this expects"
    assert region.props["reg"] == struct.pack(">4I", 0, 0xa3c00000, 0, 0x1000000)
    phandle = 1 + max(struct.unpack(">I", n.props["phandle"])[0] for n in root.walk() if "phandle" in n.props)
    region.props["compatible"] = b"shared-dma-pool\0"
    region.props["phandle"] = struct.pack(">I", phandle)
    port = pcie.get("pcie@0")
    assert port is not None and not port.children, "the PCIe root port node is not as this expects"
    modem = fdt.Node("modem@0", port)
    # bus 1, device 0, function 0
    modem.props["reg"] = struct.pack(">5I", 0x10000, 0, 0, 0, 0)
    modem.props["memory-region"] = struct.pack(">I", phandle)
    port.children.append(modem)
if modem_sid:
    # two entries of: first bus/device/function, IOMMU, stream, mask, count
    assert len(pcie.props["iommu-map"]) == 40, "the PCIe controller's iommu-map is not what this expects"
    cells = list(struct.unpack(">10I", pcie.props["iommu-map"]))
    assert cells[0] == 0 and cells[2] == 0x1e00 and cells[5] == 0x100 and cells[7] == 0x1e01, \
        "the PCIe controller's iommu-map is not what this expects"
    cells[7] = 0x1e7f
    pcie.props["iommu-map"] = struct.pack(">10I", *cells)
if no_pcie_iommu:
    assert "iommu-map" in pcie.props, "the PCIe controller has no iommu-map to take away"
    del pcie.props["iommu-map"]
    pcie.props.pop("iommu-map-mask", None)
    options += b" arm-smmu.disable_bypass=0"
if ipa_test:
    options += b" modprobe.blacklist=ipa systemd.mask=rmtfs.service"
cmdline = bytes(img[64:576]).rstrip(b"\0")
assert b"myeos.testboot" not in cmdline, "the source image is a test image"
cmdline += options
assert len(cmdline) < 512, "no room for the kernel options"
img[64:576] = cmdline + b"\0" * (512 - len(cmdline))
new = fdt.serialize(root, blob)


def skip_link_wait(kernel_gz):
    """The kernel with its start-up wait for the PCIe link taken out (--no-link-wait above)."""
    assert kernel_gz[:2] == b"\x1f\x8b", "the kernel is not gzip-compressed"
    k = bytearray(gzip.decompress(kernel_gz))
    before = struct.pack("<I", 0xaa1403e0)                          # mov x0, x20
    after = struct.pack("<3I", 0x3101b81f, 0x54000061, 0x12800db8)  # cmn w0, #0x6e; b.ne; mov w24, #-0x6e
    hits = []
    i = k.find(before)
    while i != -1:
        if i % 4 == 0 and k[i + 8:i + 20] == after and k[i + 7] >> 2 == 0x25:  # a bl between them
            hits.append(i + 4)
        i = k.find(before, i + 1)
    assert len(hits) == 1, ("the PCIe link wait found %d times, not once: another kernel build, or one already "
                            "changed? Nothing written." % len(hits))
    k[hits[0]:hits[0] + 4] = struct.pack("<I", 0x12800240)          # mov w0, #-19 (-ENODEV)
    return gzip.compress(bytes(k), compresslevel=9, mtime=0)


kernel = bytes(img[ps:ps + ks])
if no_link_wait:
    kernel = skip_link_wait(kernel)
# Header page, kernel, then the ramdisk and what follows it as they were, then the device tree
out = bytearray(img[:ps]) + kernel
out += b"\0" * (page(len(out)) - len(out))
out += img[ps + page(ks):dtb_off] + new
out += b"\0" * (page(len(out)) - len(out))
out[8:12] = struct.pack("<I", len(kernel))
out[1648:1652] = struct.pack("<I", len(new))
open(dst, "wb").write(out)
print("wrote %s: device tree %d -> %d bytes, %s%s" % (
    dst, dtb_size, len(new),
    "kernel's PCIe link wait at start-up skipped, initramfs untouched" if no_link_wait else
    "kernel and initramfs untouched",
    ("; IPA driver and main modem held back at boot" if ipa_test else "") +
    ("; IPA microcontroller IOMMU stream added" if uc_stream else "") +
    ("; 16 MB pool for the 5G modem's MHI driver" if mhi_region else "") +
    ("; 5G modem on IOMMU stream 0x1e7f" if modem_sid else "") +
    ("; second PCIe controller not behind the IOMMU" if no_pcie_iommu else "")))
