"""One-time download handoff from the Mini App to the bot's DM flow.

The app asks for a link; the server stores {user, series id, episode index}
under a random token and returns `https://t.me/<bot>?start=dl_<token>`.  The
bot redeems the token once, only for the same Telegram user, within TTL.

Telegram start parameters are limited to 64 characters, so the request stays
server-side.  Entries live in process memory: a restart invalidates pending
links, which is acceptable for a 10-minute window.
"""

from __future__ import annotations

import re
import secrets
import threading
import time

TTL_SECONDS = 600
MAX_ENTRIES = 2048
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

_lock = threading.Lock()
_entries: dict[str, dict] = {}


def _prune(now: float) -> None:
    for key in [k for k, v in _entries.items() if v["expires"] <= now]:
        _entries.pop(key, None)
    while len(_entries) > MAX_ENTRIES:
        _entries.pop(next(iter(_entries)), None)


def create(user_id: int, series_id: str, episode_index: int, *, now: float | None = None) -> str:
    """Store a request and return its token (fits in a Telegram start parameter)."""
    now = time.time() if now is None else now
    token = secrets.token_urlsafe(18)  # 24 URL-safe characters
    with _lock:
        _entries[token] = {
            "user_id": int(user_id),
            "series_id": str(series_id),
            "episode_index": int(episode_index),
            "expires": now + TTL_SECONDS,
        }
        _prune(now)  # after the insert, so the cap is never exceeded
    return token


def redeem(token: str, user_id: int, *, now: float | None = None) -> dict | None:
    """Return the request once, for its own user, before it expires; otherwise None."""
    now = time.time() if now is None else now
    if not isinstance(token, str) or not TOKEN_RE.match(token):
        return None
    with _lock:
        entry = _entries.pop(token, None)  # single use, even on a wrong user
    if entry is None or entry["expires"] <= now:
        return None
    if entry["user_id"] != int(user_id):
        return None
    return {"series_id": entry["series_id"], "episode_index": entry["episode_index"]}


def _reset_for_tests() -> None:
    with _lock:
        _entries.clear()
