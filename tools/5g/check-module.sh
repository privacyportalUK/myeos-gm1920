#!/bin/sh
# check-module.sh MODULE.ko OBJECT.o struct...
# Before loading a module built here: every symbol it needs must be exported
# by the running kernel, and the structures named must be laid out the same
# in the build as in the running kernel (BTF).
ko=$1; obj=$2; shift 2
sudo -n cat /proc/kallsyms > /tmp/kallsyms.txt
missing=0
for s in $(nm -u "$ko" | awk "{print \$2}"); do
  grep -qE " __ksymtab_$s(\s|$)" /tmp/kallsyms.txt || { echo "NOT EXPORTED: $s"; missing=$((missing+1)); }
done
echo "symbols needed: $(nm -u "$ko" | wc -l), not exported by the running kernel: $missing"
norm() { grep -E "/\*[[:space:]]+[0-9]+[[:space:]]+[0-9]+[[:space:]]+\*/|size:" | sed -E "s/ __attribute__\(\(__aligned__\([0-9]+\)\)\)//;s/^[[:space:]]+//;s/[[:space:]]+/ /g"; }
bad=0
for st in "$@"; do
  k=$(pahole -C $st /sys/kernel/btf/vmlinux 2>/dev/null)
  [ -z "$k" ] && for m in mhi mhi_pci_generic qrtr; do [ -e /sys/kernel/btf/$m ] && k=$(pahole --btf_base /sys/kernel/btf/vmlinux -C $st /sys/kernel/btf/$m 2>/dev/null); [ -n "$k" ] && break; done
  if [ -z "$k" ]; then echo "$st: not in the running kernel type information"; bad=$((bad+1)); continue; fi
  echo "$k" | norm > /tmp/k.txt; pahole -C $st "$obj" 2>/dev/null | norm > /tmp/m.txt
  only=$(diff /tmp/k.txt /tmp/m.txt | grep -c "^<")
  size=$(tail -1 /tmp/k.txt | sed "s/,.*//;s/.*size: //")
  if [ "$only" = 0 ] && [ -s /tmp/m.txt ]; then echo "$st: $size bytes, same layout"; else echo "$st: DIFFERS ($only kernel lines not in the build)"; bad=$((bad+1)); fi
done
echo "structures that differ: $bad"
[ "$missing" = 0 ] && [ "$bad" = 0 ]
