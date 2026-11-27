# Shared by duress-check, duress-wipe and myeos-duress. POSIX sh.

DURESS_DIR=/etc/myeos/duress
DURESS_HASH=$DURESS_DIR/hash
DURESS_DRY_RUN=$DURESS_DIR/dry-run
DURESS_LOG=/var/log/myeos-duress.log

# LUKS2 keeps two copies of its header and all keyslots within the first
# 16 MiB by default; 32 MiB covers larger keyslot areas too.
HEADER_MIB=32

# sha512crypt of the line on stdin with the given salt: "$6$salt$hash"
duress_hash() {
	busybox mkpasswd -m sha512 -S "$1"
}

# Block devices that hold a LUKS header: opened ones and closed ones
luks_devices() {
	{
		lsblk -rno PKNAME,TYPE 2>/dev/null | awk '$2 == "crypt" && $1 != "" {print "/dev/" $1}'
		blkid -t TYPE=crypto_LUKS -o device 2>/dev/null
	} | sort -u
}

root_is_encrypted() {
	src=$(findmnt -no SOURCE / 2>/dev/null)
	[ -n "$src" ] || return 1
	lsblk -rnso TYPE "$src" 2>/dev/null | grep -q "^crypt$"
}

# Make the data on one LUKS device unrecoverable: destroy every keyslot,
# then overwrite and discard the header area. Without a keyslot the volume
# key cannot be derived from any passphrase, so the data area is noise.
wipe_luks_device() {
	dev=$1
	cryptsetup erase -q "$dev" 2>/dev/null
	dd if=/dev/urandom of="$dev" bs=1M count="$HEADER_MIB" conv=notrunc,fsync 2>/dev/null
	# Flash keeps old copies of overwritten blocks; ask the device to drop
	# them. A plain discard is a request, not a guarantee.
	if [ -b "$dev" ]; then
		blkdiscard -f -o 0 -l $((HEADER_MIB * 1048576)) "$dev" 2>/dev/null
	fi
	sync
}
