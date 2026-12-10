"""Pure Ludo game engine (no Telegram code) so it can be unit-tested.

Token position model (per token):
    -1        -> in yard
    0..50     -> on the main ring (0 = own start square)
    51..55    -> home column
    56        -> finished (home centre)
"""
from __future__ import annotations

import random
import secrets
import time
from dataclasses import asdict, dataclass, field
from typing import Optional

RING = 52
FINISH = 56
YARD = -1
START_OFFSET = (0, 13, 26, 39)
SAFE_ABS = frozenset({0, 8, 13, 21, 26, 34, 39, 47})
MAX_PLAYERS = 4
BOT_NAMES = ["Bolt", "Zoya", "Rocky", "Mira", "Vikram", "Tara"]


def abs_idx(color: int, pos: int) -> Optional[int]:
    """Absolute ring index of a token, or None if not on the ring."""
    if 0 <= pos <= 50:
        return (START_OFFSET[color] + pos) % RING
    return None


@dataclass
class Player:
    user_id: int
    name: str
    color: int = -1
    is_bot: bool = False
    premium: bool = False
    tokens: list = field(default_factory=lambda: [YARD] * 4)
    rank: int = 0
    timeouts: int = 0
    fee_paid: bool = False
    left: bool = False  # AFK / left -> bot controlled, no payout


@dataclass
class RollResult:
    kind: str  # "moves" | "nomove" | "triple"
    moves: list


@dataclass
class MoveResult:
    token: int
    src: int
    dst: int
    captured: list  # list of (Player, token_index)
    finished: bool
    extra: bool
    won: bool
    game_over: bool


@dataclass
class Game:
    gid: str
    chat_id: int
    host_id: int
    quick: bool = True
    one_kill: bool = False  # "kill one and win" mode
    bet: int = 0
    turn_seconds: int = 45
    state: str = "lobby"  # lobby | playing | finished
    turn: int = 0
    phase: str = "roll"  # roll | move
    dice: int = 0
    sixes: int = 0
    movable: list = field(default_factory=list)
    msg_id: int = 0
    seq: int = 0
    created: float = field(default_factory=time.time)
    note: str = ""
    players: list = field(default_factory=list)
    ranks: list = field(default_factory=list)

    # ---------- lobby ----------
    @staticmethod
    def new_id() -> str:
        return secrets.token_hex(3)

    def by_id(self, uid: int) -> Optional[Player]:
        return next((p for p in self.players if p.user_id == uid), None)

    def add_player(self, uid: int, name: str, premium: bool = False) -> Optional[Player]:
        if self.state != "lobby" or len(self.players) >= MAX_PLAYERS or self.by_id(uid):
            return None
        p = Player(uid, name, premium=premium)
        self.players.append(p)
        return p

    def add_bot(self) -> Optional[Player]:
        if self.state != "lobby" or len(self.players) >= MAX_PLAYERS:
            return None
        n = sum(1 for p in self.players if p.is_bot)
        p = Player(-(n + 1), BOT_NAMES[n % len(BOT_NAMES)], is_bot=True)
        self.players.append(p)
        return p

    def remove_player(self, uid: int) -> None:
        self.players = [p for p in self.players if p.user_id != uid]

    @property
    def humans(self) -> list:
        return [p for p in self.players if not p.is_bot or p.left]

    @property
    def pot(self) -> int:
        return self.bet * sum(1 for p in self.players if p.fee_paid)

    def start(self) -> bool:
        if self.state != "lobby" or len(self.players) < 2:
            return False
        random.shuffle(self.players)
        colors = {2: [0, 2], 3: [0, 1, 2], 4: [0, 1, 2, 3]}[len(self.players)]
        for p, c in zip(self.players, colors):
            p.color = c
        self.players.sort(key=lambda p: p.color)
        self.state = "playing"
        self.turn = 0
        self.phase = "roll"
        self.seq += 1
        return True

    # ---------- rules ----------
    @property
    def current(self) -> Player:
        return self.players[self.turn]

    @staticmethod
    def _dest(p: Player, tok: int, d: int) -> Optional[int]:
        pos = p.tokens[tok]
        if pos == YARD:
            return 0 if d == 6 else None
        n = pos + d
        return n if n <= FINISH else None

    def preview(self, p: Player, tok: int, d: int):
        """-> (dst, [(uid, token_idx) captured]) or None if illegal."""
        dst = self._dest(p, tok, d)
        if dst is None:
            return None
        caps = []
        a = abs_idx(p.color, dst)
        if a is not None and a not in SAFE_ABS:
            for q in self.players:
                if q is p:
                    continue
                for i, pos in enumerate(q.tokens):
                    if abs_idx(q.color, pos) == a:
                        caps.append((q.user_id, i))
        return dst, caps

    def legal_moves(self, p: Player, d: int) -> list:
        return [i for i in range(4) if self._dest(p, i, d) is not None]

    def roll(self, d: int) -> RollResult:
        assert self.state == "playing" and self.phase == "roll"
        p = self.current
        self.dice = d
        self.sixes = self.sixes + 1 if d == 6 else 0
        if self.sixes >= 3:
            self.sixes = 0
            self.movable = []
            return RollResult("triple", [])
        mv = self.legal_moves(p, d)
        self.movable = mv
        if not mv:
            return RollResult("nomove", [])
        self.phase = "move"
        self.seq += 1
        return RollResult("moves", mv)

    def move(self, tok: int) -> MoveResult:
        assert self.phase == "move" and tok in self.movable
        p, d = self.current, self.dice
        src = p.tokens[tok]
        dst, caps = self.preview(p, tok, d)
        p.tokens[tok] = dst
        captured = []
        for uid, i in caps:
            q = self.by_id(uid)
            q.tokens[i] = YARD
            captured.append((q, i))
        finished = dst == FINISH
        won = all(t == FINISH for t in p.tokens)
        killwin = self.one_kill and bool(captured) and not won
        if won or killwin:
            p.rank = len(self.ranks) + 1
            self.ranks.append(p.user_id)
        won = won or killwin
        over = self._check_over()
        extra = (d == 6 or bool(captured) or finished) and not won and not over
        self.movable = []
        self.phase = "roll"
        return MoveResult(tok, src, dst, captured, finished, extra, won, over)

    def _check_over(self) -> bool:
        unranked = [p for p in self.players if p.rank == 0]
        over = (self.quick and bool(self.ranks)) or len(unranked) <= 1
        if over:
            # rank remaining players by progress
            rest = sorted(unranked, key=lambda p: -sum(max(t, 0) for t in p.tokens))
            for p in rest:
                p.rank = len(self.ranks) + 1
                self.ranks.append(p.user_id)
            self.state = "finished"
        return over

    def end_turn(self, extra: bool) -> None:
        self.phase = "roll"
        self.movable = []
        self.seq += 1
        if self.state != "playing":
            return
        if extra and self.current.rank == 0:
            return
        self.sixes = 0
        n = len(self.players)
        for _ in range(n):
            self.turn = (self.turn + 1) % n
            if self.current.rank == 0:
                break

    # ---------- persistence ----------
    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Game":
        d = dict(d)
        players = [Player(**p) for p in d.pop("players")]
        g = cls(**d)
        g.players = players
        return g
