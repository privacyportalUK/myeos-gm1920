#!/usr/bin/env python3
"""Give the sound card the capture link the ultrasound proximity engine listens on.

usage: us-link-image.py [--release] boot_a.img out.img

The engine in the audio DSP only starts with the DSP's port SLIMBUS_2_TX, and
needs a microphone's sound on it (docs/CALLS.md, "The screen at the ear").
The device tree MyeOS Linux runs has one capture link from the codec, on
SLIMBUS_0_TX ("SLIM Capture 1": the codec's AIF1_CAP). This adds

  - a second, "SLIM Capture 2": the codec's AIF2_CAP into SLIMBUS_2_TX, with
    the same platform as the first;
  - a sound device to open it with, "MultiMedia3", for recording only,
    after the three there are, so that those keep their numbers. PulseAudio
    has MultiMedia1 and 2, and a recording on either while it plays or
    records there breaks both. It is added in two places: as a link of the
    sound card, and in the list of front ends the kernel's driver offers
    (q6asm-dais, which registers only the ones the device tree names).

Nothing else in the image changes: kernel and initramfs are copied as they
are.

Takes the image that is on boot_a (read it from the phone: it is not
/boot/boot.img, see tools/5g/boot-a-image.sh). Without --release the result
is a test image: it carries the kernel option myeos.testboot (a test boot
the computer cannot reach restarts into the installed system) and says so in
its model. Start it from memory first, nothing is written:

    sudo systemctl reboot --reboot-argument=bootloader     (on the phone)
    fastboot boot out.img                                   (on the computer)

With --release it makes the image to write to boot_a once the test image
has been seen to work.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "5g"))
import fdt

SLIMBUS_0_TX, SLIMBUS_2_TX = 3, 7      # include/dt-bindings/sound/qcom,q6afe.h
AIF1_CAP, AIF2_CAP = 1, 3              # the codec's DAIs, sound/soc/codecs/wcd934x.c
MULTIMEDIA2, MULTIMEDIA3 = 1, 2        # include/dt-bindings/sound/qcom,q6asm.h
Q6ASM_DAI_TX = 1                       # the same: recording only

args = [a for a in sys.argv[1:] if not a.startswith("--")]
release = "--release" in sys.argv
if len(args) != 2:
    sys.exit(__doc__)
src, dst = args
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
sound = root.get("sound")
assert sound is not None, "no sound card in the device tree"
assert sound.get("slimcap2-dai-link") is None, "the image has the second capture link already"
first = sound.get("slimcap-dai-link")
assert first is not None and first.props["link-name"] == b"SLIM Capture 1\0", "the first capture link is not as this expects"
cpu, codec, platform = first.get("cpu"), first.get("codec"), first.get("platform")
assert cpu and codec and platform, "the first capture link is not as this expects"
afe, port = struct.unpack(">2I", cpu.props["sound-dai"])
wcd, dai = struct.unpack(">2I", codec.props["sound-dai"])
assert port == SLIMBUS_0_TX and dai == AIF1_CAP, "the first capture link is not SLIMBUS_0_TX from AIF1_CAP"

second = fdt.Node("slimcap2-dai-link", sound)
second.props["link-name"] = b"SLIM Capture 2\0"
for name, value in (("cpu", struct.pack(">2I", afe, SLIMBUS_2_TX)),
                    ("platform", platform.props["sound-dai"]),
                    ("codec", struct.pack(">2I", wcd, AIF2_CAP))):
    child = fdt.Node(name, second)
    child.props["sound-dai"] = value
    second.children.append(child)
sound.children.insert(sound.children.index(first) + 1, second)

mm2 = sound.get("mm2-dai-link")
assert sound.get("mm3-dai-link") is None, "the image has MultiMedia3 already"
assert mm2 is not None and mm2.props["link-name"] == b"MultiMedia2\0" and not mm2.get("codec"), \
    "MultiMedia2 is not as this expects"
asm, fe = struct.unpack(">2I", mm2.get("cpu").props["sound-dai"])
assert fe == MULTIMEDIA2, "MultiMedia2 is not the second front end"
dais = [n for n in root.walk() if n.props.get("phandle") == struct.pack(">I", asm)]
assert len(dais) == 1 and dais[0].props.get("compatible") == b"qcom,q6asm-dais\0", "the front ends' node is not as this expects"
dais = dais[0]
assert [(c.name, c.props.get("reg")) for c in dais.children] == \
    [("dai@0", struct.pack(">I", 0)), ("dai@1", struct.pack(">I", 1))], "the front ends listed are not MultiMedia1 and 2"
dai = fdt.Node("dai@%d" % MULTIMEDIA3, dais)
dai.props["reg"] = struct.pack(">I", MULTIMEDIA3)
dai.props["direction"] = struct.pack(">I", Q6ASM_DAI_TX)
dais.children.append(dai)
mm3 = fdt.Node("mm3-dai-link", sound)
mm3.props["link-name"] = b"MultiMedia3\0"
mm3_cpu = fdt.Node("cpu", mm3)
mm3_cpu.props["sound-dai"] = struct.pack(">2I", asm, MULTIMEDIA3)
mm3.children.append(mm3_cpu)
sound.children.append(mm3)       # last: the devices before it keep their numbers

cmdline = bytes(img[64:576]).rstrip(b"\0")
assert b"myeos.testboot" not in cmdline, "the source image is a test image"
if not release:
    root.props["model"] = root.props["model"].rstrip(b"\0") + b" (ultrasound link test)\0"
    cmdline += b" myeos.testboot"
    assert len(cmdline) < 512, "no room for the kernel option"
    img[64:576] = cmdline + b"\0" * (512 - len(cmdline))
new = fdt.serialize(root, blob)

# Everything before the device tree as it was, then the new device tree
out = bytearray(img[:dtb_off]) + new
out += b"\0" * (page(len(out)) - len(out))
out[1648:1652] = struct.pack("<I", len(new))
open(dst, "wb").write(out)

# read it back: the link is there and nothing else moved
check = fdt.parse(bytes(out[dtb_off:dtb_off + len(new)]))
link = check.get("sound/slimcap2-dai-link")
assert link is not None and struct.unpack(">2I", link.get("cpu").props["sound-dai"]) == (afe, SLIMBUS_2_TX)
assert struct.unpack(">2I", link.get("codec").props["sound-dai"]) == (wcd, AIF2_CAP)
assert struct.unpack(">2I", check.get("sound/mm3-dai-link/cpu").props["sound-dai"]) == (asm, MULTIMEDIA3)
assert check.get("sound").children[-1].name == "mm3-dai-link"
assert [c.props["reg"] for c in check.get(dais.path()).children] == [struct.pack(">I", i) for i in (0, 1, 2)]
assert out[ps:dtb_off] == img[ps:dtb_off], "kernel or initramfs changed"
print("wrote %s: device tree %d -> %d bytes, \"SLIM Capture 2\" (AIF2_CAP into SLIMBUS_2_TX) and MultiMedia3 added; %s" % (
    dst, dtb_size, len(new), "the image to install" if release else "a test image (myeos.testboot)"))
