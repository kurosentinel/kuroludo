"""Telegram handlers: commands, menus, economy, shop, admin."""
from __future__ import annotations

import asyncio
import html
import logging
import time

from aiogram import Bot, F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.filters import Command, CommandObject
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice, Message,
                           PreCheckoutQuery)

from .config import settings
from .db import DB
from .emoji import btn_extra, ce
from .manager import Manager, btn

log = logging.getLogger("ludo.handlers")
router = Router()

RULES = (
    "📖 <b>Ludo Rules</b>\n\n"
    "• Token yard se nikalne ke liye <b>6</b> chahiye.\n"
    "• 6 aane par <b>extra turn</b> (lagatar 3 sixes = turn cancel).\n"
    "• Opponent ke token pe land karo → wo <b>yard me wapas</b> ⚔️ (extra turn). "
    "⭐ star aur rang-birange start squares <b>safe</b> hain.\n"
    "• Token home column me jaye to safe. Home pahunchne ke liye <b>exact</b> number chahiye (extra turn).\n"
    "• ⚡Quick: pehla jo 4 tokens home laaye wo jeeta. 🏁Full: sabke ranks.\n"
    "• Timer khatam → auto-play. 3 baar AFK → bot control le leta hai.\n"
    "• 💰 Bet game: entry fee ka pot winner ko (5% fee burn).\n\n"
    "Commands: /ludo /profile /top /daily /shop /stopludo /rules"
)


def main_menu(bot_username: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🤖 Bot ke saath khelo", callback_data="m:solo", **btn_extra("dice", "success"))],
        [InlineKeyboardButton(text="👥 Group me add karo", url=f"https://t.me/{bot_username}?startgroup=true")],
        [btn("👤 Profile", "m:profile"), btn("🏆 Leaderboard", "m:top")],
        [btn("🎁 Daily", "m:daily"), btn("🛒 Shop", "m:shop")],
        [btn("📖 Rules", "m:rules")],
    ])


def is_private(m: Message) -> bool:
    return m.chat.type == ChatType.PRIVATE


# ------------------------------------------------------------------ basics
@router.message(Command("start", "help"))
async def cmd_start(m: Message, bot: Bot):
    me = await bot.get_me()
    name = html.escape(m.from_user.first_name)
    await m.answer(
        f"{ce('dice', '🎲')} <b>Ludo Royale me swagat hai, {name}!</b>\n\n"
        "Group me dosto ke saath ya akele bots ke against khelo — live board, real 🎲 dice, "
        "coins, ELO, leaderboard aur Stars shop.\n\n"
        "Group me <b>/ludo</b> likho ya neeche se shuru karo 👇",
        reply_markup=main_menu(me.username),
    )


@router.message(Command("rules"))
async def cmd_rules(m: Message):
    await m.answer(RULES)


@router.callback_query(F.data == "m:rules")
async def cb_rules(cb: CallbackQuery):
    await cb.message.answer(RULES)
    await cb.answer()


# -------------------------------------------------------------------- play
@router.message(Command("ludo"))
async def cmd_ludo(m: Message, manager: Manager):
    if m.chat.type == ChatType.CHANNEL:
        return
    if m.chat.id in manager.games:
        return await m.answer("Is chat me pehle se ek game/lobby chal raha hai. Rokne ke liye /stopludo")
    if is_private(m):
        kb = InlineKeyboardMarkup(inline_keyboard=[[btn(f"{i} Bot" + ("s" if i > 1 else ""), f"pv:{i}") for i in (1, 2, 3)]])
        return await m.answer("🤖 Kitne bots ke against khelna hai?", reply_markup=kb)
    await manager.open_lobby(m.chat.id, m.from_user)


@router.callback_query(F.data == "m:solo")
async def cb_solo(cb: CallbackQuery):
    kb = InlineKeyboardMarkup(inline_keyboard=[[btn(f"{i} Bot" + ("s" if i > 1 else ""), f"pv:{i}") for i in (1, 2, 3)]])
    await cb.message.answer("🤖 Kitne bots ke against khelna hai?", reply_markup=kb)
    await cb.answer()


@router.callback_query(F.data.startswith("pv:"))
async def cb_pv(cb: CallbackQuery, manager: Manager):
    if cb.message.chat.type != ChatType.PRIVATE:
        return await cb.answer()
    if cb.message.chat.id in manager.games:
        return await cb.answer("Pehle wala game khatam karo (/stopludo).", show_alert=True)
    await cb.answer("Game shuru!")
    await cb.message.delete()
    await manager.open_lobby(cb.message.chat.id, cb.from_user, vs_bots=int(cb.data[3:]), private=True)


@router.message(Command("stopludo"))
async def cmd_stop(m: Message, bot: Bot, manager: Manager):
    is_admin = m.from_user.id in settings.admin_ids
    if not is_admin and not is_private(m):
        try:
            cm = await bot.get_chat_member(m.chat.id, m.from_user.id)
            is_admin = cm.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)
        except Exception:
            pass
    err = await manager.stop_game(m.chat.id, m.from_user.id, is_admin)
    if err:
        await m.answer(err)


@router.callback_query(F.data.startswith("lb:"))
async def cb_lobby(cb: CallbackQuery, manager: Manager):
    await manager.on_lobby(cb)


@router.callback_query(F.data.regexp(r"^lg:\w+:roll$"))
async def cb_roll(cb: CallbackQuery, manager: Manager):
    await manager.on_roll(cb)


@router.callback_query(F.data.regexp(r"^lg:\w+:mv:\d$"))
async def cb_move(cb: CallbackQuery, manager: Manager):
    await manager.on_move(cb)


# ----------------------------------------------------------------- economy
async def profile_text(db: DB, uid: int) -> str:
    u = await db.get(uid)
    if not u:
        return "Profile nahi mila — pehle /start karo."
    wr = f"{u.wins * 100 // u.games}%" if u.games else "—"
    prem = " 💎 Premium" if u.is_premium else ""
    return (f"👤 <b>{html.escape(u.name)}</b>{prem}\n\n"
            f"{ce('coin', '💰')} Coins: <b>{u.coins}</b>\n"
            f"🏆 Wins: <b>{u.wins}</b> / {u.games} games ({wr})\n"
            f"📈 ELO: <b>{u.elo}</b> · XP {u.xp}\n"
            f"🔥 Daily streak: {u.streak}")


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
        return "Abhi leaderboard khali hai — pehla game khelo! 🎲"
    medals = ["🥇", "🥈", "🥉"]
    out = ["🏆 <b>Top Players (ELO)</b>\n"]
    for i, u in enumerate(rows):
        out.append(f"{medals[i] if i < 3 else f'{i + 1}.'} {html.escape(u.name)}{'💎' if u.is_premium else ''}"
                   f" — {u.elo} · {u.wins}W/{u.games}G")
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
        return "🎁 Aaj ka bonus le chuke ho. Kal phir aana! 🌙"
    return f"🎁 Daily bonus: <b>+{amt}</b> coins!\n🔥 Streak: {streak} din (max bonus 7 din pe)"


@router.message(Command("daily"))
async def cmd_daily(m: Message, db: DB):
    await m.answer(await daily_text(db, m.from_user.id))


@router.callback_query(F.data == "m:daily")
async def cb_daily(cb: CallbackQuery, db: DB):
    await cb.message.answer(await daily_text(db, cb.from_user.id))
    await cb.answer()


# -------------------------------------------------------------------- shop
def shop_kb() -> InlineKeyboardMarkup:
    rows = [[btn(f"⭐ {stars} Stars → {coins} coins", f"shop:{i}")] for i, (stars, coins) in enumerate(settings.packs)]
    return InlineKeyboardMarkup(inline_keyboard=rows)


SHOP_TEXT = ("🛒 <b>Coin Shop</b>\n\nTelegram Stars se coins kharido (bet games ke liye).\n"
             "Payment problem? /paysupport")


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
    await bot.send_invoice(
        chat_id=cb.from_user.id, title=f"{coins} Ludo Coins", description=f"{coins} coins — Ludo Royale",
        payload=f"pack:{i}", currency="XTR", prices=[LabeledPrice(label=f"{coins} coins", amount=stars)],
        provider_token="")
    await cb.answer("Invoice bheja (DM check karo)")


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
        await m.answer(f"✅ Payment mila! <b>+{coins}</b> coins add ho gaye. Enjoy! 🎲")


@router.message(Command("paysupport"))
async def paysupport(m: Message):
    await m.answer("💬 Payment issue ho to apna charge ID ke saath admin ko message karo. "
                   "Galat charge pe refund diya jayega.")


# ------------------------------------------------------------------- admin
def is_admin(m: Message) -> bool:
    return m.from_user and m.from_user.id in settings.admin_ids


@router.message(Command("stats"), F.func(is_admin))
async def adm_stats(m: Message, db: DB, manager: Manager):
    c = await db.counts()
    await m.answer(f"📊 Users {c['users']} (💎{c['premium']}) · Matches {c['matches']} · "
                   f"Stars {c['stars']} · Live games {len(manager.games)}")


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
        await m.answer("✅ Done" if ok else "User nahi mila")
    except Exception:
        await m.answer("Use: /ban <user_id>  |  /unban <user_id>")


@router.message(Command("refund"), F.func(is_admin))
async def adm_refund(m: Message, command: CommandObject, db: DB, bot: Bot):
    """/refund <charge_id> — refunds Stars and removes the coins."""
    try:
        p = await db.mark_refunded(command.args.strip())
        if not p:
            return await m.answer("Charge nahi mila / pehle hi refund ho chuka.")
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
