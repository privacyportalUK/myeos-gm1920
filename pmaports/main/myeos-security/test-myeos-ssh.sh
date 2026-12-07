#!/bin/sh
# Tests for myeos-ssh.sh. Runs it against a pretend root (MYEOS_SSH_ROOT) with stand-ins for nft and
# the SSH server, so it is safe anywhere:
#
#   sh test-myeos-ssh.sh [path/to/myeos-ssh.sh]
#
# The stand-in nft keeps the "table" as a file and logs every call.
TOOL=${1:-$(dirname "$0")/myeos-ssh.sh}
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
pass=0
fail=0
R=$T/root
LINK=$R/etc/nftables.d/49_myeos-ssh-usb-only.nft

mkdir -p "$T/bin" "$R/usr/share/nftables.avail" "$R/etc" "$R/home/user/.ssh" "$R/home/other"
cp "$(dirname "$TOOL")/ssh-usb-only.nft" "$R/usr/share/nftables.avail/49_myeos-ssh-usb-only.nft"
printf 'root:x:0:0:root:/root:/bin/sh\nuser:x:10000:10000:User:/home/user:/bin/sh\nother:x:10001:10001::/home/other:/bin/sh\nsshd:x:22:22::/dev/null:/sbin/nologin\n' > "$R/etc/passwd"
cat > "$T/bin/nft" <<'EOF2'
#!/bin/sh
echo "nft $*" >> "$LOG"
case "$1 $2" in
"-f "*) [ -e "$WORLD/nft-broken" ] && exit 1; [ -r "$2" ] || exit 1; touch "$WORLD/table" ;;
"list table") [ -e "$WORLD/table" ] ;;
"delete table") rm "$WORLD/table" ;;
*) exit 2 ;;
esac
EOF2
cat > "$T/bin/sshd" <<'EOF2'
#!/bin/sh
[ "$1" = -T ] || exit 2
cat "$WORLD/sshd-T"
EOF2
cp "$T/bin/sshd" "$T/bin/sshd.pam"	# the tool asks the PAM build first; a real one must not answer
chmod +x "$T/bin/nft" "$T/bin/sshd" "$T/bin/sshd.pam"
keys_only() { printf 'port 22\npasswordauthentication no\nkbdinteractiveauthentication no\npermitrootlogin no\n' > "$T/sshd-T"; }
keys_only

run() { # the tool with the stand-ins first in PATH; output in $out, exit status in $rc
	out=$(PATH="$T/bin:$PATH" MYEOS_SSH_ROOT="$R" LOG="$T/log" WORLD="$T" sh "$TOOL" "$@" 2>&1)
	rc=$?
}
ok() { # description, then a test
	desc=$1; shift
	if "$@"; then pass=$((pass + 1)); else fail=$((fail + 1)); echo "FAIL: $desc"; echo "      output: $out"; fi
}
has() { echo "$out" | grep -q -- "$1"; }
hasnt() { ! has "$1"; }
calls() { grep -c -- "$1" "$T/log" 2> /dev/null || :; }

# nothing saved, nothing in force: every network
: > "$T/log"; run status
ok "status: keys only" has "logins:   by key only"
ok "status: every network at first" has "reached:  over every network"
ok "status: no account has a key" has "nobody can log in"
ok "status: exit 0" [ "$rc" = 0 ]

echo "ssh-ed25519 AAAA one" > "$R/home/user/.ssh/authorized_keys"
printf '# a comment\n\nssh-ed25519 AAAA two\n' >> "$R/home/user/.ssh/authorized_keys"
run status
ok "status: counts keys, not comments or blank lines" has "keys:     2 for user"
ok "status: an account without a file has none" has "keys:     0 for other"
ok "status: system accounts are left out" hasnt "for sshd"
ok "status: no warning once there is a key" hasnt "nobody can log in"

# wifi off: link made, rule loaded
: > "$T/log"; run wifi off
ok "wifi off: exit 0" [ "$rc" = 0 ]
ok "wifi off: the link is there" [ -L "$LINK" ]
ok "wifi off: the link is relative, as postmarketOS's are" [ "$(readlink "$LINK")" = "../../usr/share/nftables.avail/49_myeos-ssh-usb-only.nft" ]
ok "wifi off: the link resolves" [ -r "$LINK" ]
ok "wifi off: the rule file was loaded" [ "$(calls "nft -f $R/usr/share/nftables.avail/49_myeos-ssh-usb-only.nft")" = 1 ]
ok "wifi off: in force" [ -e "$T/table" ]
run status
ok "status: USB only" has "reached:  over the USB cable only"
ok "status: no mismatch line" hasnt "sudo myeos-ssh apply"
run wifi off
ok "wifi off twice: still fine" [ "$rc" = 0 ]

# wifi on: link gone, table gone, the rest of the firewall untouched
: > "$T/log"; run wifi on
ok "wifi on: exit 0" [ "$rc" = 0 ]
ok "wifi on: the link is gone" [ ! -e "$LINK" ] 
ok "wifi on: not in force" [ ! -e "$T/table" ]
ok "wifi on: only its own table was touched" [ "$(grep -vc "myeos_ssh" "$T/log")" = 0 ]
: > "$T/log"; run wifi on
ok "wifi on twice: nothing to delete, exit 0" [ "$rc" = 0 ]
ok "wifi on twice: no delete of a table that is not there" [ "$(calls "delete table")" = 0 ]

# apply: follows the saved choice
: > "$T/log"; run apply
ok "apply with nothing saved: loads nothing" [ "$(calls "nft -f")" = 0 ]
run wifi off; rm "$T/table"	# as after a firewall flush
run status
ok "status: saved but not in force is said" has "NOT as saved"
: > "$T/log"; run apply
ok "apply with USB only saved: loads the rule" [ -e "$T/table" ]
ok "apply: says nothing when it works" [ -z "$out" ]
rm "$LINK"	# every network saved, the table still loaded
run status
ok "status: in force but not saved is said" has "until the next start"
run apply
ok "apply with every network saved: removes the table" [ ! -e "$T/table" ]

# the firewall refuses the rule: said, and a failure
touch "$T/nft-broken"
run wifi off
ok "wifi off with a broken firewall: exit 1" [ "$rc" = 1 ]
ok "wifi off with a broken firewall: says SSH is not limited" has "NOT limited"
ok "wifi off with a broken firewall: no success line" hasnt "now and after a restart"
run apply
ok "apply with a broken firewall: exit 1" [ "$rc" = 1 ]
rm "$T/nft-broken" "$LINK"

# passwords accepted, or no server
printf 'passwordauthentication yes\nkbdinteractiveauthentication no\n' > "$T/sshd-T"
run status
ok "status: password logins are shouted" has "PASSWORDS ACCEPTED"
printf 'passwordauthentication no\nkbdinteractiveauthentication yes\n' > "$T/sshd-T"
run status
ok "status: keyboard-interactive logins count as passwords" has "PASSWORDS ACCEPTED"
: > "$T/sshd-T"
run status
ok "status: no settings is unknown, not 'keys only'" has "logins:   unknown"
keys_only

# usage
run wifi
ok "wifi alone: usage, exit 2" [ "$rc" = 2 ]
run wifi maybe
ok "wifi maybe: usage, exit 2" [ "$rc" = 2 ]
run status extra
ok "status with an argument: usage, exit 2" [ "$rc" = 2 ]
run frobnicate
ok "unknown command: usage, exit 2" [ "$rc" = 2 ]

# without the pretend root it wants root
out=$(PATH="$T/bin:$PATH" sh "$TOOL" status 2>&1); rc=$?
if [ "$(id -u)" != 0 ]; then
	ok "not root: refused" [ "$rc" = 1 ]
	ok "not root: says how" has "sudo myeos-ssh status"
fi

echo "$pass passed, $fail failed"
[ "$fail" = 0 ]
