#!/usr/bin/env python3
# Independent check for `myeos-slot split-userdata` (its tests, on copies): parses the tables without
# myeos-slot's code and lists every difference from before.
#
#   split-check.py OLD_SDA NEW_SDA OLD_FIRST_8MIB OLD_LAST_1MIB NEW_USERDATA AT
#
# OLD_SDA/NEW_SDA: sparse images of sda before and after; OLD_FIRST_8MIB/OLD_LAST_1MIB: the first 8 MiB and
# last 1 MiB of userdata before (the MyeOS disk's GPT); NEW_USERDATA: userdata after; AT: the split block.
# Passes only if exactly the planned fields changed.
import os, struct, sys, uuid, zlib

BS = 4096
LINUX_DATA = '0fc63daf-8483-4772-8e79-3d69d8477de4'
fails = []

def check(cond, msg):
    print(('ok    ' if cond else 'FAIL  ') + msg)
    if not cond: fails.append(msg)

def guid(b): return str(uuid.UUID(bytes_le=bytes(b)))
def name(e): return e[56:128].decode('utf-16-le').rstrip('\0')

def tables(rd, disk_blocks, what, standard_end=False):
    """Both copies of a GPT through rd(offset, n); returns the primary. standard_end: the backup entries
    must sit just before the backup header and the last usable block just before them (as parted and
    myeos-slot lay out the MyeOS disk; the phone's own LUNs leave a gap there)."""
    out = []
    h = rd(BS, BS)
    for which in ('primary', 'backup'):
        assert h[:8] == b'EFI PART', f'{what} {which}: no signature'
        hsz, hcrc = struct.unpack_from('<II', h, 12)
        my, alt, first, last = struct.unpack_from('<QQQQ', h, 24)
        pe, n, esz, pcrc = struct.unpack_from('<QIII', h, 72)
        hh = bytearray(h[:hsz]); hh[16:20] = b'\0' * 4
        assert zlib.crc32(hh) == hcrc, f'{what} {which}: header CRC'
        arr = rd(pe * BS, n * esz)
        assert zlib.crc32(arr) == pcrc, f'{what} {which}: entries CRC'
        out.append(dict(h=h[:hsz], my=my, alt=alt, first=first, last=last, pe=pe, n=n, esz=esz, arr=arr))
        if which == 'primary':
            assert my == 1, f'{what}: primary header not at block 1'
            if disk_blocks is not None:
                assert alt == disk_blocks - 1, f'{what}: backup header at {alt}, disk ends at {disk_blocks - 1}'
            h = rd(alt * BS, BS)
    p, b = out
    assert p['arr'] == b['arr'], f'{what}: primary and backup entries differ'
    assert b['my'] == p['alt'] and b['alt'] == 1, f'{what}: backup header positions'
    assert (p['first'], p['last'], p['n'], p['esz']) == (b['first'], b['last'], b['n'], b['esz']), f'{what}: copies disagree'
    if standard_end:
        eb = -(-p['n'] * p['esz'] // BS)
        assert b['pe'] == p['alt'] - eb and p['last'] == b['pe'] - 1, f'{what}: backup entries or last usable block misplaced'
    return p

def file_rd(path):
    f = open(path, 'rb')
    def rd(off, n):
        f.seek(off); return f.read(n)
    return rd

def entries(t):
    return [t['arr'][i * t['esz']:(i + 1) * t['esz']] for i in range(t['n'])]

old_sda, new_sda, first8, last1, new_ud, at = sys.argv[1:7]
at = int(at)

# ---- sda
blocks = os.path.getsize(old_sda) // BS
a = tables(file_rd(old_sda), blocks, 'old sda')
b = tables(file_rd(new_sda), os.path.getsize(new_sda) // BS, 'new sda')
check(a['h'][:16] + a['h'][20:88] == b['h'][:16] + b['h'][20:88], 'sda: header fields unchanged (only CRCs differ)')
ea, eb_ = entries(a), entries(b)
ui = [i for i, e in enumerate(ea) if e[:16] != b'\0' * 16 and name(e) == 'userdata']
check(len(ui) == 1, 'sda: one userdata entry before')
i = ui[0]
j = next(k for k, e in enumerate(ea) if e[:16] == b'\0' * 16)
first, last = struct.unpack_from('<QQ', ea[i], 32)
changed = [k for k in range(len(ea)) if ea[k] != eb_[k]]
check(changed == sorted([i, j]), f'sda: only entries {i + 1} and {j + 1} changed (changed: {[k + 1 for k in changed]})')
x, y = ea[i], eb_[i]
check(guid(y[:16]) == LINUX_DATA, f'sda entry {i + 1}: type is Linux data')
check(y[16:40] == x[16:40], f'sda entry {i + 1}: unique GUID and first block unchanged')
check(struct.unpack_from('<Q', y, 40)[0] == at - 1, f'sda entry {i + 1}: ends at {at - 1}')
check(y[48:56] == x[48:56], f'sda entry {i + 1}: attributes unchanged')
check(name(y) == 'myeos', f'sda entry {i + 1}: named myeos')
n_ = eb_[j]
check(n_[:16] == x[:16], f'sda entry {j + 1}: the old userdata type ({guid(n_[:16])})')
uniq = {e[16:32] for k, e in enumerate(eb_) if e[:16] != b'\0' * 16 and k != j}
check(n_[16:32] not in uniq and n_[16:32] != b'\0' * 16, f'sda entry {j + 1}: a new unique GUID')
check(struct.unpack_from('<QQ', n_, 32) == (at, last), f'sda entry {j + 1}: blocks {at}..{last}')
check(n_[48:56] == x[48:56], f'sda entry {j + 1}: the old attributes')
check(name(n_) == 'userdata', f'sda entry {j + 1}: named userdata')

# ---- the MyeOS disk inside userdata
ud_blocks = last - first + 1
new_blocks = at - first
f8, l1 = open(first8, 'rb').read(), open(last1, 'rb').read()
tail0 = (ud_blocks * BS) - len(l1)
def old_rd(off, n):
    if off + n <= len(f8): return f8[off:off + n]
    assert off >= tail0, 'old MyeOS disk: read outside the saved regions'
    return l1[off - tail0:off - tail0 + n]
m = tables(old_rd, ud_blocks, 'old MyeOS disk', standard_end=True)
nm = tables(file_rd(new_ud), new_blocks, 'new MyeOS disk', standard_end=True)
eb = -(-m['n'] * m['esz'] // BS)
check(nm['alt'] == new_blocks - 1 and nm['last'] == new_blocks - 2 - eb,
      f'MyeOS disk: ends at {new_blocks - 1}, last usable {new_blocks - 2 - eb}')
hm, hn = bytearray(m['h']), bytearray(nm['h'])
for buf in (hm, hn):
    buf[16:20] = b'\0' * 4; buf[32:40] = b'\0' * 8; buf[48:56] = b'\0' * 8; buf[88:92] = b'\0' * 4
check(hm == hn, 'MyeOS disk: other header fields unchanged')
em, en = entries(m), entries(nm)
used = sorted((k for k, e in enumerate(em) if e[:16] != b'\0' * 16), key=lambda k: struct.unpack_from('<Q', em[k], 32)[0])
p2 = used[-1]
check(len(used) == 2 and [k for k in range(len(em)) if em[k] != en[k]] == [p2], f'MyeOS disk: only partition {p2 + 1} changed')
check(em[p2][:40] == en[p2][:40] and em[p2][48:] == en[p2][48:], f'MyeOS disk partition {p2 + 1}: only its end changed')
check(struct.unpack_from('<Q', en[p2], 40)[0] == nm['last'], f'MyeOS disk partition {p2 + 1}: runs to the new end')
mbr_old, mbr_new = f8[:512], file_rd(new_ud)(0, 512)
check(struct.unpack_from('<I', mbr_new, 446 + 12)[0] == min(new_blocks - 1, 0xFFFFFFFF), 'MyeOS disk: protective MBR size')
check(mbr_old[:458] == mbr_new[:458] and mbr_old[462:] == mbr_new[462:], 'MyeOS disk: rest of the protective MBR unchanged')

print('ALL CHECKS PASSED' if not fails else f'{len(fails)} CHECKS FAILED')
sys.exit(1 if fails else 0)
