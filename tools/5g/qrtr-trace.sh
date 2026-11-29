#!/bin/sh
# Watch QRTR packets with the kernel's own tracing, without changing anything:
# what each node sends to the phone, what the phone sends to the 5G modem,
# and anything that arrives addressed to a node other than the phone.
#
#   qrtr-trace.sh start    begin recording
#   qrtr-trace.sh show     what has been recorded so far, decoded
#   qrtr-trace.sh raw      the same, as the kernel prints it
#   qrtr-trace.sh stop     stop and remove the probes
#
# By default it records packets from and to the 5G modem's nodes (2 and 3)
# and any packet for a node that is not the phone (node 1). ALL=1 records
# every packet from every node, which on a phone with a working main modem is
# a lot. WORDS=80 records the first 320 bytes of each packet instead of the
# first 52 ("show -x" then prints what each data packet carries, in hex).
#
# Run as root on the phone. Needs CONFIG_KPROBE_EVENTS.
set -u
T=/sys/kernel/tracing
I=$T/instances/qrtr5g
HERE=$(cd "$(dirname "$0")" && pwd)

case "${1:-}" in
start)
	mkdir -p "$I"
	echo 0 > "$I/tracing_on"
	echo 8192 > "$I/buffer_size_kb"
	# A received packet, as the link driver hands it over: its length, a
	# few header fields to filter on, and its first 52 bytes. The header
	# comes in two layouts (version 1, and version 3 which the 5G modem
	# uses); qrtr-trace-decode.py takes either apart.
	H=
	n=0
	while [ $n -le "${WORDS:-12}" ]; do
		H="$H h$n=+$((n * 4))(\$arg2):x32"
		n=$((n + 1))
	done
	echo "p:qrtr_rx qrtr_endpoint_post len=\$arg3:u32 ver=+0(\$arg2):u8 s1=+8(\$arg2):u32 d1=+24(\$arg2):u32 s3=+8(\$arg2):u16 d3=+12(\$arg2):u16$H" >> "$T/kprobe_events"
	# A packet on its way out to another node
	echo 'p:qrtr_tx qrtr_node_enqueue type=$arg3:u32 snode=+4($arg4):u32 sport=+8($arg4):u32 dnode=+4($arg5):u32 dport=+8($arg5):u32' >> "$T/kprobe_events"
	if [ "${ALL:-0}" != 1 ]; then
		echo '(ver == 1 && (s1 == 2 || s1 == 3 || (d1 != 1 && d1 != 0xffffffff))) || (ver == 3 && (s3 == 2 || s3 == 3 || (d3 != 1 && d3 != 0xffff)))' > "$I/events/kprobes/qrtr_rx/filter"
		echo 'dnode == 2 || dnode == 3' > "$I/events/kprobes/qrtr_tx/filter"
	fi
	echo 1 > "$I/events/kprobes/qrtr_rx/enable"
	echo 1 > "$I/events/kprobes/qrtr_tx/enable"
	echo > "$I/trace"
	echo 1 > "$I/tracing_on"
	echo "recording"
	;;
show)
	shift
	python3 "$HERE/qrtr-trace-decode.py" "$@" < "$I/trace"
	;;
raw)
	cat "$I/trace"
	;;
stop)
	[ -d "$I" ] || exit 0
	echo 0 > "$I/tracing_on"
	echo 0 > "$I/events/kprobes/qrtr_rx/enable" 2>/dev/null
	echo 0 > "$I/events/kprobes/qrtr_tx/enable" 2>/dev/null
	echo '-:qrtr_rx' >> "$T/kprobe_events" 2>/dev/null
	echo '-:qrtr_tx' >> "$T/kprobe_events" 2>/dev/null
	rmdir "$I" 2>/dev/null
	echo "stopped"
	;;
*)
	echo "usage: $0 start|show|raw|stop"
	exit 2
	;;
esac
