"""Unicode text styling: small caps + sans-serif bold (works in any Telegram client)."""
from __future__ import annotations

_SC = dict(zip("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ"))


def sc(text: str) -> str:
    """small caps: 'Ludo King' -> 'ʟᴜᴅᴏ ᴋɪɴɢ'"""
    return "".join(_SC.get(c.lower(), c) if c.isascii() and c.isalpha() else c for c in text)


def bd(text: str) -> str:
    """sans-serif bold: 'Ludo 7' -> '𝗟𝘂𝗱𝗼 𝟳'"""
    out = []
    for c in text:
        o = ord(c)
        if "A" <= c <= "Z":
            out.append(chr(0x1D5D4 + o - 65))
        elif "a" <= c <= "z":
            out.append(chr(0x1D5EE + o - 97))
        elif "0" <= c <= "9":
            out.append(chr(0x1D7EC + o - 48))
        else:
            out.append(c)
    return "".join(out)


def title(text: str) -> str:
    """Bold headline."""
    return bd(text.upper())


def sb(text: str) -> str:
    """serif bold: 'Ludo 7' -> '𝐋𝐮𝐝𝐨 𝟕'"""
    out = []
    for c in text:
        o = ord(c)
        if "A" <= c <= "Z":
            out.append(chr(0x1D400 + o - 65))
        elif "a" <= c <= "z":
            out.append(chr(0x1D41A + o - 97))
        elif "0" <= c <= "9":
            out.append(chr(0x1D7CE + o - 48))
        else:
            out.append(c)
    return "".join(out)
