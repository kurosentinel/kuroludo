from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable

from aiohttp import web
from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, CallbackQuery, Message, TelegramObject
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

from .config import settings
from .db import DB
from .handlers import router
from .manager import Manager

log = logging.getLogger("ludo")


class UserMiddleware(BaseMiddleware):
    """Upsert user on each update, block banned users, throttle button spam."""

    def __init__(self, db: DB):
        self.db = db
        self.seen: dict[int, float] = {}
        self.last_cb: dict[int, float] = {}

    async def __call__(self, handler: Callable[[TelegramObject, dict], Awaitable[Any]], event: TelegramObject,
                       data: dict) -> Any:
        u = data.get("event_from_user")
        if u and not u.is_bot:
            now = time.time()
            if isinstance(event, CallbackQuery):
                if now - self.last_cb.get(u.id, 0) < 0.35:
                    await event.answer("😅 Dheere dheere")
                    return
                self.last_cb[u.id] = now
            if now - self.seen.get(u.id, 0) > 120 or isinstance(event, Message):
                row = await self.db.touch(u.id, u.full_name, u.username, bool(u.is_premium))
                self.seen[u.id] = now
                if row.banned:
                    if isinstance(event, CallbackQuery):
                        await event.answer("🚫 Tum banned ho.", show_alert=True)
                    return
        return await handler(event, data)


async def build() -> tuple:
    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    db = DB()
    await db.init()
    manager = Manager(bot, db)
    dp = Dispatcher()
    mw = UserMiddleware(db)
    dp.message.outer_middleware(mw)
    dp.callback_query.outer_middleware(mw)
    dp.include_router(router)
    dp["db"], dp["manager"] = db, manager
    return bot, dp, db, manager


async def set_commands(bot: Bot) -> None:
    await bot.set_my_commands([
        BotCommand(command="ludo", description="🎲 Ludo game shuru karo"),
        BotCommand(command="profile", description="👤 Profile & stats"),
        BotCommand(command="top", description="🏆 Leaderboard"),
        BotCommand(command="daily", description="🎁 Daily bonus"),
        BotCommand(command="shop", description="🛒 Coins shop (Stars)"),
        BotCommand(command="rules", description="📖 Rules"),
        BotCommand(command="stopludo", description="🛑 Game rok do (host/admin)"),
    ])


async def run_polling() -> None:
    bot, dp, db, manager = await build()
    await bot.delete_webhook(drop_pending_updates=True)
    await set_commands(bot)
    log.info("restored %s games", await manager.restore())
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await manager.shutdown()
        await db.close()


def run_webhook() -> None:
    path = f"/webhook/{settings.webhook_secret}"
    url = settings.webhook_base.rstrip("/") + path

    async def on_startup(app: web.Application) -> None:
        bot, dp, db, manager = app["ctx"]
        await set_commands(bot)
        await bot.set_webhook(url, secret_token=settings.webhook_secret[:256],
                              allowed_updates=dp.resolve_used_update_types(), drop_pending_updates=False)
        log.info("webhook set, restored %s games", await manager.restore())

    async def on_cleanup(app: web.Application) -> None:
        bot, dp, db, manager = app["ctx"]
        await manager.shutdown()
        await bot.session.close()
        await db.close()

    async def make_app() -> web.Application:
        bot, dp, db, manager = await build()
        app = web.Application()
        app["ctx"] = (bot, dp, db, manager)
        app.router.add_get("/", lambda r: web.Response(text="Ludo bot is alive 🎲"))
        app.router.add_get("/healthz", lambda r: web.Response(text="ok"))
        SimpleRequestHandler(dispatcher=dp, bot=bot, secret_token=settings.webhook_secret[:256]).register(app, path=path)
        setup_application(app, dp, bot=bot)
        app.on_startup.append(on_startup)
        app.on_cleanup.append(on_cleanup)
        return app

    web.run_app(make_app(), host="0.0.0.0", port=settings.port)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not settings.bot_token:
        raise SystemExit("BOT_TOKEN env var missing")
    if settings.webhook_base:
        run_webhook()
    else:
        asyncio.run(run_polling())


if __name__ == "__main__":
    main()
