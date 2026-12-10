# Ludo King Tournament — Telegram bot + Mini App

Real Ludo (not the dice emoji): animated board, 3D dice, sound + music, 2–4 players, bots, group rooms,
knockout tournaments, ELO ranks, daily rewards, themes/dice skins, Telegram Stars shop.
Coins are **virtual game currency with no cash value** and cannot be withdrawn.

## Deploy (Render + Upstash Redis)
1. **Upstash**: console.upstash.com -> Create Database (Redis, free) -> open it -> **TCP** tab -> copy the `rediss://...` URL.
2. **Render**: New -> Web Service (or Blueprint) from this repo. Environment variables:
   - `BOT_TOKEN` — from BotFather (never commit it)
   - `UPSTASH_REDIS_URL` — the URL from step 1
   - `WEBHOOK_SECRET` — any random string
   - `PYTHON_VERSION` = `3.12.7`
3. Build `pip install -r requirements.txt`, start `python -m bot.main`.
4. **BotFather** -> `/newapp` -> select the bot -> Web App URL `https://<your-service>.onrender.com/app/`
   -> short name (e.g. `play`) -> set env `APP_SHORT=play`.
5. Free plan sleeps: add an UptimeRobot HTTP monitor on `https://<your-service>.onrender.com/healthz` (5 min).
6. Optional: BotFather `/setuserpic` (see `assets/PROMPTS.md`), `/setdescription`, `/setabouttext`.

## Local
`pip install -r requirements.txt && python -m pytest` · Mini App without Telegram: `python tools/dev_server.py 0.35`.
Without `UPSTASH_REDIS_URL` the bot uses volatile in-memory storage (data lost on restart).

## Custom art
Put a PNG at `assets/banner.png` to replace the generated welcome banner.

## Admin commands (owner/admin IDs)
`/stats` `/give` `/ban` `/unban` `/refund` `/broadcast` · `/tournament` creates a tournament in a group.
