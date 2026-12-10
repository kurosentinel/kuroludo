"""Knockout tournaments (4 or 8 players, 1v1 quick matches).

Entry fees are VIRTUAL game coins only. The pool minus a 10% burn goes to the champion.
"""
from __future__ import annotations

import asyncio
import logging
import random
import secrets
import time
from typing import Awaitable, Callable, Optional

log = logging.getLogger("ludo.tour")
SIZES = (4, 8)
ENTRIES = (0, 50, 100, 250, 500, 1000)
FEE_PCT = 10
MAX_OPEN = 20
ROUND_NAME = {1: "Round 1", 2: "Semi", 3: "Final"}


class Tournament:
    def __init__(self, tid: str, size: int, entry: int, creator: int, chat_id: int = 0):
        self.id, self.size, self.entry, self.creator, self.chat_id = tid, size, entry, creator, chat_id
        self.players: list[dict] = []
        self.status = "open"  # open | running | done | cancelled
        self.round = 0
        self.rounds = 2 if size == 4 else 3
        self.matches: dict[str, tuple] = {}
        self.winners: list[dict] = []
        self.pending = 0
        self.champion: Optional[dict] = None
        self.msg_id = 0
        self.created = time.time()

    @property
    def pool(self) -> int:
        return self.entry * self.size

    @property
    def prize(self) -> int:
        return self.pool - self.pool * FEE_PCT // 100

    def stage(self) -> str:
        left = self.rounds - self.round + 1
        return {1: "Final", 2: "Semi-final"}.get(left, f"Round {self.round}")


class TourManager:
    def __init__(self, hub, db):
        self.hub, self.db = hub, db
        self.items: dict[str, Tournament] = {}
        self.notifier: Optional[Callable[[Tournament, str], Awaitable[None]]] = None

    # ------------------------------------------------------------ views
    def view(self, t: Tournament, uid: int) -> dict:
        return dict(id=t.id, size=t.size, entry=t.entry, prize=t.prize, status=t.status,
                    stage=t.stage() if t.status == "running" else "", joined=any(p["uid"] == uid for p in t.players),
                    players=[p["name"] for p in t.players], creator=t.creator == uid,
                    champion=t.champion["name"] if t.champion else "")

    def listing(self, uid: int) -> list:
        vis = [t for t in self.items.values() if t.status in ("open", "running") or (t.status == "done" and time.time() - t.created < 3600)]
        vis.sort(key=lambda t: ({"open": 0, "running": 1, "done": 2}[t.status], -t.created))
        return [self.view(t, uid) for t in vis[:15]]

    async def _push_list(self, uids) -> None:
        for u in set(uids):
            await self.hub.push_user(u, {"t": "tlist", "items": self.listing(u)})

    async def _tell(self, t: Tournament, text: str) -> None:
        for p in t.players:
            await self.hub.push_user(p["uid"], {"t": "toast", "m": text})

    async def _notify(self, t: Tournament, kind: str) -> None:
        if self.notifier and t.chat_id:
            try:
                await self.notifier(t, kind)
            except Exception:
                log.exception("tour notifier")

    # ------------------------------------------------------------ websocket entry
    async def handle(self, ws, ctx: dict, d: dict) -> None:
        k, uid = d.get("t"), ctx["uid"]
        if k == "tlist":
            return await self.hub._send(ws, {"t": "tlist", "items": self.listing(uid)})
        if k == "tcreate":
            err, t = await self.create(ctx, d.get("size"), d.get("entry"))
        elif k == "tjoin":
            err, t = await self.join(str(d.get("id", "")), ctx)
        else:
            err, t = await self.leave(str(d.get("id", "")), uid)
        if err:
            await self.hub._send(ws, {"t": "toast", "m": err})
        await self._push_list([uid] + [p["uid"] for p in (t.players if t else [])])

    # ------------------------------------------------------------ lifecycle
    async def create(self, ctx: dict, size, entry, chat_id: int = 0):
        if size not in SIZES or entry not in ENTRIES:
            return "Invalid settings", None
        if sum(1 for t in self.items.values() if t.status == "open") >= MAX_OPEN:
            return "Abhi bahut saare tournaments open hain", None
        t = Tournament(secrets.token_hex(2).upper(), size, entry, ctx["uid"], chat_id)
        self.items[t.id] = t
        err, _ = await self.join(t.id, ctx)
        if err:
            self.items.pop(t.id, None)
            return err, None
        return None, t

    async def join(self, tid: str, ctx: dict):
        t = self.items.get(tid)
        if not t or t.status != "open":
            return "Tournament is not open", t
        if any(p["uid"] == ctx["uid"] for p in t.players):
            return "You have already joined", t
        if len(t.players) >= t.size:
            return "Tournament is full", t
        if t.entry and not await self.db.charge(ctx["uid"], t.entry):
            return f"Entry is {t.entry} coins — you don't have enough", t
        prof = await self.db.profile(ctx["uid"])
        t.players.append(dict(uid=ctx["uid"], name=ctx["name"], premium=ctx.get("premium", False),
                              photo=ctx.get("photo"), dice=prof["dice"]))
        await self._notify(t, "update")
        if len(t.players) == t.size:
            asyncio.create_task(self._start(t))
        return None, t

    async def leave(self, tid: str, uid: int):
        t = self.items.get(tid)
        if not t or t.status != "open":
            return "You can't leave now", t
        p = next((x for x in t.players if x["uid"] == uid), None)
        if not p:
            return "You are not in this tournament", t
        t.players.remove(p)
        if t.entry:
            await self.db.add_coins(uid, t.entry)
        if not t.players:
            t.status = "cancelled"
            await self._notify(t, "cancel")
        else:
            await self._notify(t, "update")
        return None, t

    async def cancel(self, t: Tournament, why: str) -> None:
        if t.status in ("done", "cancelled"):
            return
        t.status = "cancelled"
        if t.entry:
            for p in t.players:
                await self.db.add_coins(p["uid"], t.entry)
        await self._tell(t, f"🛑 Tournament {t.id} cancelled: {why}. Entry refunded.")
        await self._notify(t, "cancel")

    async def _start(self, t: Tournament) -> None:
        t.status = "running"
        random.shuffle(t.players)
        await self._notify(t, "start")
        await self._tell(t, f"🏆 Tournament {t.id} has started! Preparing your match…")
        await asyncio.sleep(2 * self.hub.tempo)
        await self._round(t, list(t.players))

    async def _round(self, t: Tournament, plist: list) -> None:
        t.round += 1
        t.winners, t.pending = [], len(plist) // 2
        await self._notify(t, "update")
        for i in range(0, len(plist), 2):
            a, b = plist[i], plist[i + 1]

            async def over(room, winner_uid, _a=a, _b=b):
                await self.on_match_over(t, room.code, winner_uid, _a, _b)

            code = await self.hub.create_match(a, b, over)
            t.matches[code] = (a["uid"], b["uid"])
        await self._push_list(p["uid"] for p in t.players)

    async def on_match_over(self, t: Tournament, code: str, winner_uid: Optional[int], a: dict, b: dict) -> None:
        if code not in t.matches or t.status != "running":
            return
        t.matches.pop(code)
        win = next((p for p in (a, b) if p["uid"] == winner_uid), None) or random.choice([a, b])
        lose = b if win is a else a
        t.winners.append(win)
        await self.hub.push_user(lose["uid"], {"t": "toast", "m": f"😔 Tournament {t.id} se out ho gaye"})
        t.pending -= 1
        if t.pending > 0:
            return
        if len(t.winners) == 1:
            return await self._finish(t, win)
        await self._tell(t, f"✅ Round khatam — next: {t.stage()}")
        await asyncio.sleep(4 * self.hub.tempo)
        await self._round(t, t.winners[:])

    async def _finish(self, t: Tournament, champ: dict) -> None:
        t.status, t.champion = "done", champ
        await self.db.add_coins(champ["uid"], t.prize)
        await self.hub.push_user(champ["uid"], {"t": "toast", "m": f"🏆 You are the Champion! +{t.prize} 🪙"})
        await self._tell(t, f"🏁 Tournament {t.id} khatam — Champion: {champ['name']} 🏆")
        await self._notify(t, "done")
        await self._push_list(p["uid"] for p in t.players)
