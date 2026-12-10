"""Welcome banner (PNG). Uses assets/banner.png if present (drop in an AI-generated image), else a premium
white+blue banner drawn with Pillow (2x supersampled) — cached after first render."""
from __future__ import annotations

import io
import os
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1000, 520
S = 2  # supersampling
COL = [(229, 57, 53), (46, 158, 79), (246, 184, 0), (30, 107, 255)]
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONTS = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
         "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"]


def _font(px: int):
    for f in FONTS:
        if os.path.exists(f):
            return ImageFont.truetype(f, px)
    try:
        return ImageFont.load_default(size=px)
    except TypeError:
        return ImageFont.load_default()


def _glow(img, box, color, radius, alpha=150):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).ellipse(box, fill=color + (alpha,))
    img.alpha_composite(layer.filter(ImageFilter.GaussianBlur(radius)))


def _shadow(img, box, radius, r, alpha=90):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(box, radius=r, fill=(10, 30, 110, alpha))
    img.alpha_composite(layer.filter(ImageFilter.GaussianBlur(radius)))


def _die(img, x, y, s, v):
    _shadow(img, (x + 6 * S, y + 16 * S, x + s + 6 * S, y + s + 16 * S), 14 * S, s // 5)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([x, y, x + s, y + s], radius=s // 5, fill=(246, 249, 255), outline=(170, 192, 240), width=3 * S)
    gl = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(gl).rounded_rectangle([x + 6 * S, y + 6 * S, x + s - 6 * S, y + s // 2], radius=s // 6, fill=(255, 255, 255, 170))
    img.alpha_composite(gl)
    pips = {1: [(1, 1)], 2: [(0, 0), (2, 2)], 3: [(0, 0), (1, 1), (2, 2)], 4: [(0, 0), (2, 0), (0, 2), (2, 2)],
            5: [(0, 0), (2, 0), (1, 1), (0, 2), (2, 2)], 6: [(0, 0), (2, 0), (0, 1), (2, 1), (0, 2), (2, 2)]}[v]
    r = s // 11
    d = ImageDraw.Draw(img)
    for cx, cy in pips:
        px, py = x + s * (0.26 + 0.24 * cx), y + s * (0.26 + 0.24 * cy)
        d.ellipse([px - r, py - r, px + r, py + r], fill=(29, 78, 216))
        d.ellipse([px - r // 2 - 2, py - r // 2 - 2, px - r // 5, py - r // 5], fill=(140, 175, 255))


def _pawn(img, cx, base_y, h, color):
    d = ImageDraw.Draw(img)
    w = h * 0.55
    d.ellipse([cx - w * .62, base_y - h * .08, cx + w * .62, base_y + h * .1], fill=(10, 30, 110, 60))
    dark = tuple(int(c * .7) for c in color)
    d.ellipse([cx - w * .55, base_y - h * .16, cx + w * .55, base_y + h * .05], fill=dark)
    d.polygon([(cx - w * .42, base_y - h * .06), (cx - w * .16, base_y - h * .6), (cx + w * .16, base_y - h * .6), (cx + w * .42, base_y - h * .06)], fill=color)
    hr = w * .36
    hy = base_y - h * .72
    d.ellipse([cx - hr, hy - hr, cx + hr, hy + hr], fill=color)
    d.ellipse([cx - hr * .55, hy - hr * .7, cx - hr * .05, hy - hr * .2], fill=(255, 255, 255, 200))


def _centered(d, text, y, font, fill, shadow=(168, 190, 238, 255)):
    w = d.textlength(text, font=font)
    x = (W * S - w) / 2
    if shadow:
        d.text((x + 3 * S, y + 4 * S), text, font=font, fill=shadow)
    d.text((x, y), text, font=font, fill=fill)


@lru_cache(maxsize=1)
def welcome_png() -> bytes:
    custom = os.path.join(HERE, "assets", "banner.png")
    if os.path.exists(custom):
        with open(custom, "rb") as f:
            return f.read()
    w, h = W * S, H * S
    img = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    d = ImageDraw.Draw(img)
    for y in range(h):  # soft white -> blue vertical gradient
        t = y / h
        d.line([(0, y), (w, y)], fill=(int(250 - 70 * t), int(252 - 52 * t), 255, 255))
    _glow(img, (-100 * S, -80 * S, 380 * S, 340 * S), (90, 150, 255), 90 * S, 170)
    _glow(img, (640 * S, 220 * S, 1100 * S, 640 * S), (56, 189, 248), 100 * S, 150)
    _glow(img, (300 * S, 300 * S, 700 * S, 620 * S), (120, 100, 255), 90 * S, 70)
    # board (left)
    bx, by, bs = 70 * S, 50 * S, 250 * S
    q = bs // 2
    _shadow(img, (bx, by + 14 * S, bx + bs, by + bs + 14 * S), 20 * S, 26 * S, 110)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([bx - 8 * S, by - 8 * S, bx + bs + 8 * S, by + bs + 8 * S], radius=26 * S, fill=(11, 42, 111))
    for i, (ox, oy) in enumerate([(0, 0), (q, 0), (q, q), (0, q)]):
        d.rounded_rectangle([bx + ox + 3 * S, by + oy + 3 * S, bx + ox + q - 3 * S, by + oy + q - 3 * S], radius=16 * S, fill=COL[i])
        d.rounded_rectangle([bx + ox + 26 * S, by + oy + 26 * S, bx + ox + q - 26 * S, by + oy + q - 26 * S], radius=12 * S, fill=(250, 252, 255))
        for a, b in [(0.34, 0.34), (0.66, 0.34), (0.34, 0.66), (0.66, 0.66)]:
            cx, cy = bx + ox + q * a, by + oy + q * b
            d.ellipse([cx - 10 * S, cy - 10 * S, cx + 10 * S, cy + 10 * S], fill=COL[i])
    d.ellipse([bx + q - 28 * S, by + q - 28 * S, bx + q + 28 * S, by + q + 28 * S], fill=(255, 255, 255), outline=(29, 78, 216), width=5 * S)
    gl = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(gl).rounded_rectangle([bx, by, bx + bs, by + q // 2], radius=20 * S, fill=(255, 255, 255, 60))
    img.alpha_composite(gl)
    # pawns + dice (right)
    _pawn(img, 470 * S, 262 * S, 130 * S, COL[3])
    _pawn(img, 940 * S, 250 * S, 120 * S, COL[0])
    _die(img, 730 * S, 40 * S, 140 * S, 6)
    _die(img, 585 * S, 70 * S, 90 * S, 4)
    _die(img, 800 * S, 195 * S, 100 * S, 1)
    # title
    d = ImageDraw.Draw(img)
    _centered(d, "LUDO KING", 318 * S, _font(88 * S), (11, 42, 111))
    pw = 560 * S
    px = (w - pw) // 2
    d.rounded_rectangle([px, 438 * S, px + pw, 492 * S], radius=27 * S, fill=(29, 78, 216))
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(ov).rounded_rectangle([px + 6 * S, 442 * S, px + pw - 6 * S, 464 * S], radius=12 * S, fill=(255, 255, 255, 55))
    img.alpha_composite(ov)
    d = ImageDraw.Draw(img)
    _centered(d, "T O U R N A M E N T", 443 * S, _font(36 * S), (255, 255, 255), shadow=None)
    out = io.BytesIO()
    img.convert("RGB").resize((W, H), Image.LANCZOS).save(out, "PNG", optimize=True)
    return out.getvalue()
