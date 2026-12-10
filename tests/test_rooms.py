"""End-to-end: real aiohttp server + WebSocket client plays a full game vs bots."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

from bot.auth import sign_init_data, validate_init_data, AuthError
from bot.db import DB
from bot.rooms import Hub
from bot.web import setup_routes

TOKEN = "123456:TESTTOKEN"


def test_auth_roundtrip_and_tamper():
    data = sign_init_data({"id": 5, "first_name": "A"}, TOKEN)
    assert validate_init_data(data, TOKEN)["id"] == 5
    with pytest.raises(AuthError):
        validate_init_data(data, "999:OTHER")
    with pytest.raises(AuthError):
        validate_init_data(data.replace("first_name", "first_nam3"), TOKEN)
    with pytest.raises(AuthError):
        validate_init_data("", TOKEN)


async def test_full_game_over_websocket(tmp_path, monkeypatch):
    import bot.config as cfg
    monkeypatch.setattr(cfg.settings, "bot_token", TOKEN)
    db = DB("memory")
    await db.init()
    hub = Hub(db, TOKEN)
    hub.tempo = 0.01
    app = web.Application()
    setup_routes(app, hub, db, MagicMock())
    server = TestServer(app)
    await server.start_server()
    init = sign_init_data({"id": 42, "first_name": "Tester", "is_premium": True}, TOKEN)
    async with ClientSession() as s, s.ws_connect(server.make_url("/ws")) as ws:
        await ws.send_json({"initData": init, "room": ""})
        hello = await ws.receive_json()
        assert hello["t"] == "hello" and hello["me"]["uid"] == 42
        assert (await ws.receive_json())["t"] == "home"
        await ws.send_json({"t": "create", "bots": 2, "solo": True, "mode": "quick"})
        st, over, moves = None, False, 0
        for _ in range(4000):
            m = await asyncio.wait_for(ws.receive_json(), 30)
            if "st" in m:
                st = m["st"]
            if m.get("k") == "over":
                over = True
                break
            if st and st["status"] == "playing" and st["cur"] == 42 and m.get("t") in ("st", "ev"):
                if st["phase"] == "roll":
                    await ws.send_json({"t": "roll"})
                elif st["phase"] == "move" and st["movable"]:
                    await ws.send_json({"t": "move", "tok": st["movable"][0]})
                    moves += 1
        assert over, "game never finished"
        assert st["ranks"] and sorted(p["rank"] for p in st["players"]) == [1, 2, 3]
    u = await db.get(42)
    assert u.games == 1
    # API requires valid initData
    async with ClientSession() as s:
        r = await s.post(server.make_url("/api/me"), json={"initData": "bad"})
        assert r.status == 401
        r = await s.post(server.make_url("/api/me"), json={"initData": init})
        assert (await r.json())["uid"] == 42
        r = await s.get(server.make_url("/app/config.js"))
        assert "LUDO_KING_TOURNAMENT_APP" in await r.text()
        r = await s.get(server.make_url("/app/"))
        assert r.status == 200 and "Ludo King" in await r.text()
    await hub.shutdown()
    await server.close()
    await db.close()


async def test_tournament_runs_to_champion(tmp_path):
    db = DB("memory")
    await db.init()
    hub = Hub(db, TOKEN)
    hub.tempo = 0.01
    ctxs = []
    for uid in (1, 2, 3, 4):
        await db.touch(uid, f"P{uid}", None, False)
        ctxs.append(dict(uid=uid, name=f"P{uid}", premium=False, photo=None))
    err, t = await hub.tours.create(ctxs[0], 4, 100)
    assert err is None and t.entry == 100
    assert await db.coins(1) == 900
    for c in ctxs[1:3]:
        assert (await hub.tours.join(t.id, c))[0] is None
    assert (await hub.tours.join(t.id, ctxs[1]))[0]  # already joined
    err, _ = await hub.tours.leave(t.id, 3)
    assert err is None and await db.coins(3) == 1000  # refunded
    assert (await hub.tours.join(t.id, ctxs[2]))[0] is None
    assert (await hub.tours.join(t.id, ctxs[3]))[0] is None
    for _ in range(600):
        if t.status == "done":
            break
        await asyncio.sleep(0.1)
    assert t.status == "done", (t.status, t.round, t.pending)
    assert t.champion and t.prize == 360
    total = sum([await db.coins(u) for u in (1, 2, 3, 4)])
    assert total == 4 * 1000 - 400 + 360  # 10% of the pool burned
    await hub.shutdown()
    await db.close()
