#!/bin/sh
# band-survey.sh BAND...: camp on each LTE band in turn and say what its cell
# says about 5G. Puts every band back at the end, whatever happens.
M=$(mmcli -L | grep -o "/Modem/[0-9]*" | cut -d/ -f3)
ORIG=$(cat /tmp/bands-before.txt)
restore() {
	mmcli -m $M --set-current-bands="$ORIG" >/dev/null 2>&1
	echo "bands put back: $(mmcli -m $M --output-keyvalue | grep -c "current-bands.value") of 36"
}
trap restore EXIT INT TERM
for b in "$@"; do
	mmcli -m $M --set-current-bands="eutran-$b" >/dev/null 2>&1
	i=0; band=""
	while [ $i -lt 30 ]; do
		sleep 2; i=$((i + 1))
		band=$(qmicli -p -d qrtr://0 --nas-get-rf-band-info 2>/dev/null | grep -m1 "Active Band" | sed "s/.*'\(.*\)'/\1/")
		[ "$band" = "eutran-$b" ] && break
	done
	if [ "$band" != "eutran-$b" ]; then
		echo "band $b: no cell found in 60 s (on ${band:-nothing})"
		continue
	fi
	sleep 6
	nsa=$(qmicli -p -d qrtr://0 --nas-get-system-info 2>/dev/null | grep -m1 "5G NSA" | sed "s/.*'\(.*\)'/\1/")
	rsrp=$(qmicli -p -d qrtr://0 --nas-get-signal-info 2>/dev/null | grep -m1 "RSRP" | sed "s/.*'\(.*\)'/\1/")
	echo "band $b: 5G NSA available: $nsa, RSRP $rsrp, after $((i * 2)) s"
done
