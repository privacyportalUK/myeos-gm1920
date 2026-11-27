#!/bin/bash
# Build the guacamoleg kernel out of tree with the host LLVM toolchain.
set -euo pipefail
K=/root/nura/linux-sm8150
O=/root/nura/kbuild
BASECFG=/root/nura/pmaports/device/testing/linux-postmarketos-qcom-sm8150/config-postmarketos-qcom-sm8150.aarch64
mk() { make -C "$K" O="$O" ARCH=arm64 LLVM=1 "$@"; }

mkdir -p "$O"
[ -f "$O/.config" ] || cp "$BASECFG" "$O/.config"
mk olddefconfig >/dev/null

cfg() { "$K/scripts/config" --file "$O/.config" "$@"; }
# Our panel, built in so the initramfs (FDE unlock screen) has a display
cfg -e DRM_PANEL_ONEPLUS_GUACAMOLE
# A DRM device even if the DSI path fails: simpledrm instead of fbdev simplefb
cfg -e DRM_SIMPLEDRM -d FB_SIMPLE
# SoC watchdog built in; call audio (q6voice)
cfg -e QCOM_WDT -m SND_SOC_QDSP6_Q6VOICE -m SND_SOC_QDSP6_Q6VOICE_DAI -m SND_SOC_TFA9872
# Haptics (AW8697)
cfg -m INPUT_AW8697
# Boot screen: keep the bootloader logo until the splash draws, and no Tux
cfg -e FRAMEBUFFER_CONSOLE_DEFERRED_TAKEOVER -d LOGO
# Utilization clamping: mutter boosts its own threads with it, and the device
# package raises the floor for the user session (see docs/PERFORMANCE.md)
cfg -e UCLAMP_TASK -e UCLAMP_TASK_GROUP -e CGROUP_SCHED -e FAIR_GROUP_SCHED
# With RT group scheduling the cpu cgroup controller cannot be enabled while
# real-time tasks (PipeWire) run in child groups
cfg -d RT_GROUP_SCHED
# Android container (Waydroid): binder through binderfs, and nftables NAT for
# the container's network
# (this kernel only has the Rust binder driver: needs rustc >= 1.85 and bindgen >= 0.71.1;
# build with RUSTC=, RUSTDOC= and BINDGEN= set if they are versioned binaries)
cfg -e RUST -e ANDROID_BINDER_IPC_RUST --set-str ANDROID_BINDER_DEVICES "binder,hwbinder,vndbinder"
cfg -m NF_TABLES -m NFT_MASQ -m NFT_NAT -m NFT_CT -e NF_TABLES_INET -e NF_TABLES_IPV4 -e NF_TABLES_IPV6
# Keep the release string fixed so that modules and kernel can be updated separately
cfg -d LOCALVERSION_AUTO --set-str LOCALVERSION "-sm8150-g904bc62c056e"
# Speaker amps are TFA9874; built when the driver lands
mk olddefconfig >/dev/null

for c in DRM_PANEL_ONEPLUS_GUACAMOLE DRM_SIMPLEDRM DRM_MSM QCOM_IPA ATH10K_SNOC BT_HCIUART_QCA \
	 BATTERY_BQ27XXX_I2C CHARGER_QCOM_SMB2 TOUCHSCREEN_S6SY761 SND_SOC_SM8150 PSTORE_RAM \
	 QCOM_Q6V5_PAS QCOM_FASTRPC QCOM_PD_MAPPER QCOM_RMTFS_MEM KEYBOARD_GPIO; do
	printf '%-32s %s\n' "$c" "$(grep -E "^CONFIG_$c=" "$O/.config" | cut -d= -f2 || echo 'not set')"
done

time mk -j"$(nproc)" Image.gz dtbs modules 2>&1 | grep -E "error|warning: .*guacamole|Error|sm8150-oneplus-guacamoleg" || true
mk -s kernelrelease
ls -la "$O/arch/arm64/boot/Image.gz" "$O/arch/arm64/boot/dts/qcom/sm8150-oneplus-guacamoleg.dtb"
