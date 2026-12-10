from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable

from aiohttp import web
from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, CallbackQuery, MenuButtonWebApp, Message, TelegramObject, WebAppInfo
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

from .config import settings
from .db import DB
from .handlers import make_notifier, make_tour_notifier, router
from .rooms import Hub
from .web import setup_routes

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
                    await event.answer("😅 Slow down")
                    return
                self.last_cb[u.id] = now
            if now - self.seen.get(u.id, 0) > 120 or isinstance(event, Message):
                row = await self.db.touch(u.id, u.full_name, u.username, bool(u.is_premium))
                self.seen[u.id] = now
                if row.banned:
                    if isinstance(event, CallbackQuery):
                        await event.answer("🚫 You are banned.", show_alert=True)
                    return
        return await handler(event, data)


async def build() -> tuple:
    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    db = DB()
    await db.init()
    hub = Hub(db, settings.bot_token)
    hub.notifier = make_notifier(bot)
    hub.tours.notifier = make_tour_notifier(bot)
    dp = Dispatcher()
    mw = UserMiddleware(db)
    dp.message.outer_middleware(mw)
    dp.callback_query.outer_middleware(mw)
    dp.include_router(router)
    dp["db"], dp["hub"] = db, hub
    return bot, dp, db, hub


async def set_commands(bot: Bot) -> None:
    await bot.set_my_commands([
        BotCommand(command="start", description="🎲 Menu / Play"),
        BotCommand(command="menu", description="📋 Main menu"),
        BotCommand(command="ludo", description="👥 Open a room in a group"),
        BotCommand(command="tournament", description="🏆 Tournaments"),
        BotCommand(command="profile", description="👤 Profile & stats"),
        BotCommand(command="top", description="🏆 Leaderboard"),
        BotCommand(command="daily", description="🎁 Daily bonus"),
        BotCommand(command="shop", description="🛒 Coins shop (Stars)"),
        BotCommand(command="rules", description="📖 Rules"),
        BotCommand(command="stopludo", description="🛑 Close the room"),
    ])
    for fn, kw in ((bot.set_my_name, {"name": "Ludo King Tournament"}),
                   (bot.set_my_short_description, {"short_description": "🎲 Real Ludo with friends & bots · knockout tournaments · live rooms · daily rewards"}),
                   (bot.set_my_description, {"description": "Play real Ludo — 3D dice, sound & music, rooms for friends and groups, knockout tournaments, ELO ranks, daily rewards and premium skins. Tap START to play!"})):
        try:
            await fn(**kw)
        except Exception:
            log.warning("profile text update skipped: %s", fn.__name__)
    if settings.webhook_base:
        try:
            await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(
                text="🎲 Play", web_app=WebAppInfo(url=settings.webhook_base.rstrip("/") + "/app/")))
        except Exception:
            log.exception("menu button failed")


async def start_http(app: web.Application) -> web.AppRunner:
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", settings.port).start()
    return runner


async def run_polling() -> None:
    """Local dev: long polling + Mini App web server on :PORT."""
    bot, dp, db, hub = await build()
    app = web.Application()
    app.router.add_get("/healthz", lambda r: web.Response(text="ok"))
    setup_routes(app, hub, db, bot)
    runner = await start_http(app)
    hub.start_background()
    await bot.delete_webhook(drop_pending_updates=True)
    await set_commands(bot)
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await hub.shutdown()
        await runner.cleanup()
        await db.close()


def run_webhook() -> None:
    path = f"/webhook/{settings.webhook_secret}"
    url = settings.webhook_base.rstrip("/") + path

    async def on_startup(app: web.Application) -> None:
        bot, dp, db, hub = app["ctx"]
        await set_commands(bot)
        await bot.set_webhook(url, secret_token=settings.webhook_secret[:256],
                              allowed_updates=dp.resolve_used_update_types(), drop_pending_updates=False)
        hub.start_background()
        log.info("webhook set -> %s", url.replace(settings.webhook_secret, "***"))

    async def on_cleanup(app: web.Application) -> None:
        bot, dp, db, hub = app["ctx"]
        await hub.shutdown()
        await bot.session.close()
        await db.close()

    async def make_app() -> web.Application:
        bot, dp, db, hub = await build()
        app = web.Application()
        app["ctx"] = (bot, dp, db, hub)
        app.router.add_get("/", lambda r: web.Response(text="Ludo King Tournament is alive 🎲"))
        app.router.add_get("/healthz", lambda r: web.Response(text="ok"))
        SimpleRequestHandler(dispatcher=dp, bot=bot, secret_token=settings.webhook_secret[:256]).register(app, path=path)
        setup_application(app, dp, bot=bot)
        setup_routes(app, hub, db, bot)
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
