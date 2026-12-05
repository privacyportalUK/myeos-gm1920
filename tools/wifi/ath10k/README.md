# ath10k without the 3 s wait at every Wi-Fi disconnect

At every Wi-Fi disconnect, so at every power-off and restart too, the
kernel logged

    ath10k_snoc 18800000.wifi: failed to install key for vdev 0 peer <the AP>: -110

3.1 s after the deauthentication. A pairwise key is removed by installing
cipher "none" in its place, and `ath10k_install_key()` then waits up to 3 s
for the firmware's security indication. The phone's WCN3990 firmware never
sends one for a removal. During those 3 s ath10k holds `conf_mutex` and the
kernel the RTNL, so NetworkManager, the USB network's stop and the modem's
remotefs service waited behind it, and `nmcli device disconnect wlan0` took
3.4 to 3.5 s. Killing `wpa_supplicant` does not help: the kernel then
removes the keys itself, with the same wait.

`kernel/patches/0052-wifi-ath10k-snoc-Don-t-wait-for-a-pairwise-key-s-rem.patch`
returns once a pairwise key's removal is sent, on the snoc bus only. The
firmware handles WMI commands in order, so nothing sent afterwards can
overtake it. Group keys (replaced with junk, not removed) still wait. It is
numbered 0052 to leave 0042-0051 to the kernel patches still on the Windows
PC.

## Building and installing (until the kernel is rebuilt with 0052)

The phone's kernel is 7.4-rc1 with this repository's kernel patches; the
tree on the phone, `/home/user/kbuild/linux-7.4-rc1`, is plain 7.4-rc1 with
the phone's config. Three of the repository's patches change ath10k (0029,
0031, 0032), so the module is built from the tree's ath10k sources with
those three and 0052 applied:

    mkdir ath10k-myeos && cd ath10k-myeos
    cp ../linux-7.4-rc1/drivers/net/wireless/ath/ath10k/*.[ch] .
    # apply the ath10k parts of 0029, 0031, 0032 and 0052 (the phone has no
    # patch or git: done on the Mac with
    #   git apply --include='drivers/net/wireless/ath/ath10k/*' <patch>
    # in a copy of the tree's drivers/net/wireless/ath/ath10k, then copied over)
    cp <this folder>/Kbuild <this folder>/Makefile . && make     # about 25 s
    sudo install -m644 ath10k_core.ko ath10k_snoc.ko /lib/modules/$(uname -r)/updates/
    sudo depmod -a
    sudo modprobe -r ath10k_snoc ath10k_core && sudo modprobe ath10k_snoc   # or restart

`modinfo -n ath10k_core` then names `updates/`. The initramfs has no
ath10k, so the module in `updates/` is the one loaded at every start. To go
back: remove the two files from `updates/`, `depmod -a`, reload or restart.

## Checked (5 December 2026)

- **The same driver as the phone's.** Built from 7.4-rc1 with 0029, 0031
  and 0032 only, the module has the same parameters and the same message
  strings as the one the kernel ships
  (`kernel/drivers/net/wireless/ath/ath10k/ath10k_core.ko.zst`), apart from
  source paths and two strings in `switch` defaults and branches that clang
  23 proves unreachable and drops (the phone's kernel was built with clang
  18). Without 0031, for instance, "failed to start vdev %i after peer
  create" was missing, which is how the three patches were found to be in
  the phone's kernel.
- **Fits the running kernel.** `kbuild/check-module.sh`: every symbol it
  needs is exported, `sk_buff` and `net_device` have the same layout; 18
  mac80211 and cfg80211 structures (`ieee80211_vif`, `ieee80211_sta`,
  `ieee80211_key_conf`, `ieee80211_ops`, `wiphy` and others) compared with
  the modules' own type information: all the same.
- **On the phone.** Installed in `updates/` and reloaded: Wi-Fi back in 7 s.
  `nmcli device disconnect wlan0` 0.52 and 0.54 s, against 3.53 s just
  before with the shipped driver on the same network; no "failed to
  install key"; reconnected in under 3 s each time, the router and the
  internet answering pings.
- **A restart** (MyeOS up half an hour, on Wi-Fi): from `systemctl reboot`
  to the next kernel's start 9.7 s, against 12.3 to 12.4 s on 4 December;
  the journal covers 2.5 s of the stop instead of 5.3 s, NetworkManager
  exited 0.7 s after the deauthentication, and no key timeout was logged.
  After the start the module in `updates/` was loaded, Wi-Fi connected
  with no ath10k errors, no unit failed, and the modem connected.
