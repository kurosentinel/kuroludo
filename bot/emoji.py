"""Premium custom-emoji helpers (Bot API 9.4+, bot owner must have Telegram Premium).

Set CUSTOM_EMOJI='{"dice":"5368324170671202286", "crown":"..."}' and USE_CUSTOM_EMOJI=1.
If an id is missing (or the feature is off) the plain fallback emoji is used.
"""
from __future__ import annotations

from .config import settings


def ce(name: str, fallback: str) -> str:
    cid = settings.custom_emoji.get(name)
    if settings.use_custom_emoji and cid:
        return f'<tg-emoji emoji-id="{cid}">{fallback}</tg-emoji>'
    return fallback


def btn_extra(name: str | None = None, style: str | None = None) -> dict:
    """Extra kwargs for InlineKeyboardButton: icon_custom_emoji_id / style (Bot API 9.4)."""
    extra: dict = {}
    cid = settings.custom_emoji.get(name or "")
    if settings.button_icons and settings.use_custom_emoji and cid:
        extra["icon_custom_emoji_id"] = cid
    if style and settings.button_styles:
        extra["style"] = style  # "primary" | "success" | "danger"
    return extra
