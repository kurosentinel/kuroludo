"""Upstash Redis storage (rediss:// TLS URL). Falls back to in-memory fakeredis when no URL is set.

Keys
  u:{id}            hash   profile + economy + cosmetics
  users             set    all user ids
  premium           set    ids of Telegram Premium users
  lb:elo / lb:wins  zset   leaderboards (members: user id)
  pay:{charge_id}   hash   Stars payments
  daily:{id}:{day}  string one-shot daily-bonus lock
  stat              hash   counters (matches, stars)
  matches           list   last 200 match results (json)
"""
from __future__ import annotations

import json
import logging
import time
from types import SimpleNamespace
from typing import Optional

from .config import settings

log = logging.getLogger("ludo.db")


def today_idx() -> int:
    return int((time.time() + 19800) // 86400)  # IST day number


def _k(uid: int) -> str:
    return f"u:{uid}"


def _user(h: dict) -> Optional[SimpleNamespace]:
    if not h:
        return None
    i = lambda f, d=0: int(float(h.get(f, d) or d))
    owner = int(float(h.get("id", 0) or 0)) in settings.admin_ids
    return SimpleNamespace(owner=owner,
        id=i("id"), name=h.get("name", ""), username=h.get("username") or None, coins=i("coins"), xp=i("xp"),
        games=i("games"), wins=i("wins"), elo=i("elo", 1000), streak=i("streak"), last_daily=i("last_daily", -1),
        is_premium=owner or h.get("premium") == "1", banned=h.get("banned") == "1", theme=h.get("theme") or "classic",
        dice=h.get("dice") or "classic", owned=h.get("owned") or "[]", joined=float(h.get("joined") or 0))


class DB:
    def __init__(self, url: str | None = None):
        url = settings.redis_url if url is None else url
        self.volatile = False
        if not url or url == "memory":
            import fakeredis.aioredis as fr
            self.r = fr.FakeRedis(decode_responses=True)
            self.volatile = True
            log.warning("No UPSTASH_REDIS_URL set — using volatile in-memory storage (data is lost on restart)")
        else:
            import redis.asyncio as redis
            self.r = redis.from_url(url, decode_responses=True, health_check_interval=30, socket_keepalive=True,
                                    retry_on_timeout=True)

    async def init(self) -> None:
        await self.r.ping()

    async def close(self) -> None:
        try:
            await self.r.aclose()
        except Exception:
            pass

    # ---------------------------------------------------------------- users
    async def touch(self, uid: int, name: str, username: Optional[str], premium: bool) -> SimpleNamespace:
        key = _k(uid)
        if await self.r.hsetnx(key, "joined", time.time()):
            await self.r.hset(key, mapping=dict(id=uid, coins=settings.start_coins, xp=0, games=0, wins=0, elo=1000,
                                                streak=0, last_daily=-1, banned=0, theme="classic", dice="classic",
                                                owned="[]"))
            await self.r.sadd("users", uid)
        pipe = self.r.pipeline()
        pipe.hset(key, mapping=dict(name=name, username=username or "", premium=int(premium)))
        (pipe.sadd if premium else pipe.srem)("premium", uid)
        pipe.hgetall(key)
        return _user((await pipe.execute())[-1])

    async def get(self, uid: int) -> Optional[SimpleNamespace]:
        return _user(await self.r.hgetall(_k(uid)))

    async def coins(self, uid: int) -> int:
        return int(await self.r.hget(_k(uid), "coins") or 0)

    async def add_coins(self, uid: int, amount: int) -> None:
        await self.r.hincrby(_k(uid), "coins", int(amount))

    async def charge(self, uid: int, amount: int) -> bool:
        if amount <= 0:
            return True
        new = await self.r.hincrby(_k(uid), "coins", -int(amount))
        if new < 0:
            await self.r.hincrby(_k(uid), "coins", int(amount))
            return False
        return True

    async def set_ban(self, uid: int, banned: bool) -> bool:
        if not await self.r.exists(_k(uid)):
            return False
        await self.r.hset(_k(uid), "banned", int(banned))
        return True

    async def all_ids(self) -> list:
        ids = list(await self.r.smembers("users"))
        pipe = self.r.pipeline()
        for i in ids:
            pipe.hget(_k(i), "banned")
        flags = await pipe.execute()
        return [int(i) for i, f in zip(ids, flags) if f != "1"]

    async def counts(self) -> dict:
        stat = await self.r.hgetall("stat")
        return dict(users=await self.r.scard("users"), premium=await self.r.scard("premium"),
                    matches=int(stat.get("matches", 0)), stars=int(stat.get("stars", 0)))

    async def top(self, by: str = "elo", n: int = 10) -> list:
        board = "lb:wins" if by == "wins" else "lb:elo"
        ids = await self.r.zrevrange(board, 0, n - 1)
        pipe = self.r.pipeline()
        for i in ids:
            pipe.hmget(_k(i), "name", "elo", "wins", "games", "premium")
        rows = await pipe.execute()
        return [SimpleNamespace(id=int(i), name=r[0] or "Player", elo=int(r[1] or 1000), wins=int(r[2] or 0),
                                games=int(r[3] or 0), is_premium=r[4] == "1") for i, r in zip(ids, rows)]

    async def rank(self, uid: int) -> Optional[int]:
        r = await self.r.zrevrank("lb:elo", uid)
        return None if r is None else r + 1

    # ---------------------------------------------------------------- daily
    async def daily(self, uid: int) -> tuple:
        """-> (ok, amount, streak)"""
        u = await self.get(uid)
        day = today_idx()
        if not await self.r.set(f"daily:{uid}:{day}", 1, nx=True, ex=172800):
            return False, 0, u.streak
        streak = u.streak + 1 if u.last_daily == day - 1 else 1
        amt = settings.daily_base + min(streak, 7) * 50
        if u.is_premium:
            amt = int(amt * 1.5)
        pipe = self.r.pipeline()
        pipe.hset(_k(uid), mapping=dict(streak=streak, last_daily=day))
        pipe.hincrby(_k(uid), "coins", amt)
        await pipe.execute()
        return True, amt, streak

    # ------------------------------------------------------------- payments
    async def record_payment(self, charge_id: str, uid: int, stars: int, coins: int) -> bool:
        if not await self.r.hsetnx(f"pay:{charge_id}", "uid", uid):
            return False
        pipe = self.r.pipeline()
        pipe.hset(f"pay:{charge_id}", mapping=dict(stars=stars, coins=coins, ts=time.time(), refunded=0))
        pipe.hincrby(_k(uid), "coins", coins)
        pipe.hincrby("stat", "stars", stars)
        await pipe.execute()
        return True

    async def mark_refunded(self, charge_id: str) -> Optional[SimpleNamespace]:
        h = await self.r.hgetall(f"pay:{charge_id}")
        if not h or h.get("refunded") == "1":
            return None
        await self.r.hset(f"pay:{charge_id}", "refunded", 1)
        uid, coins, stars = int(h["uid"]), int(h["coins"]), int(h["stars"])
        if await self.r.hincrby(_k(uid), "coins", -coins) < 0:
            await self.r.hset(_k(uid), "coins", 0)
        await self.r.hincrby("stat", "stars", -stars)
        return SimpleNamespace(user_id=uid, coins=coins, stars=stars)

    # -------------------------------------------------------------- results
    async def record_result(self, game, payouts: dict) -> None:
        humans = [p for p in game.players if p.user_id > 0]
        users = {p.user_id: await self.get(p.user_id) for p in humans}
        ratings = [u.elo for u in users.values() if u]
        avg = sum(ratings) / len(ratings) if ratings else 1000
        pipe = self.r.pipeline()
        for p in humans:
            u = users[p.user_id]
            if not u:
                continue
            win = p.rank == 1
            exp = 1 / (1 + 10 ** ((avg - u.elo) / 400))
            elo = max(100, u.elo + round(24 * ((1.0 if win else 0.0) - exp)))
            gain = int((40 if win else 10) * (1.5 if u.is_premium else 1))
            k = _k(p.user_id)
            pipe.hset(k, "elo", elo)
            pipe.hincrby(k, "games", 1)
            pipe.hincrby(k, "xp", gain)
            if win:
                pipe.hincrby(k, "wins", 1)
            if payouts.get(p.user_id):
                pipe.hincrby(k, "coins", int(payouts[p.user_id]))
            pipe.zadd("lb:elo", {str(p.user_id): elo})
            pipe.zadd("lb:wins", {str(p.user_id): u.wins + (1 if win else 0)})
        winner = next((p.user_id for p in game.players if p.rank == 1), 0)
        pipe.hincrby("stat", "matches", 1)
        pipe.lpush("matches", json.dumps(dict(ts=time.time(), winner=winner,
                                              players=[[p.user_id, p.name, p.rank] for p in game.players])))
        pipe.ltrim("matches", 0, 199)
        await pipe.execute()

    # ----------------------------------------------------- shop / cosmetics
    async def profile(self, uid: int) -> dict:
        from .items import CATALOG
        u = await self.get(uid)
        return dict(uid=u.id, name=u.name, coins=u.coins, wins=u.wins, games=u.games, elo=u.elo, xp=u.xp,
                    streak=u.streak, premium=u.is_premium, owner=u.owner, theme=u.theme, dice=u.dice,
                    owned=(list(CATALOG) if u.owner else json.loads(u.owned or "[]")),
                    can_daily=u.last_daily != today_idx() and not await self.r.exists(f"daily:{uid}:{today_idx()}"),
                    rank=await self.rank(uid))

    async def buy(self, uid: int, item: str) -> tuple:
        from .items import CATALOG
        it = CATALOG.get(item)
        if not it:
            return False, "Item not found"
        u = await self.get(uid)
        owned = json.loads(u.owned or "[]")
        if item in owned or (it["price"] == 0 and not it.get("premium")):
            return False, "You already have this item"
        if it.get("premium") and not u.is_premium:
            return False, "This item is for Telegram Premium users only"
        if not await self.charge(uid, it["price"]):
            return False, f"Not enough coins (need {it['price']})"
        owned.append(item)
        await self.r.hset(_k(uid), "owned", json.dumps(owned))
        return True, "Purchased!"

    async def equip(self, uid: int, item: str) -> tuple:
        from .items import CATALOG
        it = CATALOG.get(item)
        if not it:
            return False, "Item not found"
        u = await self.get(uid)
        owned = json.loads(u.owned or "[]")
        free = it["price"] == 0 and not it.get("premium")
        if not (u.owner or free or item in owned or (it.get("premium") and u.is_premium)):
            return False, "Buy it first"
        await self.r.hset(_k(uid), "theme" if it["kind"] == "theme" else "dice", item.split(":")[1])
        return True, "Equipped"
