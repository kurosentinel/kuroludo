import random

from bot.ai import choose
from bot.board import render_board
from bot.engine import FINISH, YARD, Game, abs_idx


def mk(n=2, quick=True):
    g = Game(gid="t", chat_id=1, host_id=1, quick=quick)
    g.add_player(1, "A")
    for _ in range(n - 1):
        g.add_bot()
    assert g.start()
    return g


def test_needs_six_to_leave_yard():
    g = mk()
    p = g.current
    assert g.roll(3).kind == "nomove"
    g.end_turn(False)
    p = g.current
    assert g.roll(6).kind == "moves"
    r = g.move(g.movable[0])
    assert r.extra and p.tokens.count(0) == 1


def test_exact_finish():
    g = mk()
    p = g.current
    p.tokens = [54, YARD, YARD, YARD]
    assert g.roll(3).kind == "nomove"
    g.end_turn(False)
    g = mk()
    p = g.current
    p.tokens = [54, YARD, YARD, YARD]
    assert g.roll(2).kind == "moves"
    r = g.move(0)
    assert r.finished and p.tokens[0] == FINISH


def test_capture_and_safe_square():
    g = mk()
    a, b = g.players[0], g.players[1]
    # put b token on a's ring square pos 5
    a.tokens = [2, YARD, YARD, YARD]
    target = abs_idx(a.color, 5)
    b.tokens = [(target - 0 - b.color * 0) % 52, YARD, YARD, YARD]
    # convert abs target to b's relative pos
    from bot.engine import START_OFFSET
    b.tokens[0] = (target - START_OFFSET[b.color]) % 52
    g.roll(3)
    r = g.move(0)
    assert r.captured and b.tokens[0] == YARD and r.extra
    # safe square: no capture
    g = mk()
    a, b = g.players[0], g.players[1]
    a.tokens = [5, YARD, YARD, YARD]
    safe_abs = abs_idx(a.color, 8)  # pos 8 is a star square for every colour
    b.tokens = [(safe_abs - START_OFFSET[b.color]) % 52, YARD, YARD, YARD]
    g.roll(3)
    r = g.move(0)
    assert not r.captured


def test_triple_six_cancels():
    g = mk()
    p = g.current
    p.tokens = [10, 10, 10, 10]
    assert g.roll(6).kind == "moves"
    g.move(g.movable[0])
    g.end_turn(True)
    assert g.roll(6).kind == "moves"
    g.move(g.movable[0])
    g.end_turn(True)
    assert g.roll(6).kind == "triple"


def test_roundtrip():
    g = mk(3)
    g2 = Game.from_dict(g.to_dict())
    assert g2.to_dict() == g.to_dict()


def test_full_random_games_terminate():
    for n in (2, 3, 4):
        for quick in (True, False):
            for _ in range(15):
                g = mk(n, quick)
                steps = 0
                while g.state == "playing" and steps < 20000:
                    steps += 1
                    d = random.randint(1, 6)
                    res = g.roll(d)
                    p = g.current
                    if res.kind == "moves":
                        tok = choose(g, p, d, res.moves)
                        mr = g.move(tok)
                        g.end_turn(mr.extra)
                    else:
                        g.end_turn(False)
                assert g.state == "finished", (n, quick)
                assert sorted(p.rank for p in g.players) == list(range(1, n + 1))


def test_board_renders():
    png = render_board([(0, [YARD, 3, 55, FINISH]), (1, [0, 0, 20, 51])], 0, 0, [1])
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 5000
