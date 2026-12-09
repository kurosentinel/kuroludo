"""Game orchestration: lobby, turns, timers, board messages, payouts."""
from __future__ import annotations

import asyncio
import html
import logging
import random
import secrets
from typing import Optional

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto
from aiogram.types import User as TgUser

from . import ai
from .board import render_board
from .config import settings
from .db import DB
from .emoji import btn_extra, ce
from .engine import FINISH, YARD, Game, Player

log = logging.getLogger("ludo")

COLOR_EMOJI = ["🔴", "🟢", "🟡", "🔵"]
COLOR_NAME = ["Red", "Green", "Yellow", "Blue"]
DICE_FACE = ["", "⚀", "⚁", "⚂", "⚃", "⚄", "⚅"]
BETS = [0, 50, 100, 250, 500, 1000]
TIMERS = [30, 45, 60, 90]
LOBBY_TTL = 600
FEE_PCT = 5


def pname(p: Player) -> str:
    s = html.escape(p.name)
    if p.is_bot and not p.left:
        return f"🤖{s}"
    return f"{s}💎" if p.premium else s


def btn(text: str, data: str, **extra) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data, **extra)


class Manager:
    def __init__(self, bot: Bot, db: DB):
        self.bot, self.db = bot, db
        self.games: dict[int, Game] = {}
        self._locks: dict[int, asyncio.Lock] = {}
        self.timers: dict[int, asyncio.Task] = {}
        self.rng = random.SystemRandom()

    def lock(self, cid: int) -> asyncio.Lock:
        return self._locks.setdefault(cid, asyncio.Lock())

    # ------------------------------------------------------------------ utils
    async def save(self, g: Game) -> None:
        try:
            await self.db.save_snapshot(g.chat_id, g.to_dict())
        except Exception:
            log.exception("snapshot save failed")

    def _cancel_timer(self, cid: int) -> None:
        t = self.timers.pop(cid, None)
        if t and t is not asyncio.current_task():
            t.cancel()

    def _spawn(self, cid: int, coro) -> None:
        self._cancel_timer(cid)
        self.timers[cid] = asyncio.create_task(coro)

    async def _safe_delete(self, chat_id: int, msg_id: int) -> None:
        try:
            await self.bot.delete_message(chat_id, msg_id)
        except Exception:
            pass

    # --------------------------------------------------------------- lobby UI
    def lobby_text(self, g: Game) -> str:
        host = g.by_id(g.host_id)
        lines = [
            f"{ce('dice', '🎲')} <b>LUDO — Lobby</b> <code>#{g.gid}</code>",
            f"Mode: {'⚡ Quick (pehla jeete)' if g.quick else '🏁 Full (sab ranks)'}",
            "Entry: Free" if g.bet == 0 else f"Entry: {ce('coin', '💰')} {g.bet} coins · Pot {g.bet * len(g.humans)}",
            f"Timer: ⏱ {g.turn_seconds}s per turn",
            "",
            f"<b>Players ({len(g.players)}/4):</b>",
        ]
        for i, p in enumerate(g.players, 1):
            crown = " 👑" if p.user_id == g.host_id else ""
            lines.append(f"{i}. {pname(p)}{crown}")
        lines.append("")
        lines.append(f"Host: {html.escape(host.name) if host else '-'} · 2–4 players chahiye")
        return "\n".join(lines)

    def lobby_kb(self, g: Game) -> InlineKeyboardMarkup:
        i = g.gid
        return InlineKeyboardMarkup(inline_keyboard=[
            [btn("➕ Join", f"lb:{i}:join", **btn_extra(style="success")), btn("➖ Leave", f"lb:{i}:leave")],
            [btn("🤖 Add Bot", f"lb:{i}:bot"), btn("▶️ Start", f"lb:{i}:start", **btn_extra(style="primary"))],
            [btn("⚡ Quick" if g.quick else "🏁 Full", f"lb:{i}:mode"),
             btn(f"💰 {g.bet}" if g.bet else "💰 Free", f"lb:{i}:bet"),
             btn(f"⏱ {g.turn_seconds}s", f"lb:{i}:timer")],
            [btn("🗑 Cancel", f"lb:{i}:cancel", **btn_extra(style="danger"))],
        ])

    async def _refresh_lobby(self, g: Game) -> None:
        try:
            await self.bot.edit_message_text(self.lobby_text(g), chat_id=g.chat_id, message_id=g.msg_id,
                                             reply_markup=self.lobby_kb(g))
        except TelegramBadRequest as e:
            if "not modified" not in str(e):
                log.warning("lobby refresh: %s", e)

    # -------------------------------------------------------------- lobby ops
    async def open_lobby(self, chat_id: int, host: TgUser, *, vs_bots: int = 0, private: bool = False):
        if chat_id in self.games:
            return None
        g = Game(gid=Game.new_id(), chat_id=chat_id, host_id=host.id, turn_seconds=settings.turn_seconds)
        g.add_player(host.id, host.full_name, premium=bool(host.is_premium))
        self.games[chat_id] = g
        if private:
            for _ in range(vs_bots):
                g.add_bot()
            async with self.lock(chat_id):
                await self._begin(g)
            return g
        m = await self.bot.send_message(chat_id, self.lobby_text(g), reply_markup=self.lobby_kb(g))
        g.msg_id = m.message_id
        await self.save(g)
        self._spawn(chat_id, self._lobby_expire(g))
        return g

    async def _lobby_expire(self, g: Game) -> None:
        await asyncio.sleep(LOBBY_TTL)
        async with self.lock(g.chat_id):
            if self.games.get(g.chat_id) is g and g.state == "lobby":
                await self._abort(g, "⌛ Lobby expire ho gaya.")

    async def _abort(self, g: Game, text: str) -> None:
        """Cancel lobby or running game, refund paid entry fees."""
        self._cancel_timer(g.chat_id)
        for p in g.players:
            if p.fee_paid and p.user_id > 0:
                await self.db.add_coins(p.user_id, g.bet)
        self.games.pop(g.chat_id, None)
        await self.db.delete_snapshot(g.chat_id)
        await self._safe_delete(g.chat_id, g.msg_id)
        try:
            await self.bot.send_message(g.chat_id, text + (" Entry fees wapas." if g.bet and any(p.fee_paid for p in g.players) else ""))
        except Exception:
            pass

    async def stop_game(self, chat_id: int, by_uid: int, is_admin: bool) -> str:
        g = self.games.get(chat_id)
        if not g:
            return "Yaha koi game nahi chal raha."
        if by_uid != g.host_id and not is_admin:
            return "Sirf host ya group admin game rok sakta hai."
        async with self.lock(chat_id):
            await self._abort(g, "🛑 Game band kar diya gaya.")
        return ""

    async def on_lobby(self, cb: CallbackQuery) -> None:
        _, gid, action = cb.data.split(":")[:3]
        cid, uid = cb.message.chat.id, cb.from_user.id
        g = self.games.get(cid)
        if not g or g.gid != gid or g.state != "lobby":
            await cb.answer("Ye lobby ab active nahi hai.", show_alert=True)
            await self._safe_delete(cid, cb.message.message_id)
            return
        host_only = {"bot", "start", "cancel", "mode", "bet", "timer"}
        if action in host_only and uid != g.host_id:
            await cb.answer("Ye option sirf host ke liye hai 👑", show_alert=True)
            return
        async with self.lock(cid):
            if action == "join":
                if g.by_id(uid):
                    return await cb.answer("Tum pehle se lobby me ho 😄")
                if len(g.players) >= 4:
                    return await cb.answer("Lobby full hai (4/4).", show_alert=True)
                if g.bet and await self.db.coins(uid) < g.bet:
                    return await cb.answer(f"Entry {g.bet} coins hai — tumhare paas kam hain. /daily lo!", show_alert=True)
                g.add_player(uid, cb.from_user.full_name, premium=bool(cb.from_user.is_premium))
                await cb.answer("Joined ✅")
            elif action == "leave":
                if not g.by_id(uid):
                    return await cb.answer("Tum lobby me nahi ho.")
                g.remove_player(uid)
                if uid == g.host_id:
                    nxt = next((p for p in g.players if not p.is_bot), None)
                    if not nxt:
                        await cb.answer()
                        return await self._abort(g, "Host chala gaya — lobby band.")
                    g.host_id = nxt.user_id
                await cb.answer("Left")
            elif action == "bot":
                if g.bet:
                    return await cb.answer("Bet wale game me bots allowed nahi.", show_alert=True)
                if not g.add_bot():
                    return await cb.answer("Lobby full hai.")
                await cb.answer("🤖 Bot added")
            elif action == "mode":
                g.quick = not g.quick
                await cb.answer("Quick" if g.quick else "Full")
            elif action == "bet":
                if any(p.is_bot for p in g.players):
                    return await cb.answer("Pehle bots hatao — bet sirf humans ke beech.", show_alert=True)
                g.bet = BETS[(BETS.index(g.bet) + 1) % len(BETS)]
                for p in g.players:
                    if g.bet and not p.is_bot and await self.db.coins(p.user_id) < g.bet:
                        g.remove_player(p.user_id)
                        if p.user_id == g.host_id:
                            g.bet = 0
                            g.add_player(p.user_id, p.name, p.premium)
                await cb.answer(f"Entry: {g.bet}")
            elif action == "timer":
                g.turn_seconds = TIMERS[(TIMERS.index(g.turn_seconds) + 1) % len(TIMERS)] if g.turn_seconds in TIMERS else 45
                await cb.answer(f"{g.turn_seconds}s")
            elif action == "cancel":
                await cb.answer()
                return await self._abort(g, "🗑 Lobby cancel ho gaya.")
            elif action == "start":
                if len(g.players) < 2:
                    return await cb.answer("Kam se kam 2 players chahiye (bot add kar sakte ho).", show_alert=True)
                await cb.answer("Starting…")
                await self._safe_delete(cid, g.msg_id)
                g.msg_id = 0
                return await self._begin(g)
            await self.save(g)
            await self._refresh_lobby(g)

    # ------------------------------------------------------------- game start
    async def _begin(self, g: Game) -> None:
        """Lock must be held (or game just created privately)."""
        self._cancel_timer(g.chat_id)
        if g.bet:
            for p in list(g.players):
                if p.is_bot:
                    continue
                if await self.db.charge(p.user_id, g.bet):
                    p.fee_paid = True
                else:
                    g.remove_player(p.user_id)
                    await self.bot.send_message(g.chat_id, f"{html.escape(p.name)} ke paas coins kam the — lobby se hata diya.")
            if len(g.players) < 2:
                return await self._abort(g, "Players kam bache — game cancel.")
        if g.host_id not in [p.user_id for p in g.players]:
            g.host_id = g.players[0].user_id
        g.start()
        g.note = "Game shuru! Sabko All the best 🍀"
        await self._show_turn(g)

    # ------------------------------------------------------------- rendering
    def caption(self, g: Game) -> str:
        head = f"{ce('dice', '🎲')} <b>LUDO</b> <code>#{g.gid}</code> · {'⚡Quick' if g.quick else '🏁Full'}"
        if g.pot:
            head += f" · {ce('coin', '💰')}{g.pot}"
        lines = [head]
        for p in g.players:
            mark = "▶️" if (g.state == "playing" and p is g.current) else "▫️"
            home = sum(1 for t in p.tokens if t == FINISH)
            rk = f" 🏆#{p.rank}" if p.rank else ""
            lines.append(f"{mark}{COLOR_EMOJI[p.color]} {pname(p)} — 🏠{home}/4{rk}")
        if g.note:
            lines += ["", g.note]
        if g.state == "playing":
            cur = g.current
            if g.phase == "roll":
                tail = "🤖 soch raha hai…" if cur.is_bot else f"🎲 roll karo · ⏱{g.turn_seconds}s"
                lines += ["", f"👉 <b>{pname(cur)}</b> {COLOR_EMOJI[cur.color]} — {tail}"]
            else:
                lines += ["", f"👉 <b>{pname(cur)}</b> — {DICE_FACE[g.dice]} {g.dice} aaya · token chuno ⏱{g.turn_seconds}s"]
        return "\n".join(lines)[:1000]

    def kb(self, g: Game) -> Optional[InlineKeyboardMarkup]:
        if g.state != "playing":
            return None
        cur = g.current
        if g.phase == "roll":
            if cur.is_bot:
                return None
            return InlineKeyboardMarkup(inline_keyboard=[[
                btn(f"🎲 Roll — {cur.name[:14]}", f"lg:{g.gid}:roll", **btn_extra("dice", "success"))]])
        row = []
        for t in g.movable:
            dst, caps = g.preview(cur, t, g.dice)
            if cur.tokens[t] == YARD:
                tag = "🚪 bahar"
            elif dst == FINISH:
                tag = "🏁 home"
            elif caps:
                tag = "⚔️ kaato"
            else:
                tag = f"+{g.dice}"
            row.append(btn(f"{t + 1} · {tag}", f"lg:{g.gid}:mv:{t}"))
        rows = [row[i:i + 2] for i in range(0, len(row), 2)]
        return InlineKeyboardMarkup(inline_keyboard=rows)

    async def _render(self, g: Game) -> bytes:
        data = [(p.color, list(p.tokens)) for p in g.players]
        active = g.current.color if g.state == "playing" else None
        hl = list(g.movable) if g.phase == "move" else []
        return await asyncio.to_thread(render_board, data, active, active, hl)

    async def _show(self, g: Game, final: bool = False) -> None:
        png = await self._render(g)
        cap, kb = self.caption(g), (None if final else self.kb(g))

        def media():
            return InputMediaPhoto(media=BufferedInputFile(png, "ludo.png"), caption=cap, parse_mode="HTML")

        for attempt in range(2):
            try:
                if g.msg_id:
                    await self.bot.edit_message_media(media=media(), chat_id=g.chat_id, message_id=g.msg_id,
                                                      reply_markup=kb)
                    return
                break
            except TelegramRetryAfter as e:
                await asyncio.sleep(min(e.retry_after, 5) + 0.2)
            except TelegramBadRequest as e:
                if "not modified" in str(e):
                    return
                log.warning("edit failed (%s) — resending", e)
                break
            except Exception:
                log.exception("edit failed")
                break
        m = await self.bot.send_photo(g.chat_id, BufferedInputFile(png, "ludo.png"), caption=cap,
                                      parse_mode="HTML", reply_markup=kb)
        g.msg_id = m.message_id

    # -------------------------------------------------------------- turn flow
    async def _show_turn(self, g: Game) -> None:
        """Show roll prompt for g.current and arm timers. Lock held."""
        await self._show(g)
        g.note = ""
        await self.save(g)
        seq = g.seq
        if g.current.is_bot:
            self._spawn(g.chat_id, self._bot_turn(g, seq))
        else:
            self._spawn(g.chat_id, self._timeout(g, seq))

    async def _bot_turn(self, g: Game, seq: int) -> None:
        await asyncio.sleep(1.2 + self.rng.random())
        async with self.lock(g.chat_id):
            if self.games.get(g.chat_id) is not g or g.seq != seq or g.state != "playing":
                return
            if g.phase == "roll":
                await self._after_roll(g, self.rng.randint(1, 6))

    async def _timeout(self, g: Game, seq: int) -> None:
        await asyncio.sleep(g.turn_seconds)
        async with self.lock(g.chat_id):
            if self.games.get(g.chat_id) is not g or g.seq != seq or g.state != "playing":
                return
            p = g.current
            p.timeouts += 1
            who = html.escape(p.name)
            if p.timeouts >= 3 and not p.is_bot:
                p.is_bot, p.left = True, True
                g.note = f"💤 {who} 3 baar AFK — bot ne control le liya (entry fee forfeit)."
            else:
                g.note = f"⏰ {who} ka time khatam — auto-play."
            if g.phase == "roll":
                await self._after_roll(g, self.rng.randint(1, 6))
            else:
                await self._do_move(g, ai.choose(g, p, g.dice, g.movable))

    async def _native_dice(self, g: Game) -> int:
        try:
            m = await self.bot.send_dice(g.chat_id, emoji="🎲")
            val = m.dice.value
            await asyncio.sleep(3.3)
            asyncio.create_task(self._safe_delete(g.chat_id, m.message_id))
            return val
        except Exception:
            log.exception("send_dice failed; using RNG")
            return self.rng.randint(1, 6)

    async def on_roll(self, cb: CallbackQuery) -> None:
        cid = cb.message.chat.id
        gid = cb.data.split(":")[1]
        g = self.games.get(cid)
        if not g or g.gid != gid or g.state != "playing":
            return await cb.answer("Ye game ab active nahi hai.", show_alert=True)
        if cb.from_user.id != g.current.user_id:
            return await cb.answer("Abhi tumhari baari nahi 😅")
        lk = self.lock(cid)
        if lk.locked():
            return await cb.answer("Ruko…")
        async with lk:
            if g.phase != "roll" or g.current.user_id != cb.from_user.id:
                return await cb.answer()
            await cb.answer("🎲")
            self._cancel_timer(cid)
            g.current.timeouts = 0
            d = await self._native_dice(g)
            await self._after_roll(g, d)

    async def _after_roll(self, g: Game, d: int) -> None:
        """Lock held. Apply roll d for the current player."""
        p = g.current
        res = g.roll(d)
        who = f"{COLOR_EMOJI[p.color]} {pname(p)}"
        if res.kind == "triple":
            g.note = f"{who}: 6️⃣6️⃣6️⃣ teen sixes — turn cancel ❌"
            await self._show(g)
            await asyncio.sleep(1.6)
            g.end_turn(False)
            return await self._next(g)
        if res.kind == "nomove":
            g.note = f"{who}: {DICE_FACE[d]} {d} aaya — koi move nahi 😶"
            await self._show(g)
            await asyncio.sleep(1.4)
            g.end_turn(False)
            return await self._next(g)
        if len(res.moves) == 1 or p.is_bot:
            tok = res.moves[0] if len(res.moves) == 1 else ai.choose(g, p, d, res.moves)
            return await self._do_move(g, tok)
        g.note = f"{who}: {DICE_FACE[d]} {d} aaya"
        await self._show(g)
        g.note = ""
        await self.save(g)
        self._spawn(g.chat_id, self._timeout(g, g.seq))

    async def on_move(self, cb: CallbackQuery) -> None:
        cid = cb.message.chat.id
        _, gid, _, tok = cb.data.split(":")
        g = self.games.get(cid)
        if not g or g.gid != gid or g.state != "playing":
            return await cb.answer("Ye game ab active nahi hai.", show_alert=True)
        if cb.from_user.id != g.current.user_id:
            return await cb.answer("Abhi tumhari baari nahi 😅")
        lk = self.lock(cid)
        if lk.locked():
            return await cb.answer("Ruko…")
        async with lk:
            t = int(tok)
            if g.phase != "move" or t not in g.movable:
                return await cb.answer("Ye move ab valid nahi.", show_alert=True)
            await cb.answer()
            self._cancel_timer(cid)
            g.current.timeouts = 0
            await self._do_move(g, t)

    async def _do_move(self, g: Game, tok: int) -> None:
        """Lock held."""
        p, d = g.current, g.dice
        res = g.move(tok)
        who = f"{COLOR_EMOJI[p.color]} {pname(p)}"
        bits = [f"{who}: {DICE_FACE[d]}{d} → token {tok + 1}"]
        if res.src == YARD:
            bits.append("bahar aaya 🚪")
        elif res.finished:
            bits.append("🏁 home pahunch gaya!")
        else:
            bits.append("aage badha")
        for q, _i in res.captured:
            bits.append(f"⚔️ {COLOR_EMOJI[q.color]}{pname(q)} ka token kaat diya!")
        if res.won:
            bits.append("🎉 saare tokens home!")
        if res.extra:
            bits.append("🔁 extra turn")
        g.note = " · ".join(bits)
        g.end_turn(res.extra)
        await self._next(g)

    async def _next(self, g: Game) -> None:
        if g.state == "finished":
            return await self._finish(g)
        await self._show_turn(g)

    # ---------------------------------------------------------------- finish
    async def _finish(self, g: Game) -> None:
        self._cancel_timer(g.chat_id)
        pot = g.pot
        payouts: dict = {}
        winner = next((p for p in g.players if p.rank == 1), None)
        fee = pot * FEE_PCT // 100
        if pot and winner and winner.user_id > 0 and not winner.left:
            payouts[winner.user_id] = pot - fee
        try:
            await self.db.record_result(g, payouts)
        except Exception:
            log.exception("record_result failed")
        medals = {1: "🥇", 2: "🥈", 3: "🥉", 4: "4️⃣"}
        lines = ["🏁 <b>Game khatam!</b>", ""]
        for p in sorted(g.players, key=lambda x: x.rank):
            extra = ""
            if p.user_id in payouts:
                extra = f" · +{payouts[p.user_id]} coins"
            lines.append(f"{medals.get(p.rank, '▫️')} {COLOR_EMOJI[p.color]} {pname(p)}{extra}")
        if pot and (not winner or winner.user_id < 0 or winner.left):
            lines.append("\nBot/AFK jeeta — pot burn ho gaya 🔥")
        elif pot:
            lines.append(f"\nPot {pot} · fee {fee} burn")
        lines.append(f"\n{ce('crown', '👑')} Winner: <b>{pname(winner)}</b> 🎉" if winner else "")
        g.note = "\n".join(lines)
        await self._show(g, final=True)
        self.games.pop(g.chat_id, None)
        await self.db.delete_snapshot(g.chat_id)
        try:
            await self.bot.send_message(g.chat_id, "🔁 Dobara khelna hai? /ludo")
        except Exception:
            pass

    # ------------------------------------------------------------- restore
    async def restore(self) -> int:
        import time as _t

        n = 0
        for chat_id, data, updated in await self.db.load_snapshots():
            if _t.time() - updated > 2 * 3600:
                await self.db.delete_snapshot(chat_id)
                continue
            try:
                g = Game.from_dict(data)
            except Exception:
                await self.db.delete_snapshot(chat_id)
                continue
            if g.state != "playing":
                await self.db.delete_snapshot(chat_id)
                continue
            self.games[chat_id] = g
            seq = g.seq
            if g.current.is_bot and g.phase == "roll":
                self._spawn(chat_id, self._bot_turn(g, seq))
            else:
                self._spawn(chat_id, self._timeout(g, seq))
            n += 1
        return n

    async def shutdown(self) -> None:
        for t in list(self.timers.values()):
            t.cancel()
