# QRTR bridge between the two modems (docs/5G.md, fourteenth step)

On this phone the main modem (QRTR node 0) and the 5G modem (nodes 2 and 3,
on PCIe) can reach each other only through the phone. Qualcomm's IPC
router in Android passes their service announcements and messages on.
Mainline's QRTR does not: its name service announces only the phone's own
servers, and a packet for another node goes to the phone's port with the
same number. So the two modems never heard of each other.

`0001` adds the bridge to `net/qrtr` (the `qrtr` module: `af_qrtr.c` and
`ns.c`), switched on by two module parameters:

    options qrtr bridge_a=0 bridge_b=2,3

- servers of one side are announced to the nodes of the other, and their
  removal too, and a node that says hello is told the other side's servers;
- packets from one side for a node of the other are sent on as they are.

It also makes the module wait for its hello to a node before sending it
anything else, as the kernel the phone runs does. The 7.4-rc1 source drops
those packets instead. A module built from it without this change made the
main modem fail every 40 seconds after it started: it lost the name
service's first messages, then all of its own services refused clients.

## Building and installing

On the phone, with the 7.4-rc1 tree in `/home/user/kbuild/linux-7.4-rc1`
(the phone's own kernel source is not published):

    mkdir qrtr-bridge && cd qrtr-bridge
    for f in af_qrtr.c ns.c qrtr.h; do cp ../linux-7.4-rc1/net/qrtr/$f .; done
    patch -p3 < 0001-net-qrtr-Bridge-a-second-modem-s-nodes-to-the-main-modem.patch   # apk add patch
    cp <this folder>/Kbuild <this folder>/Makefile . && make
    sudo install -m644 qrtr.ko /lib/modules/$(uname -r)/updates/qrtr.ko
    sudo depmod -a

The options line is in `pmaports/main/myeos-5g/myeos-5g.conf`; the stock
module ignores it. The new module takes effect at the next start (QRTR
cannot be unloaded while the modems are up). To go back: remove
`updates/qrtr.ko`, `depmod -a`, restart.

Checked against the module the phone's kernel ships (`kernel/net/qrtr/qrtr.ko.zst`):
the same functions call the same kernel functions, apart from the bridge's
own.

## State

Installed on the phone on 2 December 2026. With it the two modems talk:
the main modem's services are announced to the 5G modem and the 5G
modem's to the main modem, and they exchange messages. No modem failures
since the hello fix. A 5G leg has not come of it yet (docs/5G.md).

Not finished:
- no limit on how much is queued for forwarding;
- forwarded packets are dropped, not delayed, if the destination's hello
  has not gone yet;
- it should become a patch in `kernel/patches` once the kernel source the
  phone runs is the one it is built from.
