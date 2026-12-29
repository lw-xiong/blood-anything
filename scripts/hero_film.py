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

W, H, FPS, DURATION = 1280, 720, 30, 20.0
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
    phase = (t * 0.62) % 1.0
    bx = 56 + phase * (W - 112)
    pts = [(x, base + ecg_offset(x - bx)) for x in range(56, W - 56, 4)]
    d.line(pts, fill=(96, 25, 36), width=4, joint="curve")
    d.line(pts, fill=(196, 62, 76), width=2, joint="curve")
    p = ramp(t, 0.1, 0.55)
    if p > 0:
        off = int((1 - p) * 20)
        big = font(F_MONO_XB, 128)
        text(d, (56, 138 + off), "BLOOD", big, RED)
        text(d, (56 + big.getlength("BLOOD "), 138 + off), "ANYTHING", big, INK)
    p2 = ramp(t, 0.45, 0.5)
    if p2 > 0:
        off = int((1 - p2) * 14)
        text(d, (60, 332 + off), "Port code. Preserve behavior.", font(F_MONO_B, 34), INK)
    p3 = ramp(t, 0.75, 0.5)
    if p3 > 0:
        off = int((1 - p3) * 12)
        text(d, (60, 390 + off), "Translate functions to Blood. Check them against the original.", font(F_MONO_R, 21), MUTED)
    if t > 1.2:
        text(d, (60, 600), "REPLAY TEST", font(F_MONO_SB, 15), MUTED, "lm")
        wdt = int(240 * ease_in_out(min(1, (t - 1.2) / 2.0)))
        d.rectangle([60, 616, 60 + wdt, 622], fill=RED_DARK)
        d.rectangle([60, 616, 60 + wdt, 619], fill=RED)

def beat2(img, d, t):
    """SAME INPUT: clamp(150, 0, 100) -> 100 in Python and Blood."""
    topbar(d, "02", "SAME INPUT")
    slot(d, 56, 160, 560, 250, t, 0.0)
    text(d, (84, 186), "PYTHON  clamp.py", font(F_MONO_SB, 15), MUTED)
    lines = [
        ("def clamp(value: int, low: int, high: int) -> int:", INK),
        ("    if value < low:", INK),
        ("        return low", INK),
        ("    return high if value > high else value", INK),
    ]
    y = 226
    for i, (ln, col) in enumerate(lines):
        p = ramp(t, 0.15 + i * 0.18, 0.35)
        if p > 0:
            text(d, (84, y), ln, font(F_MONO_R, 17), col)
            y += 32
    slot(d, 56, 440, 560, 150, t, 0.55)
    text(d, (84, 462), "INPUT", font(F_MONO_SB, 15), MUTED)
    p = ramp(t, 0.9, 0.4)
    if p > 0:
        text(d, (84, 494), "clamp(150, 0, 100)", font(F_MONO_XB, 40), INK)
    # right result panel
    slot(d, 700, 160, 524, 430, t, 0.45)
    text(d, (728, 188), "OUTPUT", font(F_MONO_SB, 15), MUTED)
    for i, (label, val, at) in enumerate([("python", "100", 1.1), ("blood", "100", 1.8)]):
        p = ramp(t, at, 0.4)
        if p > 0:
            yy = 250 + i * 150
            text(d, (728, yy), label, font(F_MONO_SB, 22), MUTED)
            text(d, (728, yy + 34), val, font(F_MONO_XB, 96), TEAL if i == 1 else INK)
            if i == 1:
                p2 = ramp(t, at + 0.25, 0.35)
                if p2 > 0:
                    check(d, 1186, yy + 72, 20, TEAL, 5)
    p = ramp(t, 0.0, 0.5)
    if p > 0:
        d.line([(56, 620), (56 + int(1168 * ease_in_out(min(1, t / 2.6))), 620)], fill=RED, width=2)


def beat3(img, d, t):
    """TRANSLATE: python source -> blood output."""
    topbar(d, "03", "TRANSLATE")
    slot(d, 56, 169, 528, 461, t, 0.0)
    text(d, (84, 205), "clamp.py", font(F_MONO_SB, 17), MUTED)
    text(d, (84, 232), "python", font(F_MONO_SB, 14), RED)
    src = [
        "def clamp(value,", "         low, high):",
        "    if value < low:", "        return low",
        "    if value > high:", "        return high",
        "    return value",
    ]
    y = 272
    for i, ln in enumerate(src):
        text(d, (84, y), ln, font(F_MONO_R, 20), INK)
        y += 36
    # arrow shaft
    ax = 630
    d.line([(ax, 380), (ax + 70, 380)], fill=RED, width=3)
    d.polygon([(ax + 70, 368), (ax + 70, 392), (ax + 96, 380)], fill=RED)
    text(d, (ax, 350), "TRANSLATE", font(F_MONO_B, 13), RED)
    slot(d, 740, 169, 484, 461, t, 0.5)
    text(d, (768, 205), "port.blood", font(F_MONO_SB, 17), MUTED)
    text(d, (768, 232), "blood", font(F_MONO_SB, 14), TEAL)
    out = [
        "pub fn app_clamp(", "    value: i64,", "    low: i64, high: i64",
        ") -> i64 {", "    if value < low { low }",
        "    else if value > high { high }", "    else { value }", "}",
    ]
    y = 264
    for i, ln in enumerate(out):
        p = ramp(t, 1.05 + i * 0.16, 0.32)
        if p > 0:
            text(d, (768, y), ln, font(F_MONO_R, 18), INK)
        y += 33
    # footer pill: language count
    text(d, (56, 645), "PYTHON  ·  GO  ·  RUST  ·  C++  ·  JAVA  ·  RUBY  ·  and more", font(F_MONO_R, 15), MUTED)


def beat4(img, d, t):
    """GATE: replay rows tick on one by one."""
    topbar(d, "04", "GATE")
    slot(d, 56, 169, 744, 461, t, 0.0)
    text(d, (84, 202), "$ blood-anything gate", font(F_MONO_SB, 17), MUTED)
    rows = [
        ("python", "core / arithmetic", 0.5),
        ("python", "maps / lookup", 0.95),
        ("python", "errors / check_positive", 1.4),
        ("go", "strings / fields", 1.85),
        ("rust", "math / clamp", 2.3),
    ]
    y = 248
    for i, (lang, name, at) in enumerate(rows):
        p = ramp(t, at, 0.3)
        if p > 0:
            text(d, (84, y), f"port[{i}]  {lang}  {name}", font(F_MONO_R, 19), INK)
            text(d, (620, y), "replay", font(F_MONO_R, 16), MUTED)
            check(d, 742, y + 10, 12, TEAL, 4)
        y += 56
    # outcome pill
    p = ramp(t, 2.55, 0.35)
    if p > 0:
        d.rounded_rectangle([850, 190, 1244, 246], radius=28, fill=(16, 42, 37), outline=(46, 112, 97), width=1)
        check(d, 884, 218, 13, TEAL, 4)
        text(d, (912, 218), "421 cases match", font(F_MONO_SB, 19), TEAL, "lm")
    # right side big tally
    p = ramp(t, 0.2, 0.5)
    if p > 0:
        n = int(min(1.0, max(0.0, (t - 0.2) / 2.2)) * 421)
        text(d, (850, 340), "RECORDED", font(F_MONO_SB, 14), MUTED)
        text(d, (850, 370), f"{n}", font(F_MONO_XB, 112), INK)
        text(d, (850, 500), "cases verified", font(F_MONO_R, 19), MUTED)
        d.rectangle([850, 538, 850 + int(260 * ease_in_out(min(1, t / 2.6))), 544], fill=RED)


def beat5(img, d, t):
    """ONE COMMAND: convert --json streams three stages."""
    topbar(d, "05", "ONE COMMAND")
    slot(d, 56, 169, 1168, 461, t, 0.0)
    text(d, (84, 202), "$ blood-anything convert --json", font(F_MONO_SB, 19), INK)
    stages = [
        ("transfuse", "421 units recorded", 0.5, "1/3"),
        ("draft", "12 languages drafted", 1.35, "2/3"),
        ("gate", "PASSED · seed 0", 2.2, "3/3"),
    ]
    x0 = 96
    for i, (name, desc, at, idx) in enumerate(stages):
        p = ramp(t, at, 0.35)
        if p <= 0:
            continue
        x = x0 + i * 372
        d.rounded_rectangle([x, 262, x + 330, 500], radius=14, fill=PANEL_2, outline=RULE, width=1)
        text(d, (x + 26, 292), idx, font(F_MONO_B, 15), RED)
        text(d, (x + 26, 326), name, font(F_MONO_XB, 36), INK)
        text(d, (x + 26, 392), "$"+name if name == "transfuse" else ("draft" if name == "draft" else "gate"), font(F_MONO_R, 17), MUTED)
        text(d, (x + 26, 440), desc, font(F_MONO_SB, 17), TEAL if i == 2 else MUTED)
        check(d, x + 300, 300, 14, TEAL if p > 0.6 else RULE, 4)
        if i < 2:
            d.line([(x + 336, 381), (x + 366, 381)], fill=RED if p > 0.5 else RULE, width=2)
            d.polygon([(x + 372, 381), (x + 362, 372), (x + 362, 390)], fill=RED if p > 0.5 else RULE)


def beat6(img, d, t):
    """EVOLVE + lockup."""
    topbar(d, "06", "SHIP IT")
    p = ramp(t, 0.0, 0.45)
    if p > 0:
        off = int((1 - p) * 14)
        text(d, (56, 118 + off), "TWELVE LANGUAGES. ONE COMMAND.", font(F_MONO_SB, 17), MUTED)
        big = font(F_MONO_XB, 128)
        text(d, (56, 150 + off), "BLOOD", big, RED)
        text(d, (56 + big.getlength("BLOOD "), 150 + off), "ANYTHING", big, INK)
    p2 = ramp(t, 0.45, 0.45)
    if p2 > 0:
        off = int((1 - p2) * 14)
        text(d, (60, 344 + off), "Port code. Preserve behavior.", font(F_MONO_B, 34), INK)
    if t > 0.55:
        n = min(12, int(ease_in_out(min(1, (t - 0.55) / 1.6)) * 12) + 1)
        text(d, (60, 444), "LANGUAGES", font(F_MONO_SB, 16), MUTED)
        text(d, (58, 466), f"{n}", font(F_MONO_XB, 96), RED)
        text(d, (60 + 150, 530), "one command", font(F_MONO_R, 21), MUTED)
    d.line([(56, 636), (W - 56, 636)], fill=RED, width=2)


BEATS = [
    (0.0, 3.2, beat1),
    (3.2, 6.7, beat2),
    (6.7, 10.2, beat3),
    (10.2, 13.7, beat4),
    (13.7, 17.2, beat5),
    (17.2, 20.0, beat6),
]


def frame_at(t):
    img = Image.new("RGB", (W, H), BG)
    d = backdrop(img)
    for start, end, fn in BEATS:
        if start <= t < end:
            fn(img, d, t - start)
            break
    bottom_url(d, t)
    # fade in/out
    if t < 0.25:
        a = t / 0.25
        img = Image.blend(Image.new("RGB", (W, H), BG), img, a)
    if t > DURATION - 0.35:
        a = (DURATION - t) / 0.35
        img = Image.blend(Image.new("RGB", (W, H), BG), img, max(0.0, a))
    return img


def make_audio(path):
    sr = 44100
    n = int(DURATION * sr)
    t = np.arange(n) / sr
    out = np.zeros(n, dtype=np.float64)

    def env(start, dur, attack=0.3, release=0.5):
        e = np.zeros(n)
        a = (t >= start) & (t < start + dur)
        e[a] = np.minimum(1.0, (t[a] - start) / attack)
        r = (t >= start + dur - release) & (t < start + dur)
        e[r] *= np.clip((start + dur - t[r]) / release, 0, 1)
        return e

    def tone(freq, start, dur, amp, attack=0.02, release=0.3, harm=1):
        e = env(start, dur, attack, release)
        w = np.sin(2 * np.pi * freq * t) + harm * 0.25 * np.sin(2 * np.pi * freq * 2 * t) + harm * 0.12 * np.sin(2 * np.pi * freq * 3 * t)
        out[:] += amp * e * w

    # ambient pad: D minor -> Bb -> F -> D minor, one chord per 5s
    chords = [
        (0.0, 5.0, (73.42, 110.0, 146.83, 174.61)),
        (4.6, 5.0, (58.27, 116.54, 146.83, 233.08)),
        (9.2, 5.0, (87.31, 130.81, 174.61, 220.0)),
        (13.8, 6.2, (73.42, 110.0, 146.83, 220.0)),
    ]
    for start, dur, freqs in chords:
        e = env(start, dur, attack=1.2, release=1.5)
        for i, f in enumerate(freqs):
            w = np.sin(2 * np.pi * f * t + i * 0.6) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.09 * t + i))
            out[:] += 0.045 * e * w
    # heartbeat sub pulse in the title
    for beat in (0.5, 0.82, 1.6, 2.4):
        d = np.clip((t - beat) / 0.28, 0, 1)
        m = (t >= beat) & (t < beat + 0.28)
        out[m] += 0.16 * np.sin(2 * np.pi * 54 * (t[m] - beat)) * (1 - d[m]) ** 2
    # transition whooshes at beat boundaries
    rng = np.random.default_rng(7)
    for b in (3.2, 6.7, 10.2, 13.7, 17.2):
        noise = rng.standard_normal(n)
        # cheap lowpass by cumulative average
        noise = np.convolve(noise, np.ones(90) / 90, mode="same")
        m = (t >= b - 0.02) & (t < b + 0.32)
        local = (t[m] - (b - 0.02)) / 0.34
        out[m] += 0.45 * noise[m] * np.sin(np.pi * local) ** 2
    # typing ticks: code beats and command beat
    def ticks(start, end, rate=20, amp=0.03, seed=1):
        r = np.random.default_rng(seed)
        x = start
        while x < end:
            f = r.uniform(1200, 2100)
            d = np.clip((t - x) / 0.035, 0, 1)
            m = (t >= x) & (t < x + 0.035)
            out[m] += amp * np.sin(2 * np.pi * f * (t[m] - x)) * (1 - d[m]) ** 2
            x += r.uniform(0.6, 1.4) / rate
    ticks(3.35, 4.9, 22, 0.025, 2)
    ticks(7.9, 9.6, 20, 0.025, 3)
    ticks(14.05, 15.6, 24, 0.03, 4)
    # gate row blips
    for i, x in enumerate((10.7, 11.15, 11.6, 12.05, 12.5)):
        f = 520 * (1 + 0.12 * i)
        d = np.clip((t - x) / 0.18, 0, 1)
        m = (t >= x) & (t < x + 0.18)
        out[m] += 0.055 * np.sin(2 * np.pi * f * (t[m] - x)) * (1 - d[m]) ** 2
    # gate pass chime
    for j, f in enumerate((293.66, 440.0, 587.33, 880.0)):
        tone(f, 12.78 + j * 0.035, 1.9, 0.055, attack=0.008, release=1.5, harm=0.3)
    # command stage confirms
    for i, x in enumerate((14.2, 15.05, 15.9)):
        tone(660 * (1 + 0.25 * i), x, 0.35, 0.035, attack=0.01, release=0.25, harm=0.2)
    # final chime
    for j, f in enumerate((293.66, 587.33, 880.0)):
        tone(f, 18.0 + j * 0.08, 1.8, 0.045, attack=0.01, release=1.4, harm=0.25)
    # gentle fades
    fade_in = np.clip(t / 0.5, 0, 1)
    fade_out = np.clip((DURATION - t) / 0.8, 0, 1)
    out *= fade_in * fade_out
    out = np.clip(out, -0.45, 0.45)
    stereo = np.stack([out, np.roll(out, 11)], axis=1)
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
        "-af", "volume=8dB", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(MP4),
    ])
    print("mp4 rc", mux.returncode, MP4.stat().st_size if MP4.exists() else 0)


if __name__ == "__main__":
    main()
