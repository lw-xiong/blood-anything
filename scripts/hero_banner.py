#!/usr/bin/env python3
"""Render the 1600x520 Blood Anything README banner."""

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H, S = 1600, 520, 2
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "assets" / "banner.png"
SCRATCH = Path("/home/lwx/.ciel/cache/scratch/blood-mp4-research")

BG = (8, 10, 15)
INK = (244, 245, 247)
MUTED = (140, 150, 168)
DIM = (86, 95, 112)
RED = (230, 57, 70)
DARK_RED = (109, 30, 43)
TEAL = (127, 224, 195)

F_XB = "/usr/share/fonts/TTF/JetBrainsMonoNerdFont-ExtraBold.ttf"
F_B = "/usr/share/fonts/TTF/JetBrainsMonoNerdFont-Bold.ttf"
F_SB = "/usr/share/fonts/TTF/JetBrainsMonoNerdFont-SemiBold.ttf"
F_R = "/usr/share/fonts/TTF/JetBrainsMonoNerdFont-Regular.ttf"


def font(path, size):
    return ImageFont.truetype(path, int(size * S))


_f = {}


def T(d, x, y, text, fpath, size, fill, anchor="la"):
    key = (fpath, size)
    if key not in _f:
        _f[key] = font(fpath, size)
    d.text((int(x * S), int(y * S)), text, font=_f[key], fill=fill, anchor=anchor)


def line(d, pts, fill, width=1, joint=None):
    d.line([(int(x * S), int(y * S)) for x, y in pts], fill=fill, width=max(1, int(width * S)), joint=joint)


def ring(d, cx, cy, r, fill, width=1, start=0, end=360):
    box = [int((cx - r) * S), int((cy - r) * S), int((cx + r) * S), int((cy + r) * S)]
    d.arc(box, start=start, end=end, fill=fill, width=max(1, int(width * S)))


def render():
    img = Image.new("RGB", (W * S, H * S), BG)
    d = ImageDraw.Draw(img)

    # grid
    for x in range(0, W + 1, 40):
        line(d, [(x, 0), (x, H)], (13, 16, 23) if (x // 40) % 4 else (17, 21, 29))
    for y in range(0, H + 1, 40):
        line(d, [(0, y), (W, y)], (13, 16, 23) if (y // 40) % 4 else (17, 21, 29))

    # radial glows: red behind mascot, faint teal accent
    glow = Image.new("RGB", (W * S, H * S), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for r in range(420, 0, -12):
        t = 1 - r / 420
        col = (int(60 * t * 0.55), int(13 * t * 0.55), int(20 * t * 0.55))
        cx, cy = 1310 * S, 260 * S
        rr = int(r * S)
        gd.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=col)
    img = Image.blend(img, glow, 0.65)
    d = ImageDraw.Draw(img)

    # right technical rings
    cx, cy = 1340, 255
    ring(d, cx, cy, 190, (42, 48, 62), 1)
    ring(d, cx, cy, 168, (54, 25, 33), 2)
    ring(d, cx, cy, 168, RED, 3, 208, 268)
    ring(d, cx, cy, 202, (26, 31, 42), 1)
    for ang in range(0, 360, 30):
        import math
        a = math.radians(ang)
        r0, r1 = (194, 202)
        line(d, [(cx + math.cos(a) * r0, cy + math.sin(a) * r0), (cx + math.cos(a) * r1, cy + math.sin(a) * r1)], (82, 40, 52) if ang % 90 else RED, 1)

    # mascot
    mascot = SCRATCH / "banner-mascot.png"
    subprocess.run(["rsvg-convert", "-w", str(274 * S), "-h", str(320 * S), str(ROOT / "docs/assets/mascot.svg"), "-o", str(mascot)], check=True)
    m = Image.open(mascot).convert("RGBA")
    # drop shadow
    shade = Image.new("RGBA", m.size, (0, 0, 0, 0))
    alpha = m.split()[3].point(lambda v: int(v * 0.35))
    shade.putalpha(alpha)
    img.paste(shade, (int((cx - 4) * S - m.width / 2), int(101 * S)), shade)
    img.paste(m, (int(cx * S - m.width / 2), int(92 * S)), m)
    d = ImageDraw.Draw(img)

    # top micro
    d.rectangle([72 * S, 56 * S, 80 * S, 64 * S], fill=RED)
    T(d, 94, 52, "TRANSLATE / VERIFY", F_SB, 17, MUTED)

    # wordmark
    big = 126
    T(d, 68, 126, "BLOOD", F_XB, big, RED)
    off = font(F_XB, big).getlength("BLOOD ") / S
    T(d, 68 + off, 126, "ANYTHING", F_XB, big, INK)

    # tagline + copy
    T(d, 76, 306, "Port code. Preserve behavior.", F_B, 35, INK)
    T(d, 78, 360, "Translate supported functions into Blood, then replay-check", F_R, 22, MUTED)
    T(d, 78, 392, "every recorded case against the original.", F_R, 22, MUTED)

    # bottom proof row
    line(d, [(76, 446), (1112, 446)], (52, 25, 33), 1)
    line(d, [(76, 446), (280, 446)], RED, 2)
    T(d, 76, 474, "12 LANGUAGES", F_SB, 19, RED)
    T(d, 246, 474, "/ ONE COMMAND", F_SB, 19, INK)
    T(d, 430, 474, "/ REPLAY-TESTED", F_SB, 19, TEAL)
    T(d, 1528, 474, "github.com/lw-xiong/blood-anything", F_R, 16, (124, 134, 152), "ra")

    out = img.resize((W, H), Image.Resampling.LANCZOS)
    out.save(OUT, optimize=True)
    print("wrote", OUT, OUT.stat().st_size, out.size)


if __name__ == "__main__":
    render()
