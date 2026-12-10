"""Telegram Mini App initData validation."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl


class AuthError(Exception):
    pass


def validate_init_data(init_data: str, token: str, max_age: int = 7 * 86400) -> dict:
    """Return the Telegram user dict (id, first_name, ...). Raises AuthError."""
    if not init_data:
        raise AuthError("missing initData")
    try:
        parsed = dict(parse_qsl(init_data, keep_blank_values=True))
        got = parsed.pop("hash")
    except Exception:
        raise AuthError("bad initData")
    check = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, got):
        raise AuthError("bad signature")
    if time.time() - int(parsed.get("auth_date", "0")) > max_age:
        raise AuthError("expired")
    try:
        user = json.loads(parsed["user"])
    except Exception:
        raise AuthError("no user")
    user["_start_param"] = parsed.get("start_param", "")
    return user


def sign_init_data(user: dict, token: str, extra: dict | None = None) -> str:
    """Test helper: build a valid initData string."""
    from urllib.parse import urlencode

    data = {"auth_date": str(int(time.time())), "user": json.dumps(user, separators=(",", ":"))}
    data.update(extra or {})
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(data)
