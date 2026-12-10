from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover
    pass


def _ids(s: str) -> set:
    return {int(x) for x in s.replace(" ", "").split(",") if x.strip().lstrip("-").isdigit()}


def _db_url() -> str:
    url = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///ludo.db")
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://"):]
    return url


@dataclass
class Settings:
    bot_token: str = field(default_factory=lambda: os.getenv("BOT_TOKEN", ""))
    owner_id: int = field(default_factory=lambda: int(os.getenv("OWNER_ID", "5756431630")))
    admin_ids: set = field(default_factory=lambda: _ids(os.getenv("ADMIN_IDS", "")) | {int(os.getenv("OWNER_ID", "5756431630"))})
    bot_username: str = field(default_factory=lambda: os.getenv("BOT_USERNAME", "LUDO_KING_TOURNAMENT_APP"))
    app_short: str = field(default_factory=lambda: os.getenv("APP_SHORT", ""))  # BotFather /newapp short name (optional)
    group_url: str = field(default_factory=lambda: os.getenv("TOURNAMENT_GROUP", "https://t.me/LudoTournamentGrp"))
    dev_handle: str = field(default_factory=lambda: os.getenv("DEV_HANDLE", "kurosentinel"))
    redis_url: str = field(default_factory=lambda: os.getenv("UPSTASH_REDIS_URL") or os.getenv("REDIS_URL", ""))
    webhook_base: str = field(default_factory=lambda: os.getenv("WEBHOOK_BASE") or os.getenv("RENDER_EXTERNAL_URL", ""))
    webhook_secret: str = field(default_factory=lambda: os.getenv("WEBHOOK_SECRET", "ludo-secret-change-me"))
    port: int = field(default_factory=lambda: int(os.getenv("PORT", "8080")))
    turn_seconds: int = field(default_factory=lambda: int(os.getenv("TURN_SECONDS", "45")))
    start_coins: int = field(default_factory=lambda: int(os.getenv("START_COINS", "1000")))
    daily_base: int = field(default_factory=lambda: int(os.getenv("DAILY_BASE", "200")))
    # Premium features (Bot API 9.4+: needs the BOT OWNER to have Telegram Premium)
    use_custom_emoji: bool = field(default_factory=lambda: os.getenv("USE_CUSTOM_EMOJI", "0") == "1")
    button_icons: bool = field(default_factory=lambda: os.getenv("BUTTON_ICONS", "0") == "1")
    button_styles: bool = field(default_factory=lambda: os.getenv("BUTTON_STYLES", "1") == "1")
    custom_emoji: dict = field(default_factory=lambda: json.loads(os.getenv("CUSTOM_EMOJI", "{}") or "{}"))
    # Stars shop: (stars, coins)
    packs: tuple = ((25, 3000), (50, 7500), (100, 18000), (250, 50000))


settings = Settings()
