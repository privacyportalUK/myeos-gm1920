#!/usr/bin/env python3
# Read-only: prints every LUN's GPT (both copies), checks CRCs, lists A/B pairs with type GUIDs and the A/B
# attribute byte, and optionally saves the raw GPT regions. Usage: gpt-read.py [save-dir]
import os, struct, sys, zlib, glob, json, uuid

def guid(b): return str(uuid.UUID(bytes_le=bytes(b)))

def read(dev, off, n):
    with open(dev, 'rb') as f:
        f.seek(off); return f.read(n)

def table(dev, bs, lba):
    h = read(dev, lba * bs, bs)
    sig, rev, hsz, hcrc = h[0:8], *struct.unpack_from('<III', h, 8)
    cur, bak, first, last = struct.unpack_from('<QQQQ', h, 24)
    pe_lba, n, esz, pcrc = struct.unpack_from('<QIII', h, 72)
    hh = bytearray(h[:hsz]); hh[16:20] = b'\0\0\0\0'
    arr = read(dev, pe_lba * bs, n * esz)
    return dict(sig=sig, hcrc_ok=zlib.crc32(hh) == hcrc, pcrc_ok=zlib.crc32(arr) == pcrc, cur=cur, bak=bak,
                pe_lba=pe_lba, n=n, esz=esz, arr=arr, hdr=h)

out = {}
save = sys.argv[1] if len(sys.argv) > 1 else None
for dev in sorted(glob.glob('/dev/sd[a-z]')):
    name = os.path.basename(dev)
    bs = int(open(f'/sys/block/{name}/queue/logical_block_size').read())
    nblk = int(open(f'/sys/block/{name}/size').read()) * 512 // bs
    p = table(dev, bs, 1)
    if p['sig'] != b'EFI PART':
        print(f'{name}: no GPT'); continue
    b = table(dev, bs, p['bak'])
    ents = {}
    for i in range(p['n']):
        e, eb = p['arr'][i*p['esz']:(i+1)*p['esz']], b['arr'][i*b['esz']:(i+1)*b['esz']]
        if e[:16] == b'\0'*16: continue
        nm = e[56:128].decode('utf-16-le').rstrip('\0')
        ents[nm] = dict(idx=i, type=guid(e[0:16]), attr=struct.unpack_from('<Q', e, 48)[0], ab=e[54],
                        ab_bak=eb[54], same=(e == eb))
    print(f'== {name}: block {bs}, {nblk} blocks, {len(ents)} partitions, primary hdr/arr CRC '
          f'{p["hcrc_ok"]}/{p["pcrc_ok"]}, backup at {p["bak"]} hdr/arr CRC {b["hcrc_ok"]}/{b["pcrc_ok"]}, '
          f'backup array at {b["pe_lba"]}, entries identical: {all(x["same"] for x in ents.values())}')
    for nm in sorted(ents):
        if nm.endswith('_a') and nm[:-2] + '_b' in ents:
            a, bb = ents[nm], ents[nm[:-2] + '_b']
            print(f'   {nm[:-2]:16s} A ab=0x{a["ab"]:02x}/{a["ab_bak"]:02x} {a["type"]}   '
                  f'B ab=0x{bb["ab"]:02x}/{bb["ab_bak"]:02x} {bb["type"]}')
    if save:
        os.makedirs(save, exist_ok=True)
        with open(f'{save}/{name}-primary.bin', 'wb') as f: f.write(read(dev, 0, (p['pe_lba'] * bs) + p['n'] * p['esz']))
        with open(f'{save}/{name}-backup.bin', 'wb') as f:
            f.write(read(dev, b['pe_lba'] * bs, (p['bak'] - b['pe_lba'] + 1) * bs))
        with open(f'{save}/{name}-info.json', 'w') as f:
            json.dump(dict(block=bs, blocks=nblk, primary_array_lba=p['pe_lba'], backup_array_lba=b['pe_lba'],
                           backup_header_lba=p['bak']), f)
for f in glob.glob('/sys/devices/platform/soc@0/*ufshc*/attributes/boot_lun_enabled') + \
         glob.glob('/sys/bus/platform/devices/*ufshc*/attributes/boot_lun_enabled'):
    print('boot_lun_enabled', f, open(f).read().strip()); break
print('cmdline slot:', [w for w in open('/proc/cmdline').read().split() if 'slot' in w])
