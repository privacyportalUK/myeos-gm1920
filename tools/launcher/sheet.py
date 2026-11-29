#!/usr/bin/python3
"""Put screenshots side by side: sheet.py OUT.png Y0 WIDTH IN.png [IN.png ...]
Each is cut from Y0 (device pixels) down to the bottom and scaled to WIDTH."""
import sys
import gi
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf

out, y0, w = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
pad = 16
tiles = []
for path in sys.argv[4:]:
    p = GdkPixbuf.Pixbuf.new_from_file(path)
    p = p.new_subpixbuf(0, y0, p.get_width(), p.get_height() - y0)
    p = p if p.get_has_alpha() else p.add_alpha(False, 0, 0, 0)
    tiles.append(p.scale_simple(w, round(p.get_height() * w / p.get_width()), GdkPixbuf.InterpType.BILINEAR))
H = max(t.get_height() for t in tiles) + 2 * pad
W = len(tiles) * (w + pad) + pad
sheet = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, W, H)
sheet.fill(0x5a5d66ff)
x = pad
for t in tiles:
    t.copy_area(0, 0, t.get_width(), t.get_height(), sheet, x, pad)
    x += w + pad
sheet.savev(out, "png", [], [])
print(out, W, H)
