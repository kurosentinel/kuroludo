"""Smoke test of the whole turn loop with a fake Telegram bot (no network)."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from bot.db import DB
from bot.manager import Manager


@pytest.fixture
def fast_sleep(monkeypatch):
    real = asyncio.sleep

    async def quick(s, *a, **k):
        # keep the long AFK timers (>=30s) real so they never fire during the test
        await real(s if s >= 30 else 0)

    monkeypatch.setattr(asyncio, "sleep", quick)
    return real


def fake_bot():
    bot = MagicMock()
    n = {"i": 100}

    async def send_photo(*a, **k):
        n["i"] += 1
        return SimpleNamespace(message_id=n["i"])

    async def send_dice(chat_id, emoji):
        import random
        n["i"] += 1
        return SimpleNamespace(message_id=n["i"], dice=SimpleNamespace(value=random.randint(1, 6)))

    bot.send_photo = send_photo
    bot.send_dice = send_dice
    for name in ("edit_message_media", "delete_message", "send_message", "edit_message_text"):
        setattr(bot, name, AsyncMock(return_value=SimpleNamespace(message_id=1)))
    return bot


async def test_full_game_vs_bots(tmp_path, fast_sleep):
    real_sleep = fast_sleep
    db = DB(f"sqlite+aiosqlite:///{tmp_path}/t.db")
    await db.init()
    await db.touch(42, "Tester", "t", True)
    bot = fake_bot()
    mgr = Manager(bot, db)
    user = SimpleNamespace(id=42, full_name="Tester", is_premium=True)
    g = await mgr.open_lobby(7, user, vs_bots=2, private=True)
    assert g.state == "playing"

    async def press(cb):
        if cb.data.split(":")[2] == "roll":
            await mgr.on_roll(cb)
        else:
            await mgr.on_move(cb)

    def cb(data):
        m = SimpleNamespace(chat=SimpleNamespace(id=7), message_id=g.msg_id)
        return SimpleNamespace(data=data, message=m, from_user=user, answer=AsyncMock())

    for _ in range(30000):
        if 7 not in mgr.games:
            break
        await real_sleep(0.002)
        if g.state == "playing" and not g.current.is_bot and not mgr.lock(7).locked():
            if g.phase == "roll":
                await press(cb(f"lg:{g.gid}:roll"))
            else:
                await press(cb(f"lg:{g.gid}:mv:{g.movable[0]}"))
    assert g.state == "finished"
    assert 7 not in mgr.games
    u = await db.get(42)
    assert u.games == 1
    await mgr.shutdown()
    await db.close()
