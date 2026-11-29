#!/bin/sh
# Stage 5 of docs/5G.md: run a rebuilt IPA driver for one boot.
#
#   ipa-test.sh start [param=value ...]   load the rebuilt driver (with any
#                                         module parameters given), then
#                                         start the main modem
#   ipa-test.sh status                    which driver is loaded, the modem,
#                                         mobile data
#
# The phone has to have been started from an image made with
# "pcie1-test-image.py --ipa-test": on it, the phone's own IPA driver does
# not load by itself and the main modem is not started, because the IPA has
# to be up before the modem is. Nothing here outlasts the boot: restart the
# phone normally and it is back on its own driver.
#
# The rebuilt driver is ipa/ipa.ko beside this script. docs/5G.md says where
# its source comes from and how it is built. KO=stock loads the phone's own
# driver the same way instead, for comparison. Run as root on the phone.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
KO=${KO:-$HERE/ipa/ipa.ko}

modem_state() {
	for r in /sys/class/remoteproc/remoteproc*; do
		[ "$(cat "$r/name")" = modem ] && cat "$r/state"
	done
}

status() {
	if [ -d /sys/module/ipa ]; then
		echo "IPA driver: loaded, $(cat /sys/module/ipa/srcversion 2>/dev/null || echo "no source version")$([ -e /sys/module/ipa/parameters ] && echo ", with parameters")"
	else
		echo "IPA driver: not loaded"
	fi
	echo "main modem: $(modem_state)"
	ip -br link 2>/dev/null | grep -E "rmnet|qmapmux" | sed 's/^/  /'
	mmcli -m any 2>/dev/null | grep -E " state:|access tech|signal quality" | sed 's/\x1b\[[0-9;]*m//g;s/^ *| */  /'
}

case "${1:-}" in
status)
	status
	;;
start)
	shift
	case "$(tr -d '\0' < /proc/device-tree/model)" in
	*"pcie1 test"*) ;;
	*) echo "this needs a test image made with pcie1-test-image.py --ipa-test"; exit 1 ;;
	esac
	grep -q "modprobe.blacklist=ipa" /proc/cmdline || { echo "this image was not made with --ipa-test"; exit 1; }
	[ "$KO" = stock ] || [ -f "$KO" ] || { echo "rebuilt driver not found: $KO"; exit 1; }
	[ -d /sys/module/ipa ] && { echo "an IPA driver is already loaded"; exit 1; }
	[ "$(modem_state)" = offline ] || { echo "the main modem is already $(modem_state)"; exit 1; }

	# what the phone's own ipa.ko depends on
	for m in $(sed -n 's#^kernel/drivers/net/ipa/ipa\.ko[^:]*: *##p' "/lib/modules/$(uname -r)/modules.dep"); do
		modprobe "$(basename "$m" | sed 's/\.ko.*//')"
	done
	dmesg -C
	if [ "$KO" = stock ]; then
		modprobe ipa "$@" || exit 1
	else
		# with the proxy for the 5G modem's link (ipa-imp) the driver
		# uses the MHI bus
		modprobe mhi 2>/dev/null
		insmod "$KO" "$@" || exit 1
	fi
	n=0
	until dmesg | grep -q "IPA driver setup completed successfully"; do
		n=$((n + 1))
		[ $n -gt 100 ] && { echo "the IPA driver did not finish setting up"; dmesg | grep -i ipa | tail -5; exit 1; }
		sleep 0.1
	done
	dmesg | grep -E "ipa 1e40000" | cut -c1-160

	# Now the main modem. The image keeps rmtfs.service masked for the
	# whole boot, and with it the two units that depend on it, so all
	# three are run here as the units would run them.
	systemd-run --quiet --collect --unit=myeos-rmtfs /usr/bin/rmtfs -r -P -s
	n=0
	until [ "$(modem_state)" = running ]; do
		n=$((n + 1))
		[ $n -gt 300 ] && { echo "the main modem did not start"; exit 1; }
		sleep 0.1
	done
	/usr/libexec/msm-modem-uim-selection 2>&1 | tail -2
	systemd-run --quiet --collect --unit=myeos-modemmanager /usr/sbin/ModemManager --test-quick-suspend-resume
	sleep 3
	dmesg | grep -E "ipa 1e40000|remoteproc.*modem|qcom-q6v5" | tail -6 | cut -c1-160
	status
	;;
*)
	echo "usage: $0 start [param=value ...]|status"
	exit 2
	;;
esac
