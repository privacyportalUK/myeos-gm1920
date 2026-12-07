#!/bin/sh
# MyeOS: which networks reach the phone's SSH server (docs/SECURITY.md, "SSH").
#   myeos-ssh status      what is in force now and from the next start
#   myeos-ssh wifi off    SSH over the USB cable only (the default)
#   myeos-ssh wifi on     also over Wi-Fi and every other network the phone is on
#   myeos-ssh apply       put the saved choice in force (the SSH server's unit runs this before it starts)
# Logins are by key only on every network (/etc/ssh/sshd_config.d/40-myeos-keys-only.conf); this only
# says where the server can be reached from. Open connections over Wi-Fi end when it is switched off.
set -eu
R=${MYEOS_SSH_ROOT:-}	# a pretend root, for test-myeos-ssh.sh
name=49_myeos-ssh-usb-only.nft
rule=$R/usr/share/nftables.avail/$name
link=$R/etc/nftables.d/$name
table="inet myeos_ssh"

[ -n "$R" ] || [ "$(id -u)" = 0 ] || { echo "myeos-ssh: run it as root (sudo myeos-ssh $*)" >&2; exit 1; }

saved() { [ -L "$link" ] || [ -e "$link" ]; }		# USB only from the next start
live() { nft list table $table > /dev/null 2>&1; }	# USB only now
load() {
	nft -f "$rule" && return 0
	echo "myeos-ssh: the firewall did not take $rule: SSH is NOT limited to USB now" >&2
	return 1
}

case "${1:-status} ${2:-}" in
"wifi off")
	mkdir -p "${link%/*}"
	ln -sf "../../usr/share/nftables.avail/$name" "$link"
	load
	echo "myeos-ssh: SSH over the USB cable only, now and after a restart" ;;
"wifi on")
	rm -f "$link"
	if live; then nft delete table $table; fi
	echo "myeos-ssh: SSH on every network the phone is on, by key only, now and after a restart" ;;
"apply ")
	if saved; then load; elif live; then nft delete table $table; fi ;;
"status ")
	sshd=$(command -v sshd.pam || command -v sshd || :)
	conf=$([ -n "$sshd" ] && "$sshd" -T 2> /dev/null || :)
	set_to() { echo "$conf" | grep -qix "$1 $2"; }
	if [ -z "$conf" ]; then
		echo "logins:   unknown (no SSH server, or its settings do not load)"
	elif set_to passwordauthentication no && set_to kbdinteractiveauthentication no; then
		echo "logins:   by key only"
	else
		echo "logins:   PASSWORDS ACCEPTED: 40-myeos-keys-only.conf is missing or overridden"
	fi
	if live; then now="the USB cable only"; else now="every network the phone is on"; fi
	echo "reached:  over $now"
	if saved && ! live; then
		echo "          NOT as saved: USB only is saved but not in force (sudo myeos-ssh apply)"
	elif ! saved && live; then
		echo "          until the next start: every network is saved (sudo myeos-ssh apply)"
	fi
	n=0
	while IFS=: read -r user _ uid _ _ home _; do
		[ "$uid" -ge 1000 ] && [ "$uid" -lt 60000 ] || continue
		k=$(grep -cvE '^[[:space:]]*(#|$)' "$R$home/.ssh/authorized_keys" 2> /dev/null || :)
		echo "keys:     ${k:-0} for $user"
		n=$((n + ${k:-0}))
	done < "$R/etc/passwd"
	[ "$n" -gt 0 ] || echo "          no account has a key: nobody can log in over SSH" ;;
*)
	echo "usage: myeos-ssh status | wifi on | wifi off | apply" >&2
	exit 2 ;;
esac
