#!/usr/bin/env python3
# Independent check for myeos-slot's tests: GPT disk images (sparse copies of the phone's LUNs) are parsed
# without myeos-slot's code. Every image's two copies must be valid (signatures, header and entry CRCs, the
# copies identical); with a second directory, every changed field of every partition entry is listed.
#
#   gpt-check.py make SAVE_DIR IMG_DIR     sparse images from gpt-read.py's saved regions (sdX-primary.bin...)
#   gpt-check.py check IMG_DIR             validate every image
#   gpt-check.py diff OLD_DIR NEW_DIR      validate both, list what changed
import json, os, struct, sys, uuid, zlib

BS = 4096
INACTIVE = '77036cd4-03d5-42bb-8ed1-37e5a88baa34'

def tables(path):
    with open(path, 'rb') as f:
        def rd(off, n):
            f.seek(off); return f.read(n)
        out = []
        h = rd(BS, BS)
        for which in ('primary', 'backup'):
            assert h[:8] == b'EFI PART', f'{path} {which}: no signature'
            hsz, hcrc = struct.unpack_from('<II', h, 12)
            my, alt = struct.unpack_from('<QQ', h, 24)
            pe, n, esz, pcrc = struct.unpack_from('<QIII', h, 72)
            hh = bytearray(h[:hsz]); hh[16:20] = b'\0' * 4
            assert zlib.crc32(hh) == hcrc, f'{path} {which}: header CRC'
            arr = rd(pe * BS, n * esz)
            assert zlib.crc32(arr) == pcrc, f'{path} {which}: entries CRC'
            out.append((h[:hsz], arr, esz))
            if which == 'primary':
                assert my == 1
                h = rd(alt * BS, BS)
        assert out[0][1] == out[1][1], f'{path}: primary and backup entries differ'
        return out

def entries(arr, esz):
    d = {}
    for i in range(len(arr) // esz):
        e = arr[i*esz:(i+1)*esz]
        if e[:16] == b'\0' * 16: continue
        d[e[56:128].decode('utf-16-le').rstrip('\0')] = e
    return d

def guid(b): return str(uuid.UUID(bytes_le=bytes(b)))

def imgs(d): return sorted(x for x in os.listdir(d) if x.startswith('sd') and x.endswith('.img'))

cmd = sys.argv[1]
if cmd == 'make':
    save, out = sys.argv[2], sys.argv[3]
    os.makedirs(out, exist_ok=True)
    for f in sorted(os.listdir(save)):
        if not f.endswith('-info.json'): continue
        name = f[:-len('-info.json')]
        info = json.load(open(os.path.join(save, f)))
        assert info['block'] == BS
        p = os.path.join(out, name + '.img')
        with open(p, 'wb') as o:
            o.truncate(info['blocks'] * BS)
            o.seek(0); o.write(open(os.path.join(save, name + '-primary.bin'), 'rb').read())
            o.seek(info['backup_array_lba'] * BS); o.write(open(os.path.join(save, name + '-backup.bin'), 'rb').read())
        tables(p)
        print('made', p)
elif cmd == 'check':
    for f in imgs(sys.argv[2]):
        tables(os.path.join(sys.argv[2], f))
    print('valid:', ' '.join(imgs(sys.argv[2])))
elif cmd == 'diff':
    a, b = sys.argv[2], sys.argv[3]
    assert imgs(a) == imgs(b)
    for f in imgs(a):
        (ha, aa, esz), _ = tables(os.path.join(a, f))
        (hb, ab, _), _ = tables(os.path.join(b, f))
        # header fields other than the two CRCs must not change
        if bytearray(ha[:16]) + ha[20:88] != bytearray(hb[:16]) + hb[20:88]:
            print(f'{f}: HEADER FIELDS CHANGED')
        ea, eb = entries(aa, esz), entries(ab, esz)
        assert ea.keys() == eb.keys(), f'{f}: partitions differ'
        for nm in sorted(ea):
            x, y = ea[nm], eb[nm]
            if x == y: continue
            ch = []
            if x[0:16] != y[0:16]: ch.append(f'type {guid(x[0:16])[:8]} -> {guid(y[0:16])[:8]}')
            if x[54] != y[54]: ch.append(f'ab 0x{x[54]:02x} -> 0x{y[54]:02x}')
            rest = [i for i in range(len(x)) if x[i] != y[i] and not (i < 16 or i == 54)]
            if rest: ch.append(f'OTHER BYTES CHANGED at {rest}')
            print(f'{f} {nm}: ' + ', '.join(ch))
    print('both valid')
