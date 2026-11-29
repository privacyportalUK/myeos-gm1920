#!/bin/sh
# Stage 5 of docs/5G.md, first step: ask the main modem what it wants for the
# link to the 5G modem, without setting anything up.
#
#   imp-probe.sh load            load the helper beside the phone's IPA driver
#   imp-probe.sh ready [k=v...]  send the main modem the "5G modem ready"
#                                indication; parameters as in the module, for
#                                example smmu=1 or dest_port=NNN
#   imp-probe.sh log             what the helper has logged
#   imp-probe.sh unload          take it out again
#
# The helper (imp-probe/, built like mhi-bridge/) logs the main modem's
# requests in full and refuses the channel allocation, so nothing is started.
# The 5G modem does not have to be running for this.
#
# The helper needs to know where the IPA driver keeps its QMI service. That
# is read here from the running kernel's type information with pahole.
# Run as root on the phone, on a test boot.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
KO=${KO:-$HERE/imp-probe/myeos_imp_probe.ko}
P=/sys/module/myeos_imp_probe/parameters

# offset STRUCT MEMBER: byte offset of a member, from the IPA module's BTF
offset() {
	pahole --btf_base /sys/kernel/btf/vmlinux -C "$1" /sys/kernel/btf/ipa |
		sed -n "s/^[[:space:]]*[^/]*[[:space:]]$2;[[:space:]]*\/\*[[:space:]]*\([0-9]*\)[[:space:]].*/\1/p" | head -1
}

case "${1:-}" in
load)
	[ -f "$KO" ] || { echo "helper not built: $KO"; exit 1; }
	[ -e /sys/kernel/btf/ipa ] || { echo "the IPA driver is not loaded"; exit 1; }
	Q=$(offset ipa qmi)
	S=$(offset ipa_qmi server_handle)
	M=$(offset ipa_qmi modem_sq)
	[ -n "$Q" ] && [ -n "$S" ] && [ -n "$M" ] || { echo "could not read the IPA driver's layout"; exit 1; }
	echo "IPA driver layout: qmi at $Q, service at +$S, modem address at +$M"
	insmod "$KO" qmi_off="$Q" server_off="$S" modem_sq_off="$M" || exit 1
	dmesg | grep "imp:" | tail -1 | cut -c1-200
	;;
ready)
	[ -d "$P" ] || { echo "helper not loaded"; exit 1; }
	shift
	for kv in "$@"; do
		echo "${kv#*=}" > "$P/${kv%%=*}" || exit 1
	done
	echo 1 > "$P/send_ready"
	dmesg | grep "imp:" | tail -1 | cut -c1-220
	;;
log)
	dmesg | grep "imp:" | cut -c1-240
	[ -d "$P" ] && echo "allocate requests: $(cat "$P/alloc_requests"), clock votes: $(cat "$P/vote_requests")"
	;;
unload)
	rmmod myeos_imp_probe && dmesg | grep "imp:" | tail -1 | cut -c1-200
	;;
*)
	echo "usage: $0 load|ready [param=value ...]|log|unload"
	exit 2
	;;
esac
