"""Procedurally generates original game audio (dice, moves, win, music) into webapp/sfx/*.mp3.
Run:  python tools/make_sfx.py      (needs numpy, scipy, ffmpeg)
All sounds are synthesised from scratch — no third-party recordings.
"""
import os
import subprocess
import wave

import numpy as np
from scipy.signal import butter, lfilter

SR = 44100
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "webapp", "sfx")
rng = np.random.default_rng(7)


def hp(x, f):
    b, a = butter(2, f / (SR / 2), "high"); return lfilter(b, a, x)


def lp(x, f):
    b, a = butter(2, f / (SR / 2), "low"); return lfilter(b, a, x)


def bp(x, lo, hi):
    b, a = butter(2, [lo / (SR / 2), hi / (SR / 2)], "band"); return lfilter(b, a, x)


def t_(d): return np.arange(int(SR * d)) / SR


def add(buf, snd, at):
    i = int(at * SR)
    if i >= len(buf): return
    n = min(len(snd), len(buf) - i); buf[i:i + n] += snd[:n]


def hit(vol=1.0, hard=1.0):
    """One plastic/wood die collision: sharp click + short resonant body."""
    d = 0.09
    t = t_(d)
    click = hp(rng.standard_normal(len(t)), 1800) * np.exp(-t * 420) * 0.9
    body = np.zeros_like(t)
    for f, g, dec in ((rng.uniform(380, 520), 1.0, 55), (rng.uniform(900, 1300), .6, 80), (rng.uniform(2200, 3000), .35, 120)):
        body += g * np.sin(2 * np.pi * f * t) * np.exp(-t * dec)
    s = (click * hard + body * .8) * vol
    return s


def thud(vol=1.0):
    t = t_(0.14)
    f = 150 * np.exp(-t * 14) + 60
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 28) * vol


def mix(a, b):
    n = max(len(a), len(b))
    return np.pad(a, (0, n - len(a))) + np.pad(b, (0, n - len(b)))


def norm(x, peak=0.85):
    m = np.max(np.abs(x)) or 1
    return x / m * peak


def save(name, x, fade=0.005):
    x = norm(x)
    n = int(fade * SR)
    if n:
        x[:n] *= np.linspace(0, 1, n); x[-n:] *= np.linspace(1, 0, n)
    wav = os.path.join(OUT, name + ".wav")
    with wave.open(wav, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((x * 32767).astype(np.int16).tobytes())
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-b:a", "72k", os.path.join(OUT, name + ".mp3")], check=True)
    os.remove(wav)


def dice_roll():
    buf = np.zeros(int(SR * 1.5))
    # shaking in the cup: dense random collisions
    at = 0.0
    while at < 0.55:
        add(buf, hit(rng.uniform(.25, .7), rng.uniform(.6, 1.1)), at)
        at += rng.uniform(.012, .035)
    # thrown onto the table: spaced bounces getting softer
    amp = 1.0
    for gap in (0.10, 0.15, 0.2, 0.26, 0.3):
        at += gap
        add(buf, mix(hit(amp, 1.2), thud(amp * .6)), at)
        # small rattle after each bounce
        for k in range(3):
            add(buf, hit(amp * .25, .7), at + .02 + k * .018)
        amp *= .55
    # last roll-out ticks
    for k in range(6):
        at += .05 + k * .02
        add(buf, hit(.12 * (1 - k / 7), .5), at)
    buf = lp(buf, 9000)
    save("roll", buf[:int(SR * (at + .35))])


def tone(f, d, dec=6.0, harm=((1, 1), (2, .3), (3, .1)), vib=0):
    t = t_(d)
    x = sum(g * np.sin(2 * np.pi * f * h * t + vib * np.sin(2 * np.pi * 5 * t)) for h, g in harm)
    return x * np.exp(-t * dec) * (1 - np.exp(-t * 400))


def seq(notes, step=0.1, dec=7, harm=((1, 1), (2, .35), (3, .12))):
    buf = np.zeros(int(SR * (len(notes) * step + 1.2)))
    for i, f in enumerate(notes):
        add(buf, tone(f, 1.0, dec, harm), i * step)
    return buf


def midi(n): return 440 * 2 ** ((n - 69) / 12)


def sfx():
    dice_roll()
    save("land", mix(thud(1.0), hit(.8, 1.2)))
    b = np.zeros(int(SR * .18)); add(b, hit(.6, .7), 0); add(b, tone(1100, .1, 40, ((1, 1),)) * .3, 0)
    save("step", b)
    save("out", seq([midi(n) for n in (72, 76, 79, 84)], .075, 9))
    save("home", seq([midi(n) for n in (72, 76, 79, 84, 88)], .085, 6))
    save("win", seq([midi(n) for n in (72, 76, 79, 84, 79, 84, 88, 91)], .11, 4, ((1, 1), (2, .5), (3, .25), (4, .12))))
    save("lose", seq([midi(n) for n in (67, 64, 60, 55)], .2, 4))
    save("turn", seq([midi(n) for n in (84, 91)], .1, 8))
    save("tick", tone(1500, .07, 60, ((1, 1),)) * .6)
    save("pop", tone(700, .12, 30, ((1, 1), (2, .2))) * (1 + np.linspace(0, .6, int(SR * .12))))
    save("deny", seq([midi(n) for n in (55, 50)], .12, 9, ((1, 1), (3, .4), (5, .2))))
    save("coin", seq([midi(n) for n in (83, 88)], .07, 7, ((1, 1), (2, .6), (3, .3))))
    # capture: downward sweep + crash
    t = t_(.4); f = 700 * np.exp(-t * 4)
    cap = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 6) * .8 + hp(rng.standard_normal(len(t)), 900) * np.exp(-t * 14) * .5
    save("capture", cap)


def music():
    bpm, bars = 92, 16
    beat = 60 / bpm
    total = bars * 4 * beat
    buf = np.zeros(int(SR * (total + 3)))
    prog = [(60, 64, 67), (57, 60, 64), (53, 57, 60), (55, 59, 62)]  # C Am F G
    pent = [0, 2, 4, 7, 9]
    for bar in range(bars):
        ch = prog[bar % 4]; t0 = bar * 4 * beat
        # warm pad
        for n in ch:
            add(buf, tone(midi(n - 12), 4 * beat + .5, 1.1, ((1, 1), (2, .2), (3, .08))) * .18, t0)
        # bass on 1 and 3
        for b in (0, 2):
            add(buf, tone(midi(ch[0] - 24), beat * 1.6, 3.5, ((1, 1), (2, .25))) * .5, t0 + b * beat)
        # kalimba-style melody: eighth-note arpeggio with random pentatonic fills
        for k in range(8):
            if k % 2 == 0:
                n = ch[(k // 2) % 3] + 12
            else:
                n = 60 + 12 + pent[int(rng.integers(0, 5))]
            if rng.random() < .82:
                add(buf, tone(midi(n), 1.2, 5.5, ((1, 1), (2, .15), (4, .25))) * (.5 if k % 2 == 0 else .32), t0 + k * beat / 2)
        # soft hat/shaker
        for k in range(8):
            add(buf, hp(rng.standard_normal(int(SR * .05)), 6000) * np.exp(-t_(.05) * 70) * (.10 if k % 2 else .16), t0 + k * beat / 2)
    n = int(SR * total)
    loop = buf[:n].copy(); tail = buf[n:n + int(SR * 3)]
    loop[:len(tail)] += tail  # wrap the tail so the loop is seamless
    save("music", lp(loop, 11000) * 0.9, fade=0.0)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    sfx(); music()
    for f in sorted(os.listdir(OUT)):
        print(f, os.path.getsize(os.path.join(OUT, f)))
