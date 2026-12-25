"""Verify Telegram Mini App `initData` and issue short-lived app sessions.

Telegram signs `initData` with a key derived from the bot token:
  secret = HMAC_SHA256(key="WebAppData", msg=bot_token)
  hash   = HMAC_SHA256(key=secret, msg=data_check_string)
where data_check_string is every field except `hash`, sorted and joined with
newlines as `key=value`. See https://core.telegram.org/bots/webapps#validating-data.

The session token issued afterwards is HMAC-signed with a key derived from the
bot token too, so no extra secret has to be configured.
"""

import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

INIT_DATA_MAX_AGE = 24 * 3600        # initData older than this is rejected
SESSION_TTL = 12 * 3600              # app sessions last half a day
_CLOCK_SKEW = 60                     # tolerate a little clock drift


class AuthError(ValueError):
    """initData or a session token is missing, forged or expired."""


def _signing_key(bot_token: str, label: bytes) -> bytes:
    return hmac.new(label, bot_token.encode("utf-8"), hashlib.sha256).digest()


def verify_init_data(init_data: str, bot_token: str, *, now: float | None = None,
                     max_age: int = INIT_DATA_MAX_AGE) -> dict:
    """Return the Telegram user dict from a valid `initData` string, or raise AuthError."""
    if not init_data or not bot_token:
        raise AuthError("missing initData or bot token")

    fields = dict(parse_qsl(init_data, keep_blank_values=True))
    received = fields.pop("hash", "")
    if not received:
        raise AuthError("initData has no hash")

    data_check = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret = _signing_key(bot_token, b"WebAppData")
    expected = hmac.new(secret, data_check.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received.lower()):
        raise AuthError("initData signature does not match")

    try:
        auth_date = int(fields.get("auth_date", "0"))
    except ValueError as exc:
        raise AuthError("auth_date is not a number") from exc
    current = time.time() if now is None else now
    if auth_date <= 0 or current - auth_date > max_age or auth_date - current > _CLOCK_SKEW:
        raise AuthError("initData is expired")

    try:
        user = json.loads(fields.get("user", "null"))
    except json.JSONDecodeError as exc:
        raise AuthError("user field is not JSON") from exc
    if not isinstance(user, dict) or not isinstance(user.get("id"), int):
        raise AuthError("initData has no user")
    return user


def issue_session(user_id: int, bot_token: str, *, now: float | None = None,
                  ttl: int = SESSION_TTL) -> str:
    """Return a signed `user_id.expiry.signature` token for the web app."""
    if not bot_token:
        raise AuthError("bot token is not configured")
    current = time.time() if now is None else now
    payload = f"{int(user_id)}.{int(current + ttl)}"
    key = _signing_key(bot_token, b"AnimeDL-app-session")
    signature = hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def read_session(token: str, bot_token: str, *, now: float | None = None) -> int | None:
    """Return the user id for a valid, unexpired session token, otherwise None."""
    if not token or not bot_token:
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    user_part, expiry_part, signature = parts
    key = _signing_key(bot_token, b"AnimeDL-app-session")
    expected = hmac.new(key, f"{user_part}.{expiry_part}".encode("utf-8"),
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        return None
    try:
        user_id, expiry = int(user_part), int(expiry_part)
    except ValueError:
        return None
    current = time.time() if now is None else now
    if current >= expiry:
        return None
    return user_id
