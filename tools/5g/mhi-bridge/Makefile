# Built out of tree against a kernel tree prepared to match the phone's
# running kernel. See docs/5G.md, "Stage 3", for how that tree is made.
#
#   make KDIR=/home/user/kbuild/linux-7.4-rc1

obj-m += myeos_mhi_bridge.o

KDIR ?= /lib/modules/$(shell uname -r)/build

# The tree is prepared without a full kernel build, so there is no list of
# the kernel's exported symbols to check against: unresolved symbols are
# warnings here and are resolved when the module is loaded.
all:
	$(MAKE) -C $(KDIR) LLVM=1 M=$(CURDIR) KBUILD_MODPOST_WARN=1 modules

clean:
	$(MAKE) -C $(KDIR) LLVM=1 M=$(CURDIR) clean
