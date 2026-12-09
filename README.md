# 🎲 Ludo Royale — Telegram Bot

Python 3.12 · aiogram 3.31+ (Bot API 10.x) · SQLAlchemy · Pillow · Render webhook deploy.

## Features
- 2–4 player Ludo: group lobby ya DM me **vs Bot (AI)**
- Har move pe **live board image** (Pillow) + Telegram ka **native 🎲 dice** (server-side fair)
- Rules: 6 pe bahar, capture ⚔️, safe ⭐ squares, exact home, extra turn, 3 sixes = cancel
- Modes: ⚡ Quick / 🏁 Full · turn timer 30/45/60/90s · AFK 3 baar → bot takeover
- Crash-safe: running games DB snapshot se restart ke baad restore
- Economy: coins, `/daily` streak bonus, ELO, `/top`, entry-bet pots (5% fee burn)
- **Telegram Stars shop** (`/shop`), `/paysupport`, admin `/refund`
- Premium perks: 💎 badge, 1.5x daily/XP, **custom emoji** + **button icons/colors** (Bot API 9.4)
- Admin: `/stats /give /ban /unban /broadcast /refund`

## Local run
```bash
pip install -r requirements.txt
cp .env.example .env      # BOT_TOKEN + ADMIN_IDS bharo
python -m bot.main        # WEBHOOK_BASE khali => long polling + SQLite
pytest                    # engine + full-game smoke tests
```

## Render deploy
1. BotFather → `/newbot` → token lo. (Optional: `/setcommands` bot khud set kar leta hai.)
2. Repo ko GitHub pe push karo.
3. Render → **New → Blueprint** → repo select. `render.yaml` Web Service + Postgres bana dega.
4. Env vars: `BOT_TOKEN`, `ADMIN_IDS` (apni numeric ID — @userinfobot se).
5. Deploy ke baad bot khud webhook set kar leta hai (`RENDER_EXTERNAL_URL` se).

**Dhyan rakho**
- Render **free** web service idle pe sleep karta hai → webhook pe pehla message late hoga aur timers ruk sakte hain. Bot ko 24x7 smooth chalana hai to **Starter** plan lo.
- Render ka free Postgres temporary hota hai; coins/ELO permanent chahiye to paid DB ya Neon/Supabase ka `DATABASE_URL` use karo. Plans/pricing deploy se pehle Render pricing page pe verify kar lo.
- SQLite Render pe persist **nahi** hota — production me Postgres hi.

## Premium features on karna (tumhara Telegram Premium)
Bot API 9.4 (Feb 2026): **bot owner ke Premium se** bot messages me custom emoji aur buttons pe icon/color chalte hain.
1. Koi emoji pack chuno, IDs nikalo: `BOT_TOKEN=... python tools/scan_emoji_pack.py <pack_name>`
2. Env: `USE_CUSTOM_EMOJI=1`, `CUSTOM_EMOJI={"dice":"<id>","coin":"<id>","crown":"<id>"}`
3. Button icons: `BUTTON_ICONS=1` (naam `dice` wala icon Roll button pe lagta hai)
4. Button colors: `BUTTON_STYLES=1` (default on; Join/Roll green, Start blue, Cancel red)

## Next-level ideas (Bot API 10.x se)
- **Ephemeral messages** (10.2/10.4): group me sirf current player ko private hint/stats dikhana
- **Widgets** (10.4, abhi sirf private chat): DM me interactive board widget
- **Disabled buttons** (10.3): lobby/roll buttons grey-out
- **Mini App board** (full-screen, animations) + Telegram Stars tournaments
- Rematch button, teams (2v2), spectators, achievements, seasons
