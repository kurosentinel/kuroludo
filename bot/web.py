"""HTTP side of the Mini App: static files, JSON API (initData-authenticated), WebSocket mount."""
from __future__ import annotations

import json
import logging
from pathlib import Path

from aiohttp import web
from aiogram import Bot
from aiogram.types import LabeledPrice

from .auth import AuthError, validate_init_data
from .config import settings
from .db import DB
from .items import CATALOG
from .rooms import Hub

log = logging.getLogger("ludo.web")
WEBAPP = Path(__file__).resolve().parent.parent / "webapp"


def _json(data: dict, status: int = 200) -> web.Response:
    return web.json_response(data, status=status)


async def _auth(request: web.Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        raise web.HTTPBadRequest(text="bad json")
    try:
        u = validate_init_data(body.get("initData", ""), settings.bot_token)
    except AuthError as e:
        raise web.HTTPUnauthorized(text=str(e))
    request["body"] = body
    return u


def setup_routes(app: web.Application, hub: Hub, db: DB, bot: Bot) -> None:
    async def api_me(request: web.Request):
        u = await _auth(request)
        await db.touch(u["id"], u.get("first_name", "Player"), u.get("username"), bool(u.get("is_premium")))
        return _json(await db.profile(u["id"]))

    async def api_daily(request: web.Request):
        u = await _auth(request)
        ok, amt, streak = await db.daily(u["id"])
        return _json(dict(ok=ok, amount=amt, streak=streak, me=await db.profile(u["id"])))

    async def api_top(request: web.Request):
        await _auth(request)
        rows = await db.top("elo", 20)
        return _json(dict(rows=[dict(name=r.name, elo=r.elo, wins=r.wins, games=r.games, premium=r.is_premium)
                                for r in rows]))

    async def api_shop(request: web.Request):
        u = await _auth(request)
        b = request["body"]
        item = str(b.get("item", ""))
        act = b.get("act")
        if act == "buy":
            ok, msg = await db.buy(u["id"], item)
            if ok:
                ok, msg2 = await db.equip(u["id"], item)
        elif act == "equip":
            ok, msg = await db.equip(u["id"], item)
        else:
            return _json(dict(ok=False, msg="bad action"), 400)
        return _json(dict(ok=ok, msg=msg, me=await db.profile(u["id"])))

    async def api_catalog(request: web.Request):
        await _auth(request)
        return _json(dict(items=[dict(id=k, **v) for k, v in CATALOG.items()],
                          packs=[dict(stars=s, coins=c) for s, c in settings.packs]))

    async def api_invoice(request: web.Request):
        u = await _auth(request)
        i = int(request["body"].get("pack", -1))
        if not 0 <= i < len(settings.packs):
            return _json(dict(ok=False), 400)
        stars, coins = settings.packs[i]
        link = await bot.create_invoice_link(
            title=f"{coins} Ludo Coins", description=f"{coins} coins", payload=f"pack:{i}",
            currency="XTR", prices=[LabeledPrice(label=f"{coins} coins", amount=stars)], provider_token="")
        return _json(dict(ok=True, link=link))

    async def index(request: web.Request):
        return web.FileResponse(WEBAPP / "index.html", headers={"Cache-Control": "no-cache"})

    async def cfg_js(request: web.Request):
        js = "window.CFG=" + json.dumps(dict(bot=settings.bot_username, app=settings.app_short)) + ";"
        return web.Response(text=js, content_type="application/javascript", headers={"Cache-Control": "no-cache"})

    app.router.add_get("/app/config.js", cfg_js)
    app.router.add_get("/ws", hub.ws_handler)
    app.router.add_post("/api/me", api_me)
    app.router.add_post("/api/daily", api_daily)
    app.router.add_post("/api/top", api_top)
    app.router.add_post("/api/shop", api_shop)
    app.router.add_post("/api/catalog", api_catalog)
    app.router.add_post("/api/invoice", api_invoice)
    app.router.add_get("/app", index)
    app.router.add_get("/app/", index)
    if WEBAPP.exists():
        app.router.add_static("/app/", WEBAPP, show_index=False)
