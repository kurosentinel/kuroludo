"""Print custom-emoji IDs of a public emoji pack so you can use them in CUSTOM_EMOJI.

Usage:  BOT_TOKEN=... python tools/scan_emoji_pack.py <pack_short_name>
"""
import asyncio
import os
import sys

from aiogram import Bot


async def main(name: str) -> None:
    bot = Bot(os.environ["BOT_TOKEN"])
    try:
        s = await bot.get_sticker_set(name)
        for st in s.stickers:
            print(st.custom_emoji_id, st.emoji)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
