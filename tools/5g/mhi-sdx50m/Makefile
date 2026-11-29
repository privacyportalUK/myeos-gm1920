# Builds the kernel's MHI PCI driver with the SDX50M patch applied, out of
# tree, as a replacement for the mhi_pci_generic module the phone ships.
# The kernel tree is the one prepared for tools/5g/mhi-bridge (docs/5G.md,
# "Building a module on the phone"). Needs patch(1).
#
#   make KDIR=/home/user/kbuild/linux-7.4-rc1

ifneq ($(KERNELRELEASE),)

obj-m += mhi_pci_generic.o
mhi_pci_generic-y := pci_generic.o
# pci_generic.c uses the MHI core's internal.h
ccflags-y := -I$(srctree)/drivers/bus/mhi/host

else

KDIR ?= /lib/modules/$(shell uname -r)/build
PATCH := 0001-bus-mhi-host-pci_generic-Add-the-SDX50M.patch

all: pci_generic.c
	$(MAKE) -C $(KDIR) LLVM=1 M=$(CURDIR) KBUILD_MODPOST_WARN=1 modules

pci_generic.c: $(PATCH)
	cp $(KDIR)/drivers/bus/mhi/host/pci_generic.c $@
	patch $@ < $(PATCH)

clean:
	$(MAKE) -C $(KDIR) LLVM=1 M=$(CURDIR) clean
	rm -f pci_generic.c

endif
