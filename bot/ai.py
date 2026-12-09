"""Simple heuristic AI used for bot players and AFK takeover."""
from __future__ import annotations

import random

from .engine import FINISH, RING, SAFE_ABS, YARD, Game, Player, abs_idx


def _in_danger(game: Game, me: Player, pos: int) -> bool:
    a = abs_idx(me.color, pos)
    if a is None or a in SAFE_ABS:
        return False
    for q in game.players:
        if q is me:
            continue
        for t in q.tokens:
            b = abs_idx(q.color, t)
            if b is not None and 1 <= (a - b) % RING <= 6:
                return True
    return False


def choose(game: Game, me: Player, d: int, moves: list) -> int:
    best, best_score = moves[0], -1e9
    for tok in moves:
        dst, caps = game.preview(me, tok, d)
        pos = me.tokens[tok]
        s = random.random()  # tie-breaker
        if caps:
            s += 100
        if dst == FINISH:
            s += 90
        if pos == YARD:
            s += 70
        if dst >= 51:
            s += 40
        a = abs_idx(me.color, dst)
        if a is not None and a in SAFE_ABS:
            s += 35
        if pos >= 0 and _in_danger(game, me, pos):
            s += 45
        if dst < 51 and _in_danger(game, me, dst):
            s -= 40
        s += dst * 0.3
        if s > best_score:
            best, best_score = tok, s
    return best
