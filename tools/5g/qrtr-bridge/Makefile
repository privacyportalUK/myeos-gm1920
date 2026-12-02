KDIR ?= /home/user/kbuild/linux-7.4-rc1
all:
	$(MAKE) -C $(KDIR) LLVM=1 M=$(CURDIR) KBUILD_MODPOST_WARN=1 modules
clean:
	$(MAKE) -C $(KDIR) LLVM=1 M=$(CURDIR) clean
