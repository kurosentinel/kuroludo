"""Local Mini App dev server (no Telegram needed): python tools/dev_server.py -> prints a signed initData."""
import asyncio, os, sys
from unittest.mock import MagicMock
from aiohttp import web
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot.auth import sign_init_data
from bot.config import settings
from bot.db import DB
from bot.rooms import Hub
from bot.web import setup_routes

TOKEN = "123456:DEVTOKEN"; settings.bot_token = TOKEN

async def main(port=8099, tempo=1.0):
    db = DB("memory"); await db.init()
    hub = Hub(db, TOKEN); hub.tempo = tempo
    app = web.Application(); setup_routes(app, hub, db, MagicMock())
    r = web.AppRunner(app); await r.setup(); await web.TCPSite(r, "127.0.0.1", port).start()
    print("READY", flush=True)
    await asyncio.Event().wait()

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "init":
        print(sign_init_data({"id": int(sys.argv[2]), "first_name": sys.argv[3], "is_premium": True}, TOKEN))
    else:
        asyncio.run(main(tempo=float(sys.argv[1]) if len(sys.argv) > 1 else 1.0))
