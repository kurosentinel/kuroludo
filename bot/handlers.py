"""Telegram handlers: welcome, group rooms (Mini App), economy, shop, admin."""
from __future__ import annotations

import asyncio
import html
import logging
from types import SimpleNamespace

from aiogram import Bot, F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.types import (ChatMemberUpdated, BufferedInputFile, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice,
                           Message, PreCheckoutQuery, WebAppInfo)

from .banner import welcome_png
from .config import settings
from .db import DB
from .emoji import btn_extra, ce
from .rooms import Hub, Room
from .tournament import ENTRIES, SIZES, Tournament
from .style import bd, sb, sc

log = logging.getLogger("ludo.handlers")
router = Router()
LINE = "━━━━━━━━━━━━━━━━"
MODE_NAME = {"classic": "Classic", "quick": "Quick", "onekill": "One Kill"}
COLORS = ["🔴", "🟢", "🟡", "🔵"]


def btn(text: str, data: str, **extra) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data, **extra)


def app_url(room: str = "") -> str:
    base = settings.webhook_base.rstrip("/") + "/app/"
    return base + (f"?room={room}" if room else "")


def room_link(code: str) -> str:
    a = f"/{settings.app_short}" if settings.app_short else ""
    return f"https://t.me/{settings.bot_username}{a}?startapp={code}"


def webapp_btn(text: str, room: str = "", **extra) -> InlineKeyboardButton:
    if settings.webhook_base:
        return InlineKeyboardButton(text=text, web_app=WebAppInfo(url=app_url(room)), **extra)
    return InlineKeyboardButton(text=text, url=room_link(room) if room else f"https://t.me/{settings.bot_username}")


def main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [webapp_btn(f"🎲 {bd('PLAY NOW')}", **btn_extra("dice", "success"))],
        [webapp_btn(f"🏆 {sc('tournaments')}", "t_open", **btn_extra("crown", "primary")),
         InlineKeyboardButton(text=f"👥 {sc('add to group')}", url=f"https://t.me/{settings.bot_username}?startgroup=true",
                              **btn_extra(None, "primary"))],
        [btn(f"👤 {sc('profile')}", "m:profile", **btn_extra(None, "primary")), btn(f"🥇 {sc('top')}", "m:top", **btn_extra(None, "primary"))],
        [btn(f"🎁 {sc('daily')}", "m:daily", **btn_extra("coin", "success")), btn(f"🛒 {sc('shop')}", "m:shop", **btn_extra(None, "success"))],
        [btn(f"📖 {sc('rules')}", "m:rules"), InlineKeyboardButton(text=f"💬 {sc('group')}", url=settings.group_url)],
        [InlineKeyboardButton(text=f"👨‍💻 {sc('developer')}", url=f"https://t.me/{settings.dev_handle}")],
    ])


def welcome_text(name: str, u=None, rank: int = 0) -> str:
    n = html.escape(name)
    stats = ""
    if u is not None:
        wr = f"{u.wins * 100 // u.games}%" if u.games else "—"
        bonus = f"🎁 <b>{bd('BONUS READY')}</b>" if getattr(u, "can_daily", False) else f"🔥 <b>{u.streak}</b> {sc('streak')}"
        vip = f" · 👑 <b>{sc('owner')}</b>" if getattr(u, "owner", False) else (" · 💎 <b>VIP</b>" if getattr(u, "premium", False) else "")
        stats = (f"{ce('coin', '🪙')} <b>{u.coins}</b> · 📈 <b>{u.elo}</b> · 🏅 <b>#{rank or '—'}</b> · 🏆 <b>{u.wins}</b>/{u.games} ({wr}){vip}\n"
                 f"{bonus}\n")
    return (
        f"{ce('dice', '🎲')} <b>{bd('LUDO KING')}</b> ✦ <b>{sb('TOURNAMENT')}</b>\n"
        f"{sc('hey')} <b>{n}</b> 👋 {sc('ready to rule the board')}?\n"
        f"{stats}"
        f"<blockquote>✦ <b>{bd('Real Ludo')}</b> · {sc('3d dice, sound & music')}\n"
        f"✦ <b>{bd('Live Rooms')}</b> · {sc('friends, groups, bots')}\n"
        f"✦ <b>{bd('Tournaments')}</b> · {sc('knockout brackets & prizes')}\n"
        f"✦ <b>{bd('Rewards')}</b> · {sc('daily bonus, elo, skins')} 💎</blockquote>"
        f"{ce('crown', '👑')} {sb('Tap')} <b>{bd('PLAY NOW')}</b> {sc('or use')} <code>/ludo</code> {sc('in groups')}"
    )


RULES = (
    f"📖 <b>{bd('LUDO RULES')}</b>\n{LINE}\n\n"
    f"🚪 <b>{sc('6 = token out')}</b> · {sc('every 6 gives an extra turn')}\n"
    f"6️⃣6️⃣6️⃣ <b>{sc('three sixes')}</b> {sc('in a row = turn cancelled')}\n"
    f"⚔️ <b>{sc('capture')}</b> — {sc('land on an opponent to send it home (extra turn)')}\n"
    f"⭐ <b>{sc('safe squares')}</b> — {sc('stars & colored starts')}\n"
    f"🏁 <b>{sc('home')}</b> — {sc('exact roll needed (extra turn)')}\n\n"
    f"🎮 <b>{sc('modes')}</b>\n"
    f"• <b>Classic</b> — {sc('full ranking')}\n• <b>Quick</b> — {sc('first to finish wins')}\n"
    f"• <b>One Kill</b> — {sc('first capture wins')}\n\n"
    f"🪙 {sc('coins are virtual game currency — no real money')}.\n"
    f"{sc('commands')}: /ludo /profile /top /daily /shop /rules"
)


# ------------------------------------------------------------------ basics
@router.message(Command("start"))
async def cmd_start(m: Message, command: CommandObject, bot: Bot, db: DB):
    arg = (command.args or "").strip().upper()
    if m.chat.type == ChatType.PRIVATE and len(arg) == 5 and arg.isalnum():
        return await m.answer(f"🎲 <b>{sc('room')} <code>{arg}</code></b>\n{sc('tap below to join the game')} 👇",
                              reply_markup=InlineKeyboardMarkup(inline_keyboard=[[webapp_btn(f"▶ {sc('join room')}", arg)]]))
    u, rank = None, 0
    try:
        p = await db.profile(m.from_user.id)
        u = SimpleNamespace(**p) if isinstance(p, dict) else p
        rank = int(getattr(u, "rank", 0) or 0)
    except Exception:
        log.exception("profile for welcome failed")
    text = welcome_text(m.from_user.first_name, u, rank)
    kw = {"message_effect_id": "5046509860389126442"} if m.chat.type == ChatType.PRIVATE else {}
    try:
        await m.answer_photo(BufferedInputFile(welcome_png(), "welcome.png"), caption=text, reply_markup=main_menu(), **kw)
    except Exception:
        log.exception("banner/effect failed")
        await m.answer(text, reply_markup=main_menu())


@router.message(Command("menu"))
async def cmd_menu(m: Message, command: CommandObject, bot: Bot, db: DB):
    await cmd_start(m, CommandObject(prefix="/", command="start", args=None), bot, db)


@router.my_chat_member()
async def on_added(ev: ChatMemberUpdated, bot: Bot):
    """Greet a group when the bot is added."""
    if ev.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP) and ev.new_chat_member.status in (
            ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR):
        kb = InlineKeyboardMarkup(inline_keyboard=[[webapp_btn(f"🎲 {bd('PLAY NOW')}", **btn_extra("dice", "success"))]])
        try:
            await bot.send_message(ev.chat.id, (
                f"🎲 <b>{bd('LUDO KING')}</b> ✦ <b>{sb('TOURNAMENT')}</b>\n"
                f"{sc('thanks for adding me')}! ✦ <code>/ludo</code> {sc('opens a room')} · <code>/tournament</code> {sc('for admins')}"),
                reply_markup=kb)
        except Exception:
            log.warning("group greeting failed")


@router.message(Command("help"))
async def cmd_help(m: Message):
    await m.answer(RULES)


@router.message(Command("rules"))
async def cmd_rules(m: Message):
    await m.answer(RULES)


@router.callback_query(F.data == "m:rules")
async def cb_rules(cb: CallbackQuery):
    await cb.message.answer(RULES)
    await cb.answer()


# -------------------------------------------------------------- group rooms
def _chat_room(hub: Hub, chat_id: int):
    return next((r for r in hub.rooms.values() if r.tg_chat_id == chat_id and not r.closed), None)


@router.message(Command("ludo"))
async def cmd_ludo(m: Message, hub: Hub, db: DB):
    if m.chat.type == ChatType.CHANNEL:
        return
    if m.chat.type == ChatType.PRIVATE:
        return await m.answer(f"🎲 <b>{sc('open the game')}</b> 👇",
                              reply_markup=InlineKeyboardMarkup(inline_keyboard=[[webapp_btn(f"▶ {sc('play now')}")]]))
    ex = _chat_room(hub, m.chat.id)
    if ex:
        return await m.answer(f"⚠️ {sc('a room is already open here')}: <code>{ex.code}</code>\n{sc('stop it with')} /stopludo")
    u = m.from_user
    await db.touch(u.id, u.full_name, u.username, bool(u.is_premium))
    prof = await db.profile(u.id)
    ctx = dict(uid=u.id, name=u.full_name, premium=bool(u.is_premium), photo=None, dice=prof["dice"])
    await hub.create_room(None, ctx, {}, m.chat.id)


def room_text(room: Room, kind: str) -> str:
    g = room.game
    head = f"🎲 <b>{bd('LUDO KING')}</b> · {sc('room')} <code>{room.code}</code>\n{LINE}\n"
    meta = f"🎮 {sc(MODE_NAME.get(room.mode, room.mode))} · ⏱ {g.turn_seconds}s" + (f" · 🪙 {g.bet}" if g.bet else "")
    lines = []
    for i, p in enumerate(g.players):
        crown = " 👑" if p.user_id == g.host_id else ""
        mark = COLORS[p.color] if p.color >= 0 else "▫️"
        lines.append(f"{mark} <b>{html.escape(p.name)}</b>{' 💎' if p.premium else ''}{' 🤖' if p.is_bot and not p.left else ''}{crown}"
                     + (f"  🏆 #{p.rank}" if p.rank else ""))
    body = "\n".join(lines) if lines else "—"
    if kind == "lobby":
        foot = f"\n\n⏳ <b>{sc('waiting for players')}</b> ({len(g.players)}/4)\n{sc('tap join, host presses start')} 👇"
    elif kind == "start":
        foot = f"\n\n🔥 <b>{sc('game is live')}</b> — {sc('tap to play or watch')}!"
    elif kind == "over":
        w = next((p for p in g.players if p.rank == 1), None)
        foot = f"\n\n🏁 <b>{sc('game over')}</b>" + (f"\n👑 {sc('winner')}: <b>{html.escape(w.name)}</b> 🎉" if w else "")
    else:
        foot = f"\n\n🛑 <b>{sc('room closed')}</b>"
    return f"{head}{meta}\n\n{body}{foot}"


def make_notifier(bot: Bot):
    async def notify(room: Room, kind: str) -> None:
        text = room_text(room, kind)
        kb = None
        if kind in ("lobby", "start"):
            label = f"▶ {sc('join & play')}" if kind == "lobby" else f"👀 {sc('open game')}"
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=label, url=room_link(room.code))]])
        if room.tg_msg_id:
            try:
                await bot.edit_message_text(text, chat_id=room.tg_chat_id, message_id=room.tg_msg_id, reply_markup=kb)
                return
            except TelegramBadRequest as e:
                if "not modified" in str(e):
                    return
        m = await bot.send_message(room.tg_chat_id, text, reply_markup=kb)
        room.tg_msg_id = m.message_id
    return notify


@router.message(Command("stopludo"))
async def cmd_stop(m: Message, bot: Bot, hub: Hub):
    room = _chat_room(hub, m.chat.id)
    if not room:
        return await m.answer(sc("no room open here"))
    ok = m.from_user.id in settings.admin_ids or m.from_user.id == room.game.host_id
    if not ok:
        try:
            cm = await bot.get_chat_member(m.chat.id, m.from_user.id)
            ok = cm.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)
        except Exception:
            pass
    if not ok:
        return await m.answer(sc("only host or group admin can stop"))
    async with room.lock:
        await hub._abort(room, "Room band kar diya gaya 🛑")


# ------------------------------------------------------------- tournaments
def tour_text(t: Tournament, kind: str) -> str:
    head = f"🏆 <b>{bd('LUDO TOURNAMENT')}</b> · <code>#{t.id}</code>\n{LINE}\n"
    info = (f"👥 {t.size} {sc('players')} · " + (f"🪙 {t.entry} {sc('entry')} · 🎁 {sc('prize')} <b>{t.prize}</b>" if t.entry else f"🆓 {sc('free entry')}"))
    names = "\n".join(f"{i}. <b>{html.escape(p['name'])}</b>{' 💎' if p.get('premium') else ''}" for i, p in enumerate(t.players, 1)) or "—"
    if kind == "done" and t.champion:
        foot = f"\n\n🏁 <b>{sc('finished')}</b>\n👑 {sc('champion')}: <b>{html.escape(t.champion['name'])}</b> 🎉" + (f" (+{t.prize} 🪙)" if t.entry else "")
    elif kind == "cancel":
        foot = f"\n\n🛑 <b>{sc('cancelled')}</b>"
    elif t.status == "running":
        foot = f"\n\n🔥 <b>{sc('live')}</b> — {sc(t.stage())}"
    else:
        foot = f"\n\n⏳ {sc('open')} ({len(t.players)}/{t.size}) — {sc('tap join')} 👇"
    return f"{head}{info}\n\n{names}{foot}"


def make_tour_notifier(bot: Bot):
    async def notify(t: Tournament, kind: str) -> None:
        text = tour_text(t, kind)
        kb = None
        if kind in ("update", "start") and t.status in ("open", "running"):
            label = f"▶ {sc('join tournament')}" if t.status == "open" else f"👀 {sc('open game')}"
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=label, url=room_link("t_" + t.id))]])
        if t.msg_id:
            try:
                await bot.edit_message_text(text, chat_id=t.chat_id, message_id=t.msg_id, reply_markup=kb)
                return
            except TelegramBadRequest as e:
                if "not modified" in str(e):
                    return
        m = await bot.send_message(t.chat_id, text, reply_markup=kb)
        t.msg_id = m.message_id
    return notify


@router.message(Command("tournament"))
async def cmd_tournament(m: Message, command: CommandObject, hub: Hub, db: DB):
    """/tournament [4|8] [entry]  — bot admins post a tournament in this group; everyone else uses the Mini App."""
    if m.chat.type == ChatType.PRIVATE or m.from_user.id not in settings.admin_ids:
        return await m.answer(f"🏆 <b>{sc('tournaments live in the mini app')}</b> 👇",
                              reply_markup=InlineKeyboardMarkup(inline_keyboard=[[webapp_btn(f"🏆 {sc('open tournaments')}")]]))
    parts = (command.args or "").split()
    try:
        size = int(parts[0]) if parts else 4
        entry = int(parts[1]) if len(parts) > 1 else 0
    except ValueError:
        size, entry = 0, -1
    if size not in SIZES or entry not in ENTRIES:
        return await m.answer(f"Use: /tournament [{'|'.join(map(str, SIZES))}] [{'|'.join(map(str, ENTRIES))}]")
    u = m.from_user
    await db.touch(u.id, u.full_name, u.username, bool(u.is_premium))
    ctx = dict(uid=u.id, name=u.full_name, premium=bool(u.is_premium), photo=None)
    err, _t = await hub.tours.create(ctx, size, entry, m.chat.id)
    if err:
        await m.answer(err)


# ----------------------------------------------------------------- economy
async def profile_text(db: DB, uid: int) -> str:
    u = await db.get(uid)
    if not u:
        return sc("send /start first")
    wr = f"{u.wins * 100 // u.games}%" if u.games else "—"
    return (f"👤 <b>{html.escape(u.name)}</b>{' 💎' if u.is_premium else ''}\n{LINE}\n"
            f"{ce('coin', '🪙')} {sc('coins')}: <b>{u.coins}</b>\n"
            f"🏆 {sc('wins')}: <b>{u.wins}</b> / {u.games} ({wr})\n"
            f"📈 {sc('elo')}: <b>{u.elo}</b> · {sc('xp')} {u.xp}\n"
            f"🔥 {sc('streak')}: {u.streak}")


@router.message(Command("profile"))
async def cmd_profile(m: Message, db: DB):
    await m.answer(await profile_text(db, m.from_user.id))


@router.callback_query(F.data == "m:profile")
async def cb_profile(cb: CallbackQuery, db: DB):
    await cb.message.answer(await profile_text(db, cb.from_user.id))
    await cb.answer()


async def top_text(db: DB) -> str:
    rows = await db.top("elo", 10)
    if not rows:
        return f"🏆 {sc('leaderboard is empty — play the first game')}!"
    medals = ["🥇", "🥈", "🥉"]
    out = [f"🏆 <b>{bd('TOP PLAYERS')}</b>\n{LINE}"]
    for i, u in enumerate(rows):
        out.append(f"{medals[i] if i < 3 else f'<b>{i + 1}.</b>'} {html.escape(u.name)}{' 💎' if u.is_premium else ''} — <b>{u.elo}</b> · {u.wins}W/{u.games}G")
    return "\n".join(out)


@router.message(Command("top"))
async def cmd_top(m: Message, db: DB):
    await m.answer(await top_text(db))


@router.callback_query(F.data == "m:top")
async def cb_top(cb: CallbackQuery, db: DB):
    await cb.message.answer(await top_text(db))
    await cb.answer()


async def daily_text(db: DB, uid: int) -> str:
    ok, amt, streak = await db.daily(uid)
    if not ok:
        return f"🎁 {sc('daily bonus already claimed — come back tomorrow')} 🌙"
    return f"🎁 <b>{sc('daily bonus')}</b>: <b>+{amt}</b> 🪙\n🔥 {sc('streak')}: {streak}"


@router.message(Command("daily"))
async def cmd_daily(m: Message, db: DB):
    await m.answer(await daily_text(db, m.from_user.id))


@router.callback_query(F.data == "m:daily")
async def cb_daily(cb: CallbackQuery, db: DB):
    await cb.message.answer(await daily_text(db, cb.from_user.id))
    await cb.answer()


# -------------------------------------------------------------------- shop
def shop_kb() -> InlineKeyboardMarkup:
    rows = [[btn(f"⭐ {stars} Stars → {coins} 🪙", f"shop:{i}")] for i, (stars, coins) in enumerate(settings.packs)]
    rows.append([webapp_btn(f"🎨 {sc('themes & dice skins')}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


SHOP_TEXT = (f"🛒 <b>{bd('COIN SHOP')}</b>\n{LINE}\n{sc('buy coins with telegram stars')} ⭐\n"
             f"{sc('coins are virtual and non-withdrawable')}.\n{sc('payment issue')}? /paysupport")


@router.message(Command("shop"))
async def cmd_shop(m: Message):
    await m.answer(SHOP_TEXT, reply_markup=shop_kb())


@router.callback_query(F.data == "m:shop")
async def cb_shop(cb: CallbackQuery):
    await cb.message.answer(SHOP_TEXT, reply_markup=shop_kb())
    await cb.answer()


@router.callback_query(F.data.regexp(r"^shop:\d$"))
async def cb_buy(cb: CallbackQuery, bot: Bot):
    i = int(cb.data.split(":")[1])
    if i >= len(settings.packs):
        return await cb.answer()
    stars, coins = settings.packs[i]
    await bot.send_invoice(chat_id=cb.from_user.id, title=f"{coins} Ludo Coins", description=f"{coins} virtual game coins",
                           payload=f"pack:{i}", currency="XTR", prices=[LabeledPrice(label=f"{coins} coins", amount=stars)],
                           provider_token="")
    await cb.answer("Invoice sent — check your DM")


@router.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery):
    ok = q.invoice_payload.startswith("pack:") and q.invoice_payload[5:].isdigit() \
        and int(q.invoice_payload[5:]) < len(settings.packs)
    await q.answer(ok=ok, error_message=None if ok else "Invalid pack")


@router.message(F.successful_payment)
async def paid(m: Message, db: DB):
    sp = m.successful_payment
    i = int(sp.invoice_payload.split(":")[1])
    stars, coins = settings.packs[i]
    first = await db.record_payment(sp.telegram_payment_charge_id, m.from_user.id, sp.total_amount, coins)
    if first:
        await m.answer(f"✅ <b>{sc('payment received')}</b>! <b>+{coins}</b> 🪙")


@router.message(Command("paysupport"))
async def paysupport(m: Message):
    await m.answer(f"💬 {sc('payment issue? message the developer')}: @{settings.dev_handle}\n{sc('share your charge id for a refund')}.")


# ------------------------------------------------------------------- admin
def is_admin(m: Message) -> bool:
    return bool(m.from_user and m.from_user.id in settings.admin_ids)


@router.message(Command("stats"), F.func(is_admin))
async def adm_stats(m: Message, db: DB, hub: Hub):
    c = await db.counts()
    await m.answer(f"📊 Users {c['users']} (💎{c['premium']}) · Matches {c['matches']} · Stars {c['stars']} · Live rooms {len(hub.rooms)}")


@router.message(Command("give"), F.func(is_admin))
async def adm_give(m: Message, command: CommandObject, db: DB):
    try:
        uid, amt = command.args.split()
        await db.add_coins(int(uid), int(amt))
        await m.answer("✅ Done")
    except Exception:
        await m.answer("Use: /give <user_id> <amount>")


@router.message(Command("ban", "unban"), F.func(is_admin))
async def adm_ban(m: Message, command: CommandObject, db: DB):
    try:
        ok = await db.set_ban(int(command.args), command.command == "ban")
        await m.answer("✅ Done" if ok else "User not found")
    except Exception:
        await m.answer("Use: /ban <user_id>  |  /unban <user_id>")


@router.message(Command("refund"), F.func(is_admin))
async def adm_refund(m: Message, command: CommandObject, db: DB, bot: Bot):
    try:
        p = await db.mark_refunded(command.args.strip())
        if not p:
            return await m.answer("Charge not found or already refunded.")
        await bot.refund_star_payment(user_id=p.user_id, telegram_payment_charge_id=command.args.strip())
        await m.answer("✅ Refunded")
    except Exception as e:
        await m.answer(f"Error: {html.escape(str(e))}")


@router.message(Command("broadcast"), F.func(is_admin))
async def adm_broadcast(m: Message, command: CommandObject, db: DB, bot: Bot):
    if not command.args:
        return await m.answer("Use: /broadcast <text>")
    ids = await db.all_ids()
    ok = fail = 0
    for uid in ids:
        try:
            await bot.send_message(uid, command.args)
            ok += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.05)
    await m.answer(f"📣 Sent {ok} · Failed {fail}")
