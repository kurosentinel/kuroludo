"""Real-time rooms for the Mini App (WebSocket). Server-authoritative; reuses engine + AI."""
from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from typing import Awaitable, Callable, Optional

from aiohttp import WSMsgType, web

from . import ai
from .auth import AuthError, validate_init_data
from .db import DB
from .engine import FINISH, YARD, Game

log = logging.getLogger("ludo.rooms")

CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
MODES = {"classic", "quick", "onekill"}
BETS = [0, 50, 100, 250, 500, 1000]
TIMERS = [15, 20, 30, 45, 60]
EMOJIS = {"😀", "😂", "😎", "😍", "😡", "😭", "👏", "🔥", "😈", "🎉", "🙏", "💀", "🤯", "🥳", "👍", "😴"}
FEE_PCT = 5


class Room:
    def __init__(self, code: str, game: Game, mode: str):
        self.code = code
        self.game = game
        self.mode = mode
        self.conns: dict[int, set] = {}
        self.info: dict[int, dict] = {}
        self.lock = asyncio.Lock()
        self.task: Optional[asyncio.Task] = None
        self.deadline = 0.0
        self.created = time.time()
        self.last_active = time.time()
        self.tg_chat_id = 0
        self.tg_msg_id = 0
        self.next_code: Optional[str] = None
        self.payouts: dict = {}
        self.chat_ts: dict[int, float] = {}
        self.closed = False
        self.on_over = None  # async (room, winner_uid|None) — used by tournaments


class Hub:
    def __init__(self, db: DB, token: str):
        self.db, self.token = db, token
        self.rooms: dict[str, Room] = {}
        self.user_room: dict[int, str] = {}
        self.notifier: Optional[Callable[[Room, str], Awaitable[None]]] = None
        self.rng = random.SystemRandom()
        self.tempo = 1.0  # animation delay multiplier (tests use ~0)
        self.sockets: dict[int, set] = {}
        from .tournament import TourManager
        self.tours = TourManager(self, db)
        self._janitor: Optional[asyncio.Task] = None

    # ------------------------------------------------------------ plumbing
    def start_background(self) -> None:
        if not self._janitor:
            self._janitor = asyncio.create_task(self._janitor_loop())

    async def shutdown(self) -> None:
        if self._janitor:
            self._janitor.cancel()
        for r in list(self.rooms.values()):
            if r.task:
                r.task.cancel()

    def _notify(self, room: Room, kind: str) -> None:
        if self.notifier and room.tg_chat_id:
            asyncio.create_task(self._safe_notify(room, kind))

    async def _safe_notify(self, room: Room, kind: str) -> None:
        try:
            await self.notifier(room, kind)
        except Exception:
            log.exception("notifier failed")

    def snap(self, room: Room) -> dict:
        g = room.game
        playing = g.state == "playing"
        pl = []
        for p in g.players:
            pl.append(dict(
                uid=p.user_id, name=p.name, color=p.color, tokens=p.tokens, rank=p.rank,
                bot=bool(p.is_bot and not p.left), left=p.left,
                online=bool(room.conns.get(p.user_id)) or (p.is_bot and not p.left),
                premium=p.premium, photo=room.info.get(p.user_id, {}).get("photo"),
                theme=room.info.get(p.user_id, {}).get("dice", "classic")))
        return dict(
            code=room.code, status=g.state, mode=room.mode, bet=g.bet, pot=g.pot, host=g.host_id,
            players=pl, cur=g.current.user_id if playing else None, phase=g.phase if playing else "",
            dice=g.dice, movable=list(g.movable), deadline=int(room.deadline * 1000) if room.deadline else 0,
            ts=int(time.time() * 1000), timer=g.turn_seconds, ranks=g.ranks, payouts=room.payouts,
            next_code=room.next_code)

    async def _send(self, ws, msg: dict) -> None:
        try:
            await ws.send_json(msg)
        except Exception:
            pass

    async def broadcast(self, room: Room, msg: dict) -> None:
        for conns in list(room.conns.values()):
            for ws in list(conns):
                await self._send(ws, msg)

    async def push_state(self, room: Room) -> None:
        await self.broadcast(room, {"t": "st", "st": self.snap(room)})

    async def push_user(self, uid: int, msg: dict) -> None:
        for ws in list(self.sockets.get(uid, ())):
            await self._send(ws, msg)

    async def create_match(self, a: dict, b: dict, on_over, timer: int = 30) -> str:
        """Tournament 1v1: both players are seated and the game starts at once."""
        for c in (a, b):
            old = self.room_of(c["uid"])
            if old:
                await self.leave(old, c["uid"])
        code = self._new_code()
        g = Game(gid=code, chat_id=0, host_id=a["uid"], turn_seconds=timer, quick=True)
        room = Room(code, g, "quick")
        room.on_over = on_over
        for c in (a, b):
            g.add_player(c["uid"], c["name"], premium=c.get("premium", False))
            self.user_room[c["uid"]] = code
            room.info[c["uid"]] = dict(photo=c.get("photo"), dice=c.get("dice", "classic"))
        self.rooms[code] = room
        async with room.lock:
            await self._start(room)
        for c in (a, b):
            await self.push_user(c["uid"], {"t": "match", "code": code})
        return code

    def room_of(self, uid: int) -> Optional[Room]:
        code = self.user_room.get(uid)
        return self.rooms.get(code) if code else None

    # ------------------------------------------------------------ websocket
    async def ws_handler(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=16384)
        await ws.prepare(request)
        uid = None
        try:
            first = await asyncio.wait_for(ws.receive_json(), 15)
            user = validate_init_data(first.get("initData", ""), self.token)
            uid = int(user["id"])
            name = (user.get("first_name", "") + " " + user.get("last_name", "")).strip() or user.get("username") or "Player"
            u = await self.db.touch(uid, name, user.get("username"), bool(user.get("is_premium")))
            if u.banned:
                await self._send(ws, {"t": "err", "m": "You are banned 🚫"})
                await ws.close()
                return ws
            prof = await self.db.profile(uid)
            ctx = dict(uid=uid, name=name, premium=bool(user.get("is_premium")), photo=user.get("photo_url"),
                       dice=prof["dice"])
            self.sockets.setdefault(uid, set()).add(ws)
            await self._send(ws, {"t": "hello", "me": prof})
            await self._on_connect(ws, ctx, first)
            async for m in ws:
                if m.type == WSMsgType.TEXT:
                    try:
                        data = json.loads(m.data)
                    except Exception:
                        continue
                    try:
                        await self.dispatch(ws, ctx, data)
                    except Exception:
                        log.exception("dispatch error")
                        await self._send(ws, {"t": "err", "m": "Something went wrong, please try again."})
                elif m.type in (WSMsgType.ERROR, WSMsgType.CLOSE):
                    break
        except (AuthError, asyncio.TimeoutError, KeyError, ValueError) as e:
            await self._send(ws, {"t": "err", "m": f"auth: {e}", "fatal": True})
        finally:
            if uid is not None:
                sk = self.sockets.get(uid)
                if sk:
                    sk.discard(ws)
                    if not sk:
                        self.sockets.pop(uid, None)
                await self._detach(ws, uid)
            await ws.close()
        return ws

    async def _on_connect(self, ws, ctx: dict, first: dict) -> None:
        uid = ctx["uid"]
        room = self.room_of(uid)
        want = (first.get("room") or "").upper().strip()
        if want and (not room or room.code != want):
            await self.join_room(ws, ctx, want)
        elif room:
            await self._attach(room, ws, ctx)
        else:
            await self._send(ws, {"t": "home"})

    async def _attach(self, room: Room, ws, ctx: dict) -> None:
        uid = ctx["uid"]
        room.conns.setdefault(uid, set()).add(ws)
        room.info[uid] = dict(photo=ctx.get("photo"), dice=ctx.get("dice", "classic"))
        room.last_active = time.time()
        self.user_room[uid] = room.code
        await self._send(ws, {"t": "st", "st": self.snap(room), "full": True})
        await self.push_state(room)

    async def _detach(self, ws, uid: int) -> None:
        room = self.room_of(uid)
        if room:
            s = room.conns.get(uid)
            if s:
                s.discard(ws)
                if not s:
                    room.conns.pop(uid, None)
            room.last_active = time.time()
            await self.push_state(room)

    # ------------------------------------------------------------ dispatch
    async def dispatch(self, ws, ctx: dict, d: dict) -> None:
        t, uid = d.get("t"), ctx["uid"]
        if t == "create":
            return await self.create_room(ws, ctx, d)
        if t == "join":
            return await self.join_room(ws, ctx, (d.get("room") or "").upper().strip())
        if t in ("tlist", "tcreate", "tjoin", "tleave"):
            return await self.tours.handle(ws, ctx, d)
        room = self.room_of(uid)
        if not room:
            return await self._send(ws, {"t": "home"})
        g = room.game
        if t == "emoji":
            e = d.get("e")
            if e in EMOJIS and self._rate(room, uid, 0.8):
                await self.broadcast(room, {"t": "emoji", "uid": uid, "e": e})
        elif t == "chat":
            x = str(d.get("x", ""))[:80].strip()
            if x and self._rate(room, uid, 1.0):
                await self.broadcast(room, {"t": "chat", "uid": uid, "x": x})
        elif t == "roll":
            async with room.lock:
                if g.state == "playing" and g.phase == "roll" and g.current.user_id == uid:
                    self._cancel(room)
                    g.current.timeouts = 0
                    await self._do_roll(room, self.rng.randint(1, 6))
        elif t == "move":
            async with room.lock:
                tok = d.get("tok")
                if (g.state == "playing" and g.phase == "move" and g.current.user_id == uid
                        and isinstance(tok, int) and tok in g.movable):
                    self._cancel(room)
                    g.current.timeouts = 0
                    await self._do_move(room, tok)
        elif t == "bot":
            await self._lobby_op(room, uid, ws, "bot")
        elif t == "kick":
            await self._lobby_op(room, uid, ws, "kick", d.get("uid"))
        elif t == "settings":
            await self._lobby_op(room, uid, ws, "settings", d)
        elif t == "start":
            await self._lobby_op(room, uid, ws, "start")
        elif t == "leave":
            await self.leave(room, uid)
            await self._send(ws, {"t": "home"})
        elif t == "rematch":
            await self.rematch(room, ws, ctx)
        elif t == "ping":
            await self._send(ws, {"t": "pong", "ts": int(time.time() * 1000)})

    def _rate(self, room: Room, uid: int, gap: float) -> bool:
        now = time.time()
        if now - room.chat_ts.get(uid, 0) < gap:
            return False
        room.chat_ts[uid] = now
        return True

    # ------------------------------------------------------------ rooms
    def _new_code(self) -> str:
        while True:
            c = "".join(self.rng.choice(CODE_CHARS) for _ in range(5))
            if c not in self.rooms:
                return c

    def _apply_opts(self, room: Room, d: dict) -> None:
        g = room.game
        mode = d.get("mode", room.mode)
        if mode in MODES:
            room.mode = mode
            g.quick = mode != "classic"
            g.one_kill = mode == "onekill"
        bet = d.get("bet", g.bet)
        if bet in BETS:
            g.bet = bet
        timer = d.get("timer", g.turn_seconds)
        if timer in TIMERS:
            g.turn_seconds = timer
        if any(p.is_bot for p in g.players):
            g.bet = 0

    async def create_room(self, ws, ctx: dict, d: dict, tg_chat_id: int = 0) -> Optional[Room]:
        uid = ctx["uid"]
        old = self.room_of(uid)
        if old:
            if old.game.state == "playing":
                await self._attach(old, ws, ctx) if ws else None
                return old
            await self.leave(old, uid)
        code = self._new_code()
        g = Game(gid=code, chat_id=tg_chat_id, host_id=uid, turn_seconds=30)
        room = Room(code, g, "classic")
        room.tg_chat_id = tg_chat_id
        g.add_player(uid, ctx["name"], premium=ctx["premium"])
        bots = max(0, min(3, int(d.get("bots", 0) or 0)))
        for _ in range(bots):
            g.add_bot()
        self._apply_opts(room, d)
        self.rooms[code] = room
        self.user_room[uid] = code
        room.info[uid] = dict(photo=ctx.get("photo"), dice=ctx.get("dice", "classic"))
        if ws:
            room.conns.setdefault(uid, set()).add(ws)
            await self._send(ws, {"t": "st", "st": self.snap(room), "full": True})
        if d.get("solo") and bots:
            async with room.lock:
                await self._start(room)
        else:
            self._notify(room, "lobby")
        return room

    async def join_room(self, ws, ctx: dict, code: str) -> None:
        uid = ctx["uid"]
        room = self.rooms.get(code)
        if not room or room.closed:
            return await self._send(ws, {"t": "err", "m": "Room not found or already finished 😕", "home": True})
        g = room.game
        if g.by_id(uid):
            self.user_room[uid] = code
            return await self._attach(room, ws, ctx)
        if g.state != "lobby":
            return await self._send(ws, {"t": "err", "m": "The game has already started 🚫", "home": True})
        if len(g.players) >= 4:
            return await self._send(ws, {"t": "err", "m": "Room is full (4/4)", "home": True})
        if g.bet and await self.db.coins(uid) < g.bet:
            return await self._send(ws, {"t": "err", "m": f"Entry is {g.bet} coins — you don't have enough 🪙", "home": True})
        old = self.room_of(uid)
        if old and old.code != code:
            await self.leave(old, uid)
        g.add_player(uid, ctx["name"], premium=ctx["premium"])
        await self._attach(room, ws, ctx)
        self._notify(room, "lobby")

    async def _lobby_op(self, room: Room, uid: int, ws, op: str, arg=None) -> None:
        g = room.game
        if g.host_id != uid:
            return await self._send(ws, {"t": "toast", "m": "Only the host can do this 👑"})
        async with room.lock:
            if g.state != "lobby":
                return
            if op == "bot":
                if g.bet:
                    return await self._send(ws, {"t": "toast", "m": "No bots in entry-fee games 🚫"})
                if not g.add_bot():
                    return await self._send(ws, {"t": "toast", "m": "Room is full"})
            elif op == "kick":
                if arg and arg != uid and g.by_id(arg):
                    g.remove_player(arg)
                    self.user_room.pop(arg, None)
                    for w in list(room.conns.pop(arg, [])):
                        await self._send(w, {"t": "home", "m": "The host removed you"})
            elif op == "settings":
                self._apply_opts(room, arg or {})
            elif op == "start":
                if len(g.players) < 2:
                    return await self._send(ws, {"t": "toast", "m": "At least 2 players needed (add a bot) 🤖"})
                return await self._start(room)
            await self.push_state(room)
            self._notify(room, "lobby")

    async def _start(self, room: Room) -> None:
        g = room.game
        if g.bet:
            for p in list(g.players):
                if p.is_bot:
                    continue
                if await self.db.charge(p.user_id, g.bet):
                    p.fee_paid = True
                else:
                    g.remove_player(p.user_id)
                    self.user_room.pop(p.user_id, None)
                    for w in list(room.conns.pop(p.user_id, [])):
                        await self._send(w, {"t": "home", "m": "Not enough coins — removed from the room"})
            if len(g.players) < 2:
                await self._abort(room, "Not enough players left — game cancelled")
                return
        if g.host_id not in [p.user_id for p in g.players]:
            g.host_id = next(p.user_id for p in g.players if not p.is_bot)
        g.start()
        self._notify(room, "start")
        await self._emit(room, {"k": "start"}, 1.0)
        self._arm_current(room)

    # ------------------------------------------------------------ turn engine
    def _cancel(self, room: Room) -> None:
        t = room.task
        room.task = None
        if t and t is not asyncio.current_task():
            t.cancel()

    def _spawn(self, room: Room, coro) -> None:
        self._cancel(room)
        room.task = asyncio.create_task(coro)

    def _set_deadline(self, room: Room, delay: float) -> None:
        g = room.game
        if g.state == "playing" and not g.current.is_bot:
            room.deadline = time.time() + delay + g.turn_seconds
        else:
            room.deadline = 0.0

    async def _emit(self, room: Room, ev: dict, delay: float) -> None:
        self._set_deadline(room, delay)
        ev["st"] = self.snap(room)
        room.last_active = time.time()
        await self.broadcast(room, {"t": "ev", **ev})
        await asyncio.sleep(delay * self.tempo)

    def _arm_current(self, room: Room) -> None:
        g = room.game
        if g.state != "playing":
            return
        seq = g.seq
        if g.current.is_bot:
            self._spawn(room, self._bot_act(room, seq))
        else:
            self._spawn(room, self._timeout(room, seq))

    async def _bot_act(self, room: Room, seq: int) -> None:
        await asyncio.sleep((0.7 + self.rng.random() * 0.8) * self.tempo)
        async with room.lock:
            g = room.game
            if self.rooms.get(room.code) is not room or g.seq != seq or g.state != "playing":
                return
            if g.phase == "roll":
                await self._do_roll(room, self.rng.randint(1, 6))
            else:
                await self._do_move(room, ai.choose(g, g.current, g.dice, g.movable))

    async def _timeout(self, room: Room, seq: int) -> None:
        g = room.game
        await asyncio.sleep((max(0.5, room.deadline - time.time()) if room.deadline else g.turn_seconds) * self.tempo)
        async with room.lock:
            if self.rooms.get(room.code) is not room or g.seq != seq or g.state != "playing":
                return
            p = g.current
            p.timeouts += 1
            if p.timeouts >= 3 and not p.is_bot:
                p.is_bot = p.left = True
                await self.broadcast(room, {"t": "toast", "m": f"💤 {p.name} AFK — bot ne control le liya"})
            if g.phase == "roll":
                await self._do_roll(room, self.rng.randint(1, 6))
            else:
                await self._do_move(room, ai.choose(g, p, g.dice, g.movable))

    async def _do_roll(self, room: Room, d: int) -> None:
        g = room.game
        p = g.current
        res = g.roll(d)
        base = dict(k="dice", uid=p.user_id, v=d)
        if res.kind == "triple":
            g.end_turn(False)
            await self._emit(room, {**base, "res": "triple"}, 2.0)
        elif res.kind == "nomove":
            g.end_turn(False)
            await self._emit(room, {**base, "res": "nomove"}, 1.9)
        else:
            choose = len(res.moves) > 1 and not p.is_bot
            await self._emit(room, {**base, "res": "moves"}, 1.3)
            if not choose:
                tok = res.moves[0] if len(res.moves) == 1 else ai.choose(g, p, d, res.moves)
                return await self._do_move(room, tok)
        self._arm_current(room)

    async def _do_move(self, room: Room, tok: int) -> None:
        g = room.game
        p, d = g.current, g.dice
        src = p.tokens[tok]
        _dst, caps = g.preview(p, tok, d)
        cap_info = []
        for uid, i in caps:
            q = g.by_id(uid)
            cap_info.append(dict(uid=uid, tok=i, color=q.color, frm=q.tokens[i]))
        res = g.move(tok)
        path = [-1, 0] if src == YARD else list(range(src + 1, res.dst + 1))
        g.end_turn(res.extra)
        delay = 0.35 + 0.19 * len(path) + (1.0 if cap_info else 0) + (1.4 if res.won else 0)
        ev = dict(k="move", uid=p.user_id, tok=tok, color=p.color, path=path, cap=cap_info,
                  fin=res.finished, extra=res.extra, won=res.won)
        await self._emit(room, ev, delay)
        if g.state == "finished":
            return await self._finish(room)
        self._arm_current(room)

    # ------------------------------------------------------------ finishing
    async def _finish(self, room: Room) -> None:
        g = room.game
        self._cancel(room)
        pot = g.pot
        fee = pot * FEE_PCT // 100
        winner = next((p for p in g.players if p.rank == 1), None)
        payouts: dict = {}
        if pot and winner and winner.user_id > 0 and not winner.left:
            payouts[winner.user_id] = pot - fee
        try:
            await self.db.record_result(g, payouts)
        except Exception:
            log.exception("record_result")
        room.payouts = {str(k): v for k, v in payouts.items()}
        room.deadline = 0.0
        await self.broadcast(room, {"t": "ev", "k": "over", "st": self.snap(room)})
        self._notify(room, "over")
        if room.on_over:
            wu = None
            if winner:
                wu = winner.user_id
                if winner.left:
                    alt = next((p for p in g.players if p is not winner and p.user_id > 0 and not p.left), None)
                    wu = alt.user_id if alt else wu
            asyncio.create_task(room.on_over(room, wu))
        asyncio.get_running_loop().call_later(900, lambda: self._drop_room(room))

    def _drop_room(self, room: Room) -> None:
        if self.rooms.get(room.code) is room:
            self.rooms.pop(room.code, None)
        for uid in [u for u, c in self.user_room.items() if c == room.code]:
            self.user_room.pop(uid, None)
        room.closed = True

    async def _abort(self, room: Room, text: str) -> None:
        g = room.game
        self._cancel(room)
        for p in g.players:
            if p.fee_paid and p.user_id > 0:
                await self.db.add_coins(p.user_id, g.bet)
        await self.broadcast(room, {"t": "home", "m": text})
        self._notify(room, "closed")
        if room.on_over:
            asyncio.create_task(room.on_over(room, None))
        self._drop_room(room)

    async def leave(self, room: Room, uid: int) -> None:
        g = room.game
        p = g.by_id(uid)
        self.user_room.pop(uid, None)
        room.conns.pop(uid, None)
        if not p:
            return
        if g.state == "lobby":
            g.remove_player(uid)
            humans = [x for x in g.players if not x.is_bot]
            if not humans:
                self._drop_room(room)
                self._notify(room, "closed")
                return
            if g.host_id == uid:
                g.host_id = humans[0].user_id
            await self.push_state(room)
            self._notify(room, "lobby")
        elif g.state == "playing":
            async with room.lock:
                p.is_bot = p.left = True
                await self.broadcast(room, {"t": "toast", "m": f"🚪 {p.name} left the game"})
                if all(x.is_bot for x in g.players):
                    return await self._abort(room, "Sab players chale gaye")
                if g.current is p:
                    self._cancel(room)
                    self._arm_current(room)
                await self.push_state(room)

    async def rematch(self, room: Room, ws, ctx: dict) -> None:
        g = room.game
        if g.state != "finished":
            return
        if not room.next_code:
            humans = [p for p in g.players if p.user_id > 0 and not p.left]
            if not humans:
                return
            new = await self.create_room(None, dict(uid=ctx["uid"], name=ctx["name"], premium=ctx["premium"],
                                                    photo=ctx.get("photo")),
                                         dict(mode=room.mode, bet=g.bet, timer=g.turn_seconds,
                                              bots=sum(1 for p in g.players if p.is_bot and not p.left)),
                                         room.tg_chat_id)
            room.next_code = new.code
        await self.broadcast(room, {"t": "rematch", "code": room.next_code})

    # ------------------------------------------------------------ housekeeping
    async def _janitor_loop(self) -> None:
        while True:
            await asyncio.sleep(60)
            now = time.time()
            for room in list(self.rooms.values()):
                idle = now - room.last_active
                if room.conns:
                    continue
                g = room.game
                if (g.state == "lobby" and idle > 900) or (g.state == "playing" and idle > 300):
                    if g.state == "playing":
                        await self._abort(room, "Room closed (nobody online)")
                    else:
                        self._drop_room(room)
