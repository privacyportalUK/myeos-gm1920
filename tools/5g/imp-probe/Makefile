# Built out of tree against the kernel tree prepared for mhi-bridge
# (docs/5G.md, "Building a module on the phone").
#
#   make KDIR=/home/user/kbuild/linux-7.4-rc1

obj-m += myeos_imp_probe.o

KDIR ?= /lib/modules/$(shell uname -r)/build

all:
	$(MAKE) -C $(KDIR) LLVM=1 M=$(CURDIR) KBUILD_MODPOST_WARN=1 modules

clean:
	$(MAKE) -C $(KDIR) LLVM=1 M=$(CURDIR) clean
