"""Minimal reader and writer for flattened device trees, enough to inspect a
tree and change a few properties without dtc. Used by the 5G bring-up tools.

    root = parse(blob)                     # Node tree
    node = root.get("soc@0/pcie@1c08000")  # by path
    node.props["status"] = b"okay\0"
    blob2 = serialize(root, blob)
"""
import struct

class Node:
    def __init__(self, name, parent=None):
        self.name, self.parent, self.props, self.children = name, parent, {}, []
    def path(self):
        parts = []; n = self
        while n is not None and n.parent is not None:
            parts.append(n.name); n = n.parent
        return "/" + "/".join(reversed(parts))
    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()
    def get(self, rel):
        n = self
        for part in [p for p in rel.split("/") if p]:
            n = next((c for c in n.children if c.name == part or c.name.split("@")[0] == part), None)
            if n is None: return None
        return n

def parse(blob):
    magic, total, off_struct, off_strings = struct.unpack(">IIII", blob[:16])
    assert magic == 0xD00DFEED
    strings = blob[off_strings:]
    def s(off):
        return strings[off:strings.index(b"\0", off)].decode()
    p = off_struct; root = None; cur = None
    while True:
        tok = struct.unpack(">I", blob[p:p + 4])[0]; p += 4
        if tok == 1:
            e = blob.index(b"\0", p); name = blob[p:e].decode(); p = (e + 4) & ~3
            n = Node(name, cur)
            if cur is None: root = n
            else: cur.children.append(n)
            cur = n
        elif tok == 2:
            cur = cur.parent
            if cur is None: break
        elif tok == 3:
            ln, nameoff = struct.unpack(">II", blob[p:p + 8]); p += 8
            cur.props[s(nameoff)] = blob[p:p + ln]; p = (p + ln + 3) & ~3
        elif tok == 4: pass
        elif tok == 9: break
    return root

def find_fdts(blob):
    out = []; i = 0
    while True:
        i = blob.find(b"\xd0\x0d\xfe\xed", i)
        if i < 0: break
        total = struct.unpack(">I", blob[i + 4:i + 8])[0]
        if 0x100 < total < 8 << 20 and i + total <= len(blob):
            try:
                parse(blob[i:i + total]); out.append((i, total)); i += total; continue
            except Exception: pass
        i += 4
    return out

def cells(v):
    return list(struct.unpack(">%dI" % (len(v) // 4), v[:len(v) // 4 * 4]))

def show(v):
    if not v: return "<empty>"
    if v[-1:] == b"\0" and all(32 <= c < 127 or c == 0 for c in v) and v.strip(b"\0"):
        return " | ".join(repr(x.decode()) for x in v[:-1].split(b"\0"))
    if len(v) % 4 == 0:
        return "<" + " ".join("%#x" % c for c in cells(v)[:24]) + (" ..." if len(v) > 96 else "") + ">"
    return v.hex()


def serialize(root, orig):
    """Write a tree back as a flattened device tree, keeping the original's
    memory reservation block, boot cpu and version fields."""
    magic, total, off_struct, off_strings, off_rsv, version, last_comp, boot_cpu, size_strings, size_struct = struct.unpack(">10I", orig[:40])
    # memory reservation block: pairs of u64 up to a zero pair
    p = off_rsv; rsv = b""
    while True:
        pair = orig[p:p + 16]; rsv += pair; p += 16
        if pair == b"\0" * 16: break
    strings = bytearray(); offs = {}
    def stroff(name):
        if name not in offs:
            offs[name] = len(strings); strings.extend(name.encode() + b"\0")
        return offs[name]
    out = bytearray()
    def pad():
        while len(out) % 4: out.append(0)
    def emit(n):
        out.extend(struct.pack(">I", 1)); out.extend(n.name.encode() + b"\0"); pad()
        for k, v in n.props.items():
            out.extend(struct.pack(">III", 3, len(v), stroff(k))); out.extend(v); pad()
        for c in n.children: emit(c)
        out.extend(struct.pack(">I", 2))
    emit(root); out.extend(struct.pack(">I", 9))
    hdr = 40
    o_rsv = hdr; o_struct = o_rsv + len(rsv); o_strings = o_struct + len(out)
    total = o_strings + len(strings)
    header = struct.pack(">10I", 0xD00DFEED, total, o_struct, o_strings, o_rsv, 17, 16, boot_cpu, len(strings), len(out))
    return header + rsv + bytes(out) + bytes(strings)
