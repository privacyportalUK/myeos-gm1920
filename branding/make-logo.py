#!/usr/bin/env python3
"""Render the MyeOS logo, its boot animation and the wallpaper.

    make-logo.py <output directory>

Writes:
    plymouth/intro-N.png, plymouth/loop-N.png  frames of the mark for the boot splash
    plymouth/word.png                          the name, faded in by the splash script
    myeos-bootlogo.png                         1440x3120, the bootloader's logo: the loop's first
                                               frame and the name, centred where the splash puts
                                               them, at 80 % (see below)
    myeos-logo.png, myeos-mark.png             still images (transparent)
    myeos-logo.svg, myeos-mark.svg             the same as vectors
    myeos-wallpaper.png                        1440x3120 wallpaper
    myeos-boot.gif                             preview of the animation

The mark is a lowercase "m" made of two arches inside a ring. In the boot
animation the "m" draws itself while two rings fade in around it, turning in
three dimensions like a gyroscope: the pale ring about a tilted horizontal
axis, the green ring about the vertical one. The pale ring looks the same
after half a turn (its axis lies in its plane), the green one, tilted towards
the viewer first, only after a full turn, so the loop is a full turn (4 s):
with half a turn the green ring jumped back by twice its tilt at every
repeat.

Needs Pillow and numpy. The geometry below is the single source for every output.
"""
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

SS = 3                      # supersampling factor
FG = (255, 255, 255)
ACCENT = (86, 214, 160)
BG = (0, 0, 0)

# --- still logo (640 x 760) -------------------------------------------------
W, H = 640, 760
CX, CY = 320, 300
R = 190
STROKE = 22
ARCH = 52.5
TOP, BASE = 282, 388

# --- animation (one frame per splash refresh, 50 a second) -------------------
FPS = 50
INTRO_FRAMES = 50
LOOP_FRAMES = 200
STEP = math.pi / 100        # the rings' angle per frame: a full turn in LOOP_FRAMES
A = 560                     # animation frame is A x A, centre at A/2
R_OUTER = 232
R_INNER = 186
CAMERA = 1500.0             # distance of the eye, for a little perspective
TILT = math.radians(18)     # the outer ring's axis is tilted this far

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/ubuntu/UbuntuSans[wdth,wght].ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-ExtraLight.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def blend(c1, c2, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a + (b - a) * t)) for a, b in zip(c1, c2))


def m_points(cx, cy, step=1.5):
    """Points along the "m" around (cx, cy), in drawing order."""
    top, base = cy - 18, cy + 88
    x0, x1, x2 = cx - 2 * ARCH, cx, cx + 2 * ARCH

    def arch(xa):
        c = xa + ARCH
        n = max(8, int(math.pi * ARCH / step))
        return [(c - ARCH * math.cos(math.pi * i / n),
                 top - ARCH * math.sin(math.pi * i / n)) for i in range(n + 1)]

    def line(x, ya, yb):
        n = max(2, int(abs(yb - ya) / step))
        return [(x, ya + (yb - ya) * i / n) for i in range(n + 1)]

    return line(x0, base, top) + arch(x0) + line(x1, top, base) + arch(x1) + line(x2, top, base)


def stamp(d, x, y, width, colour):
    r = width * SS / 2
    d.ellipse((x * SS - r, y * SS - r, x * SS + r, y * SS + r), fill=colour)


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


def wordmark(width, height, size=74, colour=FG):
    """ "MyeOS", letter-spaced, "OS" dimmer, on transparent."""
    img = Image.new("RGBA", (width * SS, height * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    font = load_font(size * SS)
    text, track = "MyeOS", 14 * SS
    widths = [font.getlength(c) for c in text]
    x = width * SS / 2 - (sum(widths) + track * (len(text) - 1)) / 2
    box = font.getbbox("MyeOS")
    y = height * SS / 2 - (box[1] + box[3]) / 2
    for i, c in enumerate(text):
        d.text((x, y), c, font=font, fill=(colour if i < 3 else (150, 156, 164)) + (255,))
        x += widths[i] + track
    return img.resize((width, height), Image.LANCZOS)


# --- still images ------------------------------------------------------------

def still(with_word=True):
    img = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i in range(241):
        a = 2 * math.pi * i / 240
        stamp(d, CX + R * math.cos(a), CY + R * math.sin(a), STROKE, (150, 156, 164))
    for x, y in m_points(CX, CY):
        stamp(d, x, y, STROKE, FG)
    img = img.resize((W, H), Image.LANCZOS)
    if with_word:
        img.alpha_composite(wordmark(W, 120), (0, 584))
    return img


def svg(with_word):
    h = H if with_word else 600
    x0, x1, x2 = CX - 2 * ARCH, CX, CX + 2 * ARCH
    d = (f"M{x0} {BASE} V{TOP} A{ARCH} {ARCH} 0 0 1 {x1} {TOP} V{BASE} "
         f"M{x1} {TOP} A{ARCH} {ARCH} 0 0 1 {x2} {TOP} V{BASE}")
    word = ""
    if with_word:
        word = (f'<text x="{W / 2}" y="668" text-anchor="middle" font-family="Ubuntu Sans, Inter, sans-serif" '
                f'font-weight="300" font-size="74" letter-spacing="14" fill="currentColor">Mye'
                f'<tspan opacity="0.6">OS</tspan></text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {h}" width="{W}" height="{h}">'
            f'<circle cx="{CX}" cy="{CY}" r="{R}" fill="none" stroke="currentColor" stroke-opacity="0.45" stroke-width="{STROKE}"/>'
            f'<path d="{d}" fill="none" stroke="currentColor" stroke-width="{STROKE}" stroke-linecap="round" stroke-linejoin="round"/>'
            f'{word}</svg>\n')


# --- animation ---------------------------------------------------------------

def ring_points(radius, turn_x, turn_y, roll, n=260):
    """A circle in the screen plane, turned about X, then Y, then rolled about Z.

    Returns (x, y, z) per point; z > 0 is towards the viewer.
    """
    out = []
    cx, sx = math.cos(turn_x), math.sin(turn_x)
    cy, sy = math.cos(turn_y), math.sin(turn_y)
    cz, sz = math.cos(roll), math.sin(roll)
    for i in range(n):
        t = 2 * math.pi * i / n
        x, y, z = radius * math.cos(t), radius * math.sin(t), 0.0
        y, z = y * cx - z * sx, y * sx + z * cx
        x, z = x * cy + z * sy, -x * sy + z * cy
        x, y = x * cz - y * sz, x * sz + y * cz
        out.append((x, y, z))
    return out


def anim_frame(phase, m_progress=1.0, rings=1.0):
    """One frame of the mark. phase is the rings' angle; 2 pi is one loop."""
    c = A / 2
    discs = []   # (z, x, y, width, colour)

    if rings > 0:
        for radius, pts, bright, dim, width in (
                (R_OUTER, ring_points(R_OUTER, phase, 0.0, TILT), (236, 240, 245), (70, 76, 84), 13),
                (R_INNER, ring_points(R_INNER, 0.35, -phase + 1.0, 0.0), ACCENT, (22, 74, 58), 11)):
            for x, y, z in pts:
                depth = (z / radius + 1) / 2            # 0 far .. 1 near
                scale = CAMERA / (CAMERA - z)
                colour = blend(BG, blend(dim, bright, depth ** 1.3), rings)
                discs.append((z, c + x * scale, c + y * scale, width * scale * (0.8 + 0.4 * depth), colour))

    pts = m_points(c, c - 35)
    for x, y in pts[:int(len(pts) * max(0.0, min(1.0, m_progress)))]:
        discs.append((0.0, x, y, STROKE, FG))

    img = Image.new("RGB", (A * SS, A * SS), BG)
    d = ImageDraw.Draw(img)
    for _, x, y, width, colour in sorted(discs, key=lambda q: q[0]):
        stamp(d, x, y, width, colour)
    return img.resize((A, A), Image.LANCZOS)


def intro_frame(i):
    t = i / INTRO_FRAMES
    phase = STEP * (i - INTRO_FRAMES)                      # runs into loop frame 0
    return anim_frame(phase, m_progress=ease(t / 0.7), rings=ease((t - 0.25) / 0.75))


def loop_frame(i):
    return anim_frame(STEP * i)


# --- wallpaper ---------------------------------------------------------------

def wallpaper(w=1440, h=3120):
    """Near-black, a soft green glow low on the screen and a few wide arcs."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    base = np.zeros((h, w, 3), np.float32)
    top, bottom = np.array([9, 10, 13], np.float32), np.array([13, 18, 20], np.float32)
    base += top + (bottom - top) * (yy / h)[..., None]
    for cx, cy, radius, colour, gain in ((w * 0.78, h * 0.80, 1500, (40, 150, 110), 0.34),
                                         (w * 0.10, h * 0.30, 1200, (40, 70, 130), 0.20)):
        dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / radius
        base += np.array(colour, np.float32) * (np.clip(1 - dist, 0, 1) ** 2.2 * gain)[..., None]
    img = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8), "RGB").convert("RGBA")

    arcs = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(arcs)
    for radius, alpha in ((620, 26), (900, 18), (1220, 12), (1600, 8)):
        cx, cy = w * 0.78, h * 0.80
        d.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), outline=(190, 235, 215, alpha), width=5)
    img.alpha_composite(arcs.filter(ImageFilter.GaussianBlur(1.2)))
    # a little noise, so that the gradients do not band on the panel
    noise = np.random.default_rng(7).normal(0, 1.4, (h, w, 1))
    out = np.clip(np.asarray(img.convert("RGB"), np.float32) + noise, 0, 255).astype(np.uint8)
    return Image.fromarray(out, "RGB")


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "out"
    os.makedirs(os.path.join(out, "plymouth"), exist_ok=True)
    intro = [intro_frame(i) for i in range(INTRO_FRAMES)]
    loop = [loop_frame(i) for i in range(LOOP_FRAMES)]
    for i, im in enumerate(intro):
        im.save(os.path.join(out, "plymouth", "intro-%d.png" % i), optimize=True)
    for i, im in enumerate(loop):
        im.save(os.path.join(out, "plymouth", "loop-%d.png" % i), optimize=True)
    word = wordmark(520, 120)
    flat = Image.new("RGB", word.size, BG)
    flat.paste(word, mask=word.split()[3])
    flat.save(os.path.join(out, "plymouth", "word.png"), optimize=True)

    still().save(os.path.join(out, "myeos-logo.png"), optimize=True)
    still(with_word=False).crop((0, 0, W, 600)).save(os.path.join(out, "myeos-mark.png"), optimize=True)
    open(os.path.join(out, "myeos-logo.svg"), "w").write(svg(True))
    open(os.path.join(out, "myeos-mark.svg"), "w").write(svg(False))
    wallpaper().save(os.path.join(out, "myeos-wallpaper.png"), optimize=True)

    # the bootloader's logo (the LOGO partition's wqhd_plus_oneplus, written by tools/logo/oneplus-logo.py):
    # what the splash shows at the end of the intro, centred where myeos.script puts it on the 1440x3120
    # screen (the mark 60 px above the centre, the name under it), at 80 %. The partition codes a picture as
    # runs of equal bytes and the logo's slot holds 188 KB: the coloured rings, three different bytes a
    # pixel, take 220 KB at full size. For the same reason near-grey pixels are made exactly grey.
    LOGO_SCALE = 0.8
    mark = Image.new("RGB", (640, 810), BG)            # the mark at (40, 70), the name at (60, 640)
    mark.paste(loop[0], (40, 70))
    mark.paste(flat, (60, 640))
    mark = mark.resize((round(640 * LOGO_SCALE), round(810 * LOGO_SCALE)), Image.LANCZOS)
    px = mark.load()
    for y in range(mark.height):
        for x in range(mark.width):
            r, g, b = px[x, y]
            if max(r, g, b) - min(r, g, b) <= 20:
                v = (r + g + b + 1) // 3
                px[x, y] = (v, v, v)
    logo = Image.new("RGB", (1440, 3120), BG)
    mcx, mcy = 720, 1560 - 60                           # the mark's centre on the screen
    logo.paste(mark, (mcx - round(320 * LOGO_SCALE), mcy - round(350 * LOGO_SCALE)))
    logo.save(os.path.join(out, "myeos-bootlogo.png"), optimize=True)

    # preview: every other frame, half size, with the name under the mark
    frames = []
    for k, im in enumerate((intro + loop)[::2]):
        f = Image.new("RGB", (A, A + 130), BG)
        f.paste(im, (0, 0))
        if k * 2 >= 30:
            f.paste(Image.blend(Image.new("RGB", flat.size, BG), flat, min(1.0, (k * 2 - 30) / 25)), (20, A))
        frames.append(f.resize((A // 2, (A + 130) // 2), Image.LANCZOS))
    frames[0].save(os.path.join(out, "myeos-boot.gif"), save_all=True, append_images=frames[1:],
                   duration=40, loop=0, optimize=True)
    print("wrote", INTRO_FRAMES, "intro and", LOOP_FRAMES, "loop frames to", out)


if __name__ == "__main__":
    main()
