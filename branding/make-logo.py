#!/usr/bin/env python3
"""Render the MyeOS logo and its boot animation.

    make-logo.py <output directory>

Writes:
    plymouth/intro-N.png, plymouth/loop-N.png     frames for the boot splash
    myeos-logo.png, myeos-mark.png                still images (transparent)
    myeos-logo.svg, myeos-mark.svg                the same as vectors
    myeos-boot.gif                                preview of the animation

The mark is a lowercase "m" made of two arches inside a ring. In the animation
the "m" draws itself, the ring and the name fade in, and a light then orbits
the ring for as long as the system is starting.

Needs Pillow. The geometry below is the single source for every output.
"""
import math
import os
import sys

from PIL import Image, ImageDraw, ImageFont

W, H = 640, 760            # frame size in pixels
SS = 3                     # supersampling factor
CX, CY = 320, 300          # centre of the ring
R = 190                    # ring radius
STROKE = 22
FG = (255, 255, 255)
DIM = (62, 66, 72)
ACCENT = (86, 214, 160)    # the orbiting light
BG = (0, 0, 0)
FPS = 30
INTRO_FRAMES = 36
LOOP_FRAMES = 48

# The "m": three stems and two arches, as one pen path.
ARCH = 52.5
TOP, BASE = 282, 388
X0, X1, X2 = CX - 2 * ARCH, CX, CX + 2 * ARCH

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/ubuntu/UbuntuSans[wdth,wght].ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-ExtraLight.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def m_path(step=1.5):
    """Points along the "m", in drawing order, as two pen strokes."""
    def arch(xa):
        cx = xa + ARCH
        n = max(8, int(math.pi * ARCH / step))
        return [(cx - ARCH * math.cos(math.pi * i / n),
                 TOP - ARCH * math.sin(math.pi * i / n)) for i in range(n + 1)]

    def line(x, ya, yb):
        n = max(2, int(abs(yb - ya) / step))
        return [(x, ya + (yb - ya) * i / n) for i in range(n + 1)]

    first = line(X0, BASE, TOP) + arch(X0) + line(X1, TOP, BASE)
    second = arch(X1) + line(X2, TOP, BASE)
    return first, second


def draw_polyline(d, pts, colour, width):
    # Stamp discs along the path: the points are close enough together that
    # this gives a clean round-capped stroke without the notches line joins leave.
    r = width * SS / 2
    for x, y in pts:
        d.ellipse((x * SS - r, y * SS - r, x * SS + r, y * SS + r), fill=colour)


def draw_m(d, progress, colour=FG):
    first, second = m_path()
    total = len(first) + len(second)
    n = int(total * max(0.0, min(1.0, progress)))
    draw_polyline(d, first[:min(n, len(first))], colour, STROKE)
    if n > len(first):
        draw_polyline(d, second[:n - len(first)], colour, STROKE)


def draw_arc(d, start_deg, sweep_deg, colour, width=STROKE):
    """Arc on the ring; angles clockwise from 12 o'clock, round ends."""
    n = max(2, int(abs(sweep_deg) / 1.5))
    pts = []
    for i in range(n + 1):
        a = math.radians(start_deg + sweep_deg * i / n - 90)
        pts.append((CX + R * math.cos(a), CY + R * math.sin(a)))
    draw_polyline(d, pts, colour, width)


def blend(c1, c2, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a + (b - a) * t)) for a, b in zip(c1, c2))


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def load_font(size):
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            f = ImageFont.truetype(path, size)
            try:
                f.set_variation_by_axes([100, 300])
            except Exception:
                pass
            return f
    return ImageFont.load_default()


def draw_wordmark(img, opacity, colour=FG):
    """ "MyeOS" under the mark, letter-spaced, "OS" dimmer."""
    if opacity <= 0:
        return
    font = load_font(74 * SS)
    text, track = "MyeOS", 14 * SS
    widths = [font.getlength(c) for c in text]
    total = sum(widths) + track * (len(text) - 1)
    x = W * SS / 2 - total / 2
    y = 598 * SS
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for i, c in enumerate(text):
        shade = colour if i < 3 else blend(colour, (150, 156, 164), 1.0)
        d.text((x, y), c, font=font, fill=shade + (int(255 * opacity),))
        x += widths[i] + track
    img.alpha_composite(layer)


def frame(m_progress=1.0, ring=1.0, word=1.0, orbit=None, transparent=False,
          with_word=True):
    img = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0) if transparent else BG + (255,))
    d = ImageDraw.Draw(img)
    if ring > 0:
        base = DIM if not transparent else (150, 156, 164)
        colour = blend(BG, base, ring) if not transparent else base
        draw_arc(d, 0, 360, colour)
    if orbit is not None:
        # a comet: bright head, tail fading into the ring
        tail = 110
        for k in range(22, 0, -1):
            a = orbit - tail * k / 22
            draw_arc(d, a, tail / 22 + 1.5, blend(DIM, ACCENT, (1 - k / 22) ** 1.6))
        draw_arc(d, orbit, 4, blend(ACCENT, FG, 0.35))
    draw_m(d, m_progress)
    if with_word:
        draw_wordmark(img, word)
    out = img.resize((W, H), Image.LANCZOS)
    return out if transparent else out.convert("RGB")


def intro_frame(i):
    t = i / (INTRO_FRAMES - 1)
    return frame(m_progress=ease(t / 0.62),
                 ring=ease((t - 0.35) / 0.5),
                 word=ease((t - 0.55) / 0.45))


def loop_frame(i):
    return frame(orbit=360.0 * i / LOOP_FRAMES)


def svg(with_word):
    h = H if with_word else 600
    d = (f"M{X0} {BASE} V{TOP} A{ARCH} {ARCH} 0 0 1 {X1} {TOP} V{BASE} "
         f"M{X1} {TOP} A{ARCH} {ARCH} 0 0 1 {X2} {TOP} V{BASE}")
    word = ""
    if with_word:
        word = (f'<text x="{W / 2}" y="668" text-anchor="middle" font-family="Ubuntu Sans, Inter, sans-serif" '
                f'font-weight="300" font-size="74" letter-spacing="14" fill="currentColor">Mye'
                f'<tspan opacity="0.6">OS</tspan></text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {h}" width="{W}" height="{h}">'
            f'<circle cx="{CX}" cy="{CY}" r="{R}" fill="none" stroke="currentColor" stroke-opacity="0.45" stroke-width="{STROKE}"/>'
            f'<path d="{d}" fill="none" stroke="currentColor" stroke-width="{STROKE}" stroke-linecap="round" stroke-linejoin="round"/>'
            f'{word}</svg>\n')


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "out"
    os.makedirs(os.path.join(out, "plymouth"), exist_ok=True)
    intro = [intro_frame(i) for i in range(INTRO_FRAMES)]
    loop = [loop_frame(i) for i in range(LOOP_FRAMES)]
    for i, im in enumerate(intro):
        im.save(os.path.join(out, "plymouth", "intro-%d.png" % i), optimize=True)
    for i, im in enumerate(loop):
        im.save(os.path.join(out, "plymouth", "loop-%d.png" % i), optimize=True)
    frame(transparent=True).save(os.path.join(out, "myeos-logo.png"), optimize=True)
    frame(transparent=True, with_word=False).crop((0, 0, W, 600)).save(
        os.path.join(out, "myeos-mark.png"), optimize=True)
    open(os.path.join(out, "myeos-logo.svg"), "w").write(svg(True))
    open(os.path.join(out, "myeos-mark.svg"), "w").write(svg(False))
    small = [im.resize((W // 2, H // 2), Image.LANCZOS) for im in intro + loop * 2]
    small[0].save(os.path.join(out, "myeos-boot.gif"), save_all=True, append_images=small[1:],
                  duration=int(1000 / FPS), loop=0, optimize=True)
    print("wrote", INTRO_FRAMES, "intro and", LOOP_FRAMES, "loop frames to", out)


if __name__ == "__main__":
    main()
