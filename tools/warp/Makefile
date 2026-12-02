# Warp charging module, built out of tree on the phone against the kernel tree
# prepared there (docs/5G.md, "Building a module on the phone"):
#
#   make KDIR=/home/user/kbuild/linux-7.4-rc1
#
# See docs/WARP.md.

obj-m += myeos_warp.o

KDIR ?= /lib/modules/$(shell uname -r)/build

all:
	$(MAKE) -C $(KDIR) LLVM=1 M=$(CURDIR) KBUILD_MODPOST_WARN=1 modules

clean:
	$(MAKE) -C $(KDIR) LLVM=1 M=$(CURDIR) clean
