"""Pillow board renderer. Returns PNG bytes."""
from __future__ import annotations

import io
import math
from collections import defaultdict

from PIL import Image, ImageDraw, ImageFont

CELL = 44
N = 15
SIZE = CELL * N
RING_N = 52
START_OFFSET = (0, 13, 26, 39)

RGB = [(231, 76, 60), (46, 204, 113), (241, 196, 15), (52, 152, 219)]
LIGHT = [(250, 219, 216), (213, 245, 227), (252, 243, 207), (214, 234, 248)]
DARK = (40, 40, 48)


def _build_ring():
    c = []
    c += [(x, 6) for x in range(1, 6)]
    c += [(6, y) for y in range(5, -1, -1)]
    c += [(7, 0), (8, 0)]
    c += [(8, y) for y in range(1, 6)]
    c += [(x, 6) for x in range(9, 15)]
    c += [(14, 7), (14, 8)]
    c += [(x, 8) for x in range(13, 8, -1)]
    c += [(8, y) for y in range(9, 15)]
    c += [(7, 14), (6, 14)]
    c += [(6, y) for y in range(13, 8, -1)]
    c += [(x, 8) for x in range(5, -1, -1)]
    c += [(0, 7), (0, 6)]
    assert len(c) == RING_N
    return c


RING = _build_ring()
HOME_COL = [
    [(x, 7) for x in range(1, 6)],
    [(7, y) for y in range(1, 6)],
    [(x, 7) for x in range(13, 8, -1)],
    [(7, y) for y in range(13, 8, -1)],
]
YARD_SPOTS = [
    [(1, 1), (4, 1), (1, 4), (4, 4)],
    [(10, 1), (13, 1), (10, 4), (13, 4)],
    [(10, 10), (13, 10), (10, 13), (13, 13)],
    [(1, 10), (4, 10), (1, 13), (4, 13)],
]
YARD_BOX = [(0, 0), (9, 0), (9, 9), (0, 9)]
FINISH_XY = [(6.45, 7.5), (7.5, 6.45), (8.55, 7.5), (7.5, 8.55)]
SAFE_STARS = [8, 21, 34, 47]

_BG = None


def _font(px):
    try:
        return ImageFont.load_default(size=px)
    except TypeError:  # old Pillow
        return ImageFont.load_default()


def _star(d, cx, cy, r, fill):
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
    d.polygon(pts, fill=fill)


def _background():
    global _BG
    if _BG is not None:
        return _BG.copy()
    img = Image.new("RGB", (SIZE, SIZE), (250, 250, 252))
    d = ImageDraw.Draw(img)
    # yards
    for c in range(4):
        bx, by = YARD_BOX[c]
        d.rectangle([bx * CELL, by * CELL, (bx + 6) * CELL, (by + 6) * CELL], fill=RGB[c])
        d.rounded_rectangle(
            [(bx + 0.7) * CELL, (by + 0.7) * CELL, (bx + 5.3) * CELL, (by + 5.3) * CELL],
            radius=CELL * 0.4, fill=(255, 255, 255))
        for (cx, cy) in YARD_SPOTS[c]:
            x, y = (cx + 0.5) * CELL, (cy + 0.5) * CELL
            r = CELL * 0.62
            d.ellipse([x - r, y - r, x + r, y + r], fill=LIGHT[c], outline=RGB[c], width=3)
    # ring cells
    for i, (cx, cy) in enumerate(RING):
        fill = (255, 255, 255)
        if i in START_OFFSET:
            fill = RGB[START_OFFSET.index(i)]
        d.rectangle([cx * CELL, cy * CELL, (cx + 1) * CELL, (cy + 1) * CELL],
                    fill=fill, outline=(120, 120, 130), width=1)
        if i in SAFE_STARS:
            _star(d, (cx + .5) * CELL, (cy + .5) * CELL, CELL * 0.33, (150, 150, 160))
    # home columns
    for c in range(4):
        for (cx, cy) in HOME_COL[c]:
            d.rectangle([cx * CELL, cy * CELL, (cx + 1) * CELL, (cy + 1) * CELL],
                        fill=LIGHT[c], outline=RGB[c], width=2)
    # centre triangles
    u = CELL
    tri = [
        [(6 * u, 6 * u), (7.5 * u, 7.5 * u), (6 * u, 9 * u)],
        [(6 * u, 6 * u), (9 * u, 6 * u), (7.5 * u, 7.5 * u)],
        [(9 * u, 6 * u), (9 * u, 9 * u), (7.5 * u, 7.5 * u)],
        [(6 * u, 9 * u), (9 * u, 9 * u), (7.5 * u, 7.5 * u)],
    ]
    for c in range(4):
        d.polygon(tri[c], fill=RGB[c], outline=(255, 255, 255))
    d.rectangle([0, 0, SIZE - 1, SIZE - 1], outline=DARK, width=3)
    _BG = img
    return img.copy()


def _token_cell(color, pos, idx):
    """-> (cell_x, cell_y, kind) in cell units (centre = +0.5 added by caller)."""
    if pos == -1:
        c, r = YARD_SPOTS[color][idx]
        return c + .5, r + .5, "yard"
    if pos <= 50:
        c, r = RING[(START_OFFSET[color] + pos) % RING_N]
        return c + .5, r + .5, "ring"
    if pos <= 55:
        c, r = HOME_COL[color][pos - 51]
        return c + .5, r + .5, "home"
    fx, fy = FINISH_XY[color]
    return fx, fy, "fin"


def render_board(players, active_color=None, hl_color=None, hl_tokens=()):
    """players: list of (color, [4 token positions]).  -> PNG bytes."""
    img = _background()
    d = ImageDraw.Draw(img)
    if active_color is not None:
        bx, by = YARD_BOX[active_color]
        d.rectangle([bx * CELL + 2, by * CELL + 2, (bx + 6) * CELL - 2, (by + 6) * CELL - 2],
                    outline=(255, 255, 255), width=5)
        d.rectangle([bx * CELL, by * CELL, (bx + 6) * CELL, (by + 6) * CELL],
                    outline=DARK, width=3)

    groups = defaultdict(list)
    for color, toks in players:
        for i, pos in enumerate(toks):
            x, y, kind = _token_cell(color, pos, i)
            groups[(round(x, 2), round(y, 2), kind if kind != "yard" else (color, i))].append((color, i))

    font_big = _font(int(CELL * 0.42))
    font_small = _font(int(CELL * 0.3))
    for (x, y, kind), items in groups.items():
        n = len(items)
        for k, (color, i) in enumerate(items):
            if n == 1:
                ox = oy = 0.0
            else:
                ang = 2 * math.pi * k / n
                ox, oy = 0.2 * math.cos(ang), 0.2 * math.sin(ang)
            r = CELL * (0.36 if n == 1 else 0.27)
            if kind == "fin":
                r = CELL * 0.17
            px, py = (x + ox) * CELL, (y + oy) * CELL
            if hl_color == color and i in hl_tokens:
                rr = r + 5
                d.ellipse([px - rr, py - rr, px + rr, py + rr], outline=(255, 215, 0), width=4)
            d.ellipse([px - r, py - r, px + r, py + r], fill=RGB[color], outline=DARK, width=2)
            d.ellipse([px - r + 3, py - r + 3, px + r - 3, py + r - 3], outline=(255, 255, 255), width=2)
            if kind != "fin":
                f = font_big if n == 1 else font_small
                d.text((px, py), str(i + 1), fill=(255, 255, 255), font=f, anchor="mm",
                       stroke_width=1, stroke_fill=DARK)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()
