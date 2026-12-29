#!/usr/bin/env python3
"""Render the Blood Anything hero film: 1280x720, 30 fps, 20 s, silent."

Design brief
------------
Surface: Decide/Learn. One idea per shot, technical film, monospace first.
Palette: near-black #090B10, ink #F4F5F7, muted #8892A4, signal red #E63946 (single accent).
Beats:
  0-3.2   title lockup: BLOOD ANYTHING + tagline + heartbeat trace
  3.2-6.7 SAME INPUT: clamp(150, 0, 100) in Python on the left, answers on the right
  6.7-10.2 TRANSLATE: Python source -> terminal -> port.blood output, tokens highlight
  10.2-13.7 GATE: blood test rows tick on one by one, PASSED state
  13.7-17.2 ONE COMMAND: convert --json streams its three stages to a passing gate
  17.2-20.0 EVOLVE: languages counter rolls 1 -> 12, lockup, red rule
Every beat starts with the focus high-left and breathing room right; one signal per frame.
Rendered with Pillow only, encoded with ffmpeg libx264.
"""

import math
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, FPS, DURATION = 1280, 720, 60, 20.0
ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "docs" / "assets"
MP4 = OUT_DIR / "hero-film.mp4"
WEBP = OUT_DIR / "hero-film.webp"
STILL = OUT_DIR / "hero-film-still.png"
SCRATCH = Path("/home/lwx/.ciel/cache/scratch/blood-mp4-research")

BG = (9, 11, 16)
PANEL = (15, 18, 25)
PANEL_2 = (20, 24, 33)
RULE = (35, 41, 53)
INK = (244, 245, 247)
MUTED = (136, 146, 164)
RED = (230, 57, 70)
RED_DARK = (109, 30, 43)
TEAL = (127, 224, 195)

F_MONO_B = "/usr/share/fonts/TTF/JetBrainsMonoNerdFont-Bold.ttf"
F_MONO_R = "/usr/share/fonts/TTF/JetBrainsMonoNerdFont-Regular.ttf"
F_MONO_XB = "/usr/share/fonts/TTF/JetBrainsMonoNerdFont-ExtraBold.ttf"
F_MONO_SB = "/usr/share/fonts/TTF/JetBrainsMonoNerdFont-SemiBold.ttf"

_fonts = {}


def font(path, size):
    key = (path, size)
    if key not in _fonts:
        _fonts[key] = ImageFont.truetype(path, size)
    return _fonts[key]


def ease_out(t):
    return 1 - (1 - max(0.0, min(1.0, t))) ** 3


def ease_in_out(t):
    t = max(0.0, min(1.0, t))
    return 3 * t * t - 2 * t * t * t


def ramp(t, start, dur):
    return ease_out((t - start) / dur) if dur else float(t >= start)


def mix(c1, c2, p):
    p = max(0.0, min(1.0, p))
    return tuple(int(c1[i] + (c2[i] - c1[i]) * p) for i in range(3))


def fade(col, p):
    return mix(BG, col, p)


def check_p(d, cx, cy, r, p, color=TEAL, width=5):
    p = max(0.0, min(1.0, p))
    if p <= 0:
        return
    a = (cx - r * 0.55, cy)
    b = (cx - r * 0.1, cy + r * 0.45)
    c = (cx + r * 0.6, cy - r * 0.5)
    if p <= 0.45:
        q = p / 0.45
        d.line([a, (a[0] + (b[0] - a[0]) * q, a[1] + (b[1] - a[1]) * q)], fill=color, width=width)
    else:
        q = (p - 0.45) / 0.55
        d.line([a, b, (b[0] + (c[0] - b[0]) * q, b[1] + (c[1] - b[1]) * q)], fill=color, width=width, joint="curve")


def ambient(d, t):
    for i in range(26):
        sp = 3 + (i % 5)
        x = (i * 197 + t * sp * 3.1) % W
        y = (i * 113 - t * sp * 1.3) % H
        col = (18 + (i % 3) * 5, 20 + (i % 2) * 4, 27) if i % 4 else (32, 17, 22)
        d.rectangle([int(x), int(y), int(x) + 2, int(y) + 2], fill=col)


def text(draw, xy, s, f, fill=INK, anchor="la"):
    draw.text(xy, s, font=f, fill=fill, anchor=anchor)


def typed(s, t, start, cps=42):
    n = int(max(0.0, t - start) * cps)
    return s[: max(0, min(len(s), n))]


def backdrop(img):
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, H], fill=BG)
    # faint grid: 64px cells, every 4th brighter
    for x in range(0, W + 1, 64):
        d.line([(x, 0), (x, H)], fill=(14, 17, 24) if (x // 64) % 4 else (18, 22, 31))
    for y in range(0, H + 1, 64):
        d.line([(0, y), (W, y)], fill=(14, 17, 24) if (y // 64) % 4 else (18, 22, 31))
    return d


def topbar(d, num, label, accent=RED):
    text(d, (56, 46), num, font(F_MONO_B, 16), accent, "lm")
    text(d, (86, 46), label, font(F_MONO_SB, 16), MUTED, "lm")
    d.line([(56, 66), (W - 56, 66)], fill=RULE, width=1)


def bottom_url(d, t):
    text(d, (W - 56, H - 40), "github.com/lw-xiong/blood-anything", font(F_MONO_R, 15), (122, 132, 150), "rm")
    text(d, (56, H - 40), "BLOOD-ANYTHING", font(F_MONO_SB, 15), (122, 132, 150), "lm")


def slot(d, x, y, w, h, t, start, fill=PANEL, outline=RULE):
    p = ramp(t, start, 0.35)
    if p <= 0:
        return
    off = int((1 - p) * 18)
    d.rounded_rectangle([x, y + off, x + w, y + off + h], radius=10, fill=fill, outline=outline, width=1)


def check(d, cx, cy, r, color=TEAL, width=4):
    d.line([(cx - r * 0.55, cy), (cx - r * 0.1, cy + r * 0.45), (cx + r * 0.6, cy - r * 0.5)], fill=color, width=width, joint="curve")


def cross(d, cx, cy, r, color=RED, width=4):
    d.line([(cx - r * 0.45, cy - r * 0.45), (cx + r * 0.45, cy + r * 0.45)], fill=color, width=width)
    d.line([(cx + r * 0.45, cy - r * 0.45), (cx - r * 0.45, cy + r * 0.45)], fill=color, width=width)


def heartbeat_polyline(t):
    """ECG trace across the frame; flat, then a beat at beat_x(t)."""
    pts = []
    base = 520
    for x in range(56, W - 56, 4):
        y = base
        pts.append((x, y))
    return pts


def ecg_offset(dx):
    pts = [(-78, 0), (-60, 0), (-54, 9), (-41, 9), (-37, 22), (-31, 22),
           (-26, -18), (-21, -72), (-16, 44), (-11, -14), (-5, -10), (0, 0), (12, 0)]
    if dx <= pts[0][0] or dx >= pts[-1][0]:
        return 0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= dx <= x1:
            return int(y0 + (y1 - y0) * (dx - x0) / (x1 - x0))
    return 0


def beat1(img, d, t):
    """Title lockup + heartbeat."""
    topbar(d, "01", "TRANSLATE / VERIFY")
    base = 512
    bx = 640 + 470 * math.sin((t + 0.15) * 1.15)
    pts = [(x, base + ecg_offset(x - bx)) for x in range(56, W - 56, 4)]
    d.line(pts, fill=(96, 25, 36), width=4, joint="curve")
    d.line(pts, fill=(196, 62, 76), width=2, joint="curve")
    p = ramp(t, 0.08, 0.7)
    if p > 0:
        off = int((1 - p) * 26)
        big = font(F_MONO_XB, 128)
        text(d, (56, 138 + off), "BLOOD", big, fade(RED, p))
        text(d, (56 + big.getlength("BLOOD "), 138 + off), "ANYTHING", big, fade(INK, p))
    p2 = ramp(t, 0.42, 0.55)
    if p2 > 0:
        off = int((1 - p2) * 16)
        text(d, (60, 332 + off), "Port code. Preserve behavior.", font(F_MONO_B, 34), fade(INK, p2))
    p3 = ramp(t, 0.70, 0.55)
    if p3 > 0:
        off = int((1 - p3) * 14)
        text(d, (60, 390 + off), "Translate functions to Blood. Check them against the original.", font(F_MONO_R, 21), fade(MUTED, p3))
    if t > 1.1:
        q = ease_in_out(min(1, (t - 1.1) / 1.8))
        text(d, (60, 600), "REPLAY TEST", font(F_MONO_SB, 15), fade(MUTED, ramp(t, 1.1, 0.4)), "lm")
        wdt = int(240 * q)
        d.rectangle([60, 616, 60 + wdt, 622], fill=RED_DARK)
        d.rectangle([60, 616, 60 + wdt, 619], fill=RED)



def beat2(img, d, t):
    """SAME INPUT: clamp(150, 0, 100) -> 100 in Python and Blood."""
    topbar(d, "02", "SAME INPUT")
    slot(d, 56, 160, 560, 250, t, 0.0)
    text(d, (84, 186), "PYTHON  clamp.py", font(F_MONO_SB, 15), fade(MUTED, ramp(t, 0.1, 0.4)))
    lines = [
        ("def clamp(value: int, low: int, high: int) -> int:", INK),
        ("    if value < low:", INK),
        ("        return low", INK),
        ("    return high if value > high else value", INK),
    ]
    y = 226
    for i, (ln, col) in enumerate(lines):
        p = ramp(t, 0.25 + i * 0.14, 0.45)
        if p > 0:
            text(d, (84, y + int((1 - p) * 10)), ln, font(F_MONO_R, 17), fade(col, p))
        y += 32
    slot(d, 56, 440, 560, 150, t, 0.4)
    text(d, (84, 462), "INPUT", font(F_MONO_SB, 15), fade(MUTED, ramp(t, 0.5, 0.4)))
    p = ramp(t, 0.65, 0.5)
    if p > 0:
        text(d, (84, 494 + int((1 - p) * 10)), "clamp(150, 0, 100)", font(F_MONO_XB, 40), fade(INK, p))
    slot(d, 700, 160, 524, 430, t, 0.3)
    text(d, (728, 188), "OUTPUT", font(F_MONO_SB, 15), fade(MUTED, ramp(t, 0.4, 0.4)))
    for i, (label, val, at) in enumerate([("python", "100", 0.85), ("blood", "100", 1.55)]):
        p = ramp(t, at, 0.5)
        if p > 0:
            yy = 250 + i * 150
            off = int((1 - p) * 16)
            text(d, (728, yy + off), label, font(F_MONO_SB, 22), fade(MUTED, p))
            text(d, (728, yy + 34 + off), val, font(F_MONO_XB, 96), fade(TEAL if i == 1 else INK, p))
            if i == 1:
                check_p(d, 1186, yy + 72, 20, ramp(t, at + 0.35, 0.45), TEAL, 5)
    p = ramp(t, 0.15, 0.45)
    if p > 0:
        wbar = int(1168 * ease_in_out(min(1, t / 2.8)))
        d.line([(56, 620), (56 + wbar, 620)], fill=RED, width=2)



def beat3(img, d, t):
    """TRANSLATE: python source -> blood output."""
    topbar(d, "03", "TRANSLATE")
    slot(d, 56, 169, 528, 461, t, 0.0)
    text(d, (84, 205), "clamp.py", font(F_MONO_SB, 17), fade(MUTED, ramp(t, 0.08, 0.4)))
    text(d, (84, 232), "python", font(F_MONO_SB, 14), fade(RED, ramp(t, 0.16, 0.4)))
    src = [
        "def clamp(value,", "         low, high):",
        "    if value < low:", "        return low",
        "    if value > high:", "        return high",
        "    return value",
    ]
    y = 272
    for i, ln in enumerate(src):
        p = ramp(t, 0.18 + i * 0.08, 0.45)
        text(d, (84, y + int((1 - p) * 8)), ln, font(F_MONO_R, 20), fade(INK, p))
        y += 36
    # arrow grows
    pa = ramp(t, 0.15, 0.55)
    ax = 630
    if pa > 0:
        x1 = ax + 70 * pa
        d.line([(ax, 380), (x1, 380)], fill=fade(RED, pa), width=3)
        if pa > 0.55:
            tp = (pa - 0.55) / 0.45
            d.polygon([(ax + 70, 368), (ax + 70, 392), (ax + 70 + 26 * tp, 380)], fill=fade(RED, tp))
    text(d, (ax, 346), "TRANSLATE", font(F_MONO_B, 13), fade(RED, ramp(t, 0.55, 0.4)))
    slot(d, 740, 169, 484, 461, t, 0.35)
    text(d, (768, 205), "port.blood", font(F_MONO_SB, 17), fade(MUTED, ramp(t, 0.45, 0.4)))
    text(d, (768, 232), "blood", font(F_MONO_SB, 14), fade(TEAL, ramp(t, 0.55, 0.4)))
    out = [
        "pub fn app_clamp(", "    value: i64,", "    low: i64, high: i64",
        ") -> i64 {", "    if value < low { low }",
        "    else if value > high { high }", "    else { value }", "}",
    ]
    y = 264
    for i, ln in enumerate(out):
        p = ramp(t, 0.72 + i * 0.11, 0.42)
        if p > 0:
            text(d, (768, y + int((1 - p) * 8)), ln, font(F_MONO_R, 18), fade(INK, p))
        y += 33
    text(d, (56, 645), "PYTHON  ·  GO  ·  RUST  ·  C++  ·  JAVA  ·  RUBY  ·  and more", font(F_MONO_R, 15), fade(MUTED, ramp(t, 0.8, 0.5)))



def beat4(img, d, t):
    """GATE: replay rows tick on one by one."""
    topbar(d, "04", "GATE")
    slot(d, 56, 169, 744, 461, t, 0.0)
    text(d, (84, 202), "$ blood-anything gate", font(F_MONO_SB, 17), fade(MUTED, ramp(t, 0.06, 0.4)))
    rows = [
        ("python", "core / arithmetic", 0.38),
        ("python", "maps / lookup", 0.78),
        ("python", "errors / check_positive", 1.18),
        ("go", "strings / fields", 1.58),
        ("rust", "math / clamp", 1.98),
    ]
    y = 248
    for i, (lang, name, at) in enumerate(rows):
        p = ramp(t, at, 0.4)
        if p > 0:
            off = int((1 - p) * 10)
            text(d, (84, y + off), f"port[{i}]  {lang}  {name}", font(F_MONO_R, 19), fade(INK, p))
            text(d, (620, y + off), "replay", font(F_MONO_R, 16), fade(MUTED, p))
            check_p(d, 742, y + 10, 12, ramp(t, at + 0.12, 0.35), TEAL, 4)
        y += 56
    p = ramp(t, 2.25, 0.45)
    if p > 0:
        off = int((1 - p) * 14)
        d.rounded_rectangle([850, 190 + off, 1244, 246 + off], radius=28, fill=mix(BG, (16, 42, 37), p), outline=mix(BG, (46, 112, 97), p), width=1)
        check_p(d, 884, 218 + off, 13, ramp(t, 2.4, 0.35), TEAL, 4)
        text(d, (912, 218 + off), "421 cases match", font(F_MONO_SB, 19), fade(TEAL, p), "lm")
    p = ramp(t, 0.12, 0.55)
    if p > 0:
        n = int(ease_out(min(1.0, max(0.0, (t - 0.12) / 2.3))) * 421)
        off = int((1 - p) * 14)
        text(d, (850, 340 + off), "RECORDED", font(F_MONO_SB, 14), fade(MUTED, p))
        text(d, (850, 370 + off), f"{n}", font(F_MONO_XB, 112), fade(INK, p))
        text(d, (850, 500), "cases verified", font(F_MONO_R, 19), fade(MUTED, ramp(t, 0.35, 0.5)))
        d.rectangle([850, 538, 850 + int(260 * ease_in_out(min(1, t / 2.6))), 544], fill=RED)



def beat5(img, d, t):
    """ONE COMMAND: convert --json streams three stages."""
    topbar(d, "05", "ONE COMMAND")
    slot(d, 56, 169, 1168, 461, t, 0.0)
    cmd = "$ blood-anything convert --json"
    text(d, (84, 202), typed(cmd, t, 0.12, cps=38), font(F_MONO_SB, 19), INK)
    if int(t * 2.2) % 2 == 0 or t < 0.85:
        cur = font(F_MONO_SB, 19).getlength(typed(cmd, t, 0.12, cps=38))
        d.rectangle([84 + cur + 4, 202, 84 + cur + 15, 226], fill=RED)
    stages = [
        ("transfuse", "421 units recorded", 0.55, "1/3"),
        ("draft", "12 languages drafted", 1.25, "2/3"),
        ("gate", "PASSED · seed 0", 1.95, "3/3"),
    ]
    x0 = 96
    for i, (name, desc, at, idx) in enumerate(stages):
        p = ramp(t, at, 0.45)
        if p <= 0:
            continue
        off = int((1 - p) * 18)
        x = x0 + i * 372
        yy = 262 + off
        d.rounded_rectangle([x, yy, x + 330, yy + 238], radius=14, fill=mix(PANEL_2, PANEL_2, p), outline=RULE, width=1)
        text(d, (x + 26, yy + 30), idx, font(F_MONO_B, 15), fade(RED, p))
        text(d, (x + 26, yy + 64), name, font(F_MONO_XB, 36), fade(INK, p))
        text(d, (x + 26, yy + 130), "$"+name if name == "transfuse" else ("draft" if name == "draft" else "gate"), font(F_MONO_R, 17), fade(MUTED, p))
        text(d, (x + 26, yy + 178), desc, font(F_MONO_SB, 17), fade(TEAL if i == 2 else MUTED, p))
        check_p(d, x + 300, yy + 38, 14, ramp(t, at + 0.15, 0.4), TEAL, 4)
        if i < 2:
            q = ramp(t, at + 0.2, 0.45)
            if q > 0:
                d.line([(x + 338, yy + 119), (x + 338 + 30 * q, yy + 119)], fill=RED, width=2)
                if q > 0.6:
                    d.polygon([(x + 372, yy + 119), (x + 362, yy + 110), (x + 362, yy + 128)], fill=RED)



def beat6(img, d, t):
    """EVOLVE + lockup."""
    topbar(d, "06", "SHIP IT")
    p = ramp(t, 0.0, 0.55)
    if p > 0:
        off = int((1 - p) * 18)
        text(d, (56, 118 + off), "TWELVE LANGUAGES. ONE COMMAND.", font(F_MONO_SB, 17), fade(MUTED, p))
        big = font(F_MONO_XB, 128)
        text(d, (56, 150 + off), "BLOOD", big, fade(RED, p))
        text(d, (56 + big.getlength("BLOOD "), 150 + off), "ANYTHING", big, fade(INK, p))
    p2 = ramp(t, 0.35, 0.55)
    if p2 > 0:
        off = int((1 - p2) * 16)
        text(d, (60, 344 + off), "Port code. Preserve behavior.", font(F_MONO_B, 34), fade(INK, p2))
    if t > 0.45:
        n = min(12, int(ease_out(min(1, (t - 0.45) / 1.7)) * 12) + 1)
        text(d, (60, 444), "LANGUAGES", font(F_MONO_SB, 16), fade(MUTED, ramp(t, 0.45, 0.4)))
        text(d, (58, 466), f"{n}", font(F_MONO_XB, 96), fade(RED, ramp(t, 0.45, 0.4)))
        text(d, (60 + 150, 530), "one command", font(F_MONO_R, 21), fade(MUTED, ramp(t, 0.6, 0.5)))
    d.line([(56, 636), (W - 56, 636)], fill=mix(BG, RED, ramp(t, 0.3, 0.6)), width=2)



BEATS = [
    (0.0, 3.2, beat1),
    (3.2, 6.7, beat2),
    (6.7, 10.2, beat3),
    (10.2, 13.7, beat4),
    (13.7, 17.2, beat5),
    (17.2, 20.0, beat6),
]


def frame_at(t):
    idx = 0
    for k, (s, e, _) in enumerate(BEATS):
        if s <= t < e:
            idx = k
            break
    def render(k, tt):
        img = Image.new("RGB", (W, H), BG)
        d = backdrop(img)
        BEATS[k][2](img, d, tt - BEATS[k][0])
        return img
    img = render(idx, t)
    s = BEATS[idx][0]
    xf = 0.36
    if idx > 0 and t < s + xf:
        u = (t - s) / xf
        blank = Image.new("RGB", (W, H), BG)
        if u < 0.5:
            img = Image.blend(render(idx - 1, s), blank, ease_in_out(u * 2))
        else:
            img = Image.blend(blank, render(idx, t), ease_in_out((u - 0.5) * 2))
    d = ImageDraw.Draw(img)
    ambient(d, t)
    bottom_url(d, t)
    if t < 0.3:
        img = Image.blend(Image.new("RGB", (W, H), BG), img, ease_out(t / 0.3))
    if t > DURATION - 0.45:
        a = ease_in_out((DURATION - t) / 0.45)
        img = Image.blend(Image.new("RGB", (W, H), BG), img, max(0.0, a))
    return img


def make_audio(path):
    sr = 48000
    n = int(DURATION * sr)
    t = np.arange(n) / sr
    rng = np.random.default_rng(2026)
    left = np.zeros(n, dtype=np.float64)
    right = np.zeros(n, dtype=np.float64)

    def add(sig, pan=0.0, start=0.0):
        # pan -1..1; write into stereo buffers with given start offset in seconds
        i0 = int(start * sr)
        m = min(len(sig), n - i0)
        if m <= 0:
            return
        l = math.sqrt((1 - pan) / 2)
        r = math.sqrt((1 + pan) / 2)
        left[i0:i0 + m] += sig[:m] * l
        right[i0:i0 + m] += sig[:m] * r

    def smooth(x, w=48):
        w = max(1, int(w))
        k = np.ones(w)
        y = np.convolve(x, k, mode="same") / w
        return y

    def window(start, dur, attack, release):
        i0, i1 = max(0, int(start * sr)), min(n, int((start + dur) * sr))
        e = np.zeros(n)
        if i1 <= i0:
            return e
        x = t[i0:i1] - start
        a = np.clip(x / max(attack, 1e-4), 0, 1)
        r = np.clip((dur - x) / max(release, 1e-4), 0, 1)
        e[i0:i1] = np.minimum(a, r) ** 2 * (3 - 2 * np.minimum(a, r))
        return e

    def pad(start, dur, freqs):
        for k, f in enumerate(freqs):
            for det, side in ((-0.003, -0.4), (0.002, 0.4), (0.0, 0.0)):
                e = window(start, dur, attack=1.5, release=1.8)
                ph = 2 * np.pi * f * (1 + det) * t
                w = np.sin(ph) + 0.22 * np.sin(2 * ph) + 0.10 * np.sin(3 * ph)
                w *= 0.85 + 0.15 * np.sin(2 * np.pi * 0.08 * t + k)
                w = smooth(w, 36)
                add(0.075 / len(freqs) * e * w, pan=side, start=0.0)

    # D minor -> Bb -> F -> D minor, overlapping
    pad(0.0, 5.4, (73.42, 110.0, 146.83, 174.61, 220.0))
    pad(4.7, 5.2, (58.27, 87.31, 116.54, 146.83, 174.61))
    pad(9.3, 5.1, (87.31, 130.81, 174.61, 220.0, 261.63))
    pad(13.7, 6.8, (73.42, 110.0, 146.83, 174.61, 220.0, 293.66))

    # soft plucked arpeggio every 0.6s (100 bpm) in the chord tones
    seq = [293.66, 349.23, 440.0, 523.25, 440.0, 349.23, 293.66, 261.63]
    x = 0.35
    idx = 0
    while x < 18.9:
        f = seq[idx % len(seq)]
        dur = 0.7
        tt = np.arange(int(dur * sr)) / sr
        env = np.exp(-tt / 0.16) * np.clip(tt / 0.008, 0, 1)
        sig = (np.sin(2 * np.pi * f * tt) + 0.35 * np.sin(2 * np.pi * 2 * f * tt) + 0.12 * np.sin(2 * np.pi * 3 * f * tt)) * env
        add(0.055 * sig, pan=(-0.35 if idx % 2 else 0.35), start=x)
        # gentle echo
        add(0.022 * sig, pan=(0.35 if idx % 2 else -0.35), start=x + 0.24)
        x += 0.6
        idx += 1

    # heartbeat sub pulse in the title and before the gate pass
    for beat, amp in ((0.55, 0.20), (0.86, 0.14), (1.7, 0.16), (2.0, 0.11), (12.55, 0.12)):
        dur = 0.42
        tt = np.arange(int(dur * sr)) / sr
        env = np.exp(-tt / 0.11) * np.clip(tt / 0.006, 0, 1)
        f = 52 * (1 - 0.18 * tt / dur)
        sig = np.sin(2 * np.pi * np.cumsum(f) / sr) * env
        add(amp * sig, pan=0.0, start=beat)

    # airy transition swells
    for b in (3.2, 6.7, 10.2, 13.7, 17.2):
        dur = 0.55
        m = int(dur * sr)
        tt = np.arange(m) / sr
        noise = rng.standard_normal(m)
        noise = smooth(noise, 96)
        env = np.clip(tt / 0.18, 0, 1) * np.exp(-np.clip(tt - 0.18, 0, None) / 0.14)
        pan = np.clip((tt / dur) * 2 - 1, -1, 1)
        sig = 0.18 * noise * env
        i0 = max(0, int((b - 0.08) * sr))
        for k in range(m):
            if i0 + k >= n:
                break
            p = pan[k] * 0.7
            left[i0 + k] += sig[k] * math.sqrt((1 - p) / 2)
            right[i0 + k] += sig[k] * math.sqrt((1 + p) / 2)

    # UI pops for code lines: soft pitched clicks, slightly varied
    def pop(x, f=1600, amp=0.032, pan=0.0):
        dur = 0.055
        tt = np.arange(int(dur * sr)) / sr
        env = np.exp(-tt / 0.012) * np.clip(tt / 0.002, 0, 1)
        sig = (np.sin(2 * np.pi * f * tt) + 0.35 * np.sin(2 * np.pi * f * 2.03 * tt)) * env
        add(amp * sig, pan=pan, start=x)

    # beat 2 source lines
    for i in range(4):
        pop(3.2 + 0.25 + i * 0.14, f=1500 + i * 80, amp=0.030, pan=-0.25)
    # beat 3 port lines
    for i in range(8):
        pop(6.7 + 0.72 + i * 0.11, f=1650 + (i % 3) * 120, amp=0.026, pan=0.22)
    # beat 5 command typing
    r2 = np.random.default_rng(55)
    for k in range(24):
        pop(13.7 + 0.15 + k / 38 * 0.95, f=float(r2.uniform(1350, 2150)), amp=0.021, pan=float(r2.uniform(-0.15, 0.15)))

    # gate confirmations: glassy ascending notes
    for i, x in enumerate((10.70, 11.10, 11.50, 11.90, 12.30)):
        f = 523.25 * (1.0 + 0.122 * i)
        dur = 0.38
        tt = np.arange(int(dur * sr)) / sr
        env = np.exp(-tt / 0.09) * np.clip(tt / 0.004, 0, 1)
        sig = (np.sin(2 * np.pi * f * tt) + 0.4 * np.sin(2 * np.pi * 2.01 * f * tt) + 0.15 * np.sin(2 * np.pi * 3.02 * f * tt)) * env
        add(0.040 * sig, pan=(-0.3 + i * 0.15), start=x)

    # gate pass chime: bright D major-ish lift with bell partials
    def bell(f, x, amp, dur=2.2, pan=0.0):
        tt = np.arange(int(dur * sr)) / sr
        env = np.clip(tt / 0.006, 0, 1) * np.exp(-tt / 0.65)
        sig = (np.sin(2 * np.pi * f * tt) + 0.32 * np.sin(2 * np.pi * 2.005 * f * tt) + 0.14 * np.sin(2 * np.pi * 3.01 * f * tt) + 0.07 * np.sin(2 * np.pi * 4.02 * f * tt)) * env
        add(amp * sig, pan=pan, start=x)

    for j, (f, pan) in enumerate(((587.33, -0.3), (739.99, 0.25), (880.0, -0.15), (1174.66, 0.3))):
        bell(f, 12.78 + j * 0.045, 0.036, dur=2.4, pan=pan)
    # stage confirm notes
    for i, x in enumerate((14.25, 14.95, 15.65)):
        bell(440 * (1 + 0.122 * i), x, 0.032, dur=0.8, pan=(-0.2 + i * 0.2))
    # final chime
    for j, (f, pan) in enumerate(((293.66, -0.2), (587.33, 0.25), (880.0, 0.0), (739.99, -0.3))):
        bell(f, 18.0 + j * 0.07, 0.034, dur=2.2, pan=pan)

    # low-level tape air, decorrelated stereo
    air = rng.standard_normal(n)
    air = smooth(air, 16)
    air2 = rng.standard_normal(n)
    air2 = smooth(air2, 16)
    left += 0.009 * air
    right += 0.009 * air2

    fade_in = np.clip(t / 0.6, 0, 1)
    fade_out = np.clip((DURATION - t) / 1.0, 0, 1)
    left *= fade_in * fade_out
    right *= fade_in * fade_out
    peak = max(np.max(np.abs(left)), np.max(np.abs(right)), 1e-9)
    left *= 0.86 / peak
    right *= 0.86 / peak
    stereo = np.stack([left, right], axis=1)
    pcm = (stereo * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    SCRATCH.mkdir(parents=True, exist_ok=True)
    if which == "stills":
        for sec in [0.9, 2.6, 5.6, 9.0, 12.4, 15.6, 18.4, 19.4]:
            frame_at(sec).save(SCRATCH / f"still-{sec:05.2f}.png")
        print("stills written")
        return
    if which == "webp":
        # same 8 keyframes as an animated webp loop
        frames = [frame_at(t).resize((960, 540)) for t in [0.9, 2.6, 5.6, 9.0, 12.4, 15.6, 18.4, 19.4]]
        frames[0].save(WEBP, format="WEBP", save_all=True, append_images=frames[1:], duration=[1800, 1600, 1800, 1800, 1800, 1800, 1200, 1200], loop=0, quality=82, method=6)
        frame_at(18.4).save(STILL, optimize=True)
        frame_at(5.6).save(SCRATCH / "cover.png")
        print("webp + still written")
        return
    video_tmp = SCRATCH / "hero-video.mp4"
    wav = SCRATCH / "hero-audio.wav"
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-c:v", "libx264", "-preset", "slow", "-crf", "20", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", "-an", str(video_tmp),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None
    total = int(DURATION * FPS)
    for i in range(total):
        proc.stdin.write(frame_at(i / FPS).tobytes())
    proc.stdin.close()
    rc = proc.wait()
    if rc != 0:
        raise SystemExit(f"video encode failed: {rc}")
    make_audio(wav)
    mux = subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error", "-i", str(video_tmp), "-i", str(wav),
        "-af", "highpass=f=32,aecho=0.8:0.6:190|330:0.16|0.10,alimiter=limit=0.95,loudnorm=I=-16:TP=-1.5:LRA=11",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest", "-movflags", "+faststart", str(MP4),
    ])
    print("mp4 rc", mux.returncode, MP4.stat().st_size if MP4.exists() else 0)


if __name__ == "__main__":
    main()
