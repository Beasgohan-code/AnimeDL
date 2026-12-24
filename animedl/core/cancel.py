"""Cooperative cancellation for one anime download.

A download runs in a worker thread.  The Telegram callback that presses
"Cancel" runs on the event loop, so the request is stored in a registry keyed
by a short random id.  The worker thread binds its token with ``bind``; the
engine's child-process watchdog polls ``is_cancelled`` and kills the child.

``DownloadCancelled`` derives from ``BaseException`` so that the many
``except Exception`` fallbacks in the provider chain cannot swallow it and
start the next candidate.
"""

from __future__ import annotations

import secrets
import threading


class DownloadCancelled(BaseException):
    """Raised inside the worker when the user cancelled the transfer."""


class CancelToken:
    __slots__ = ("token_id", "owner_id", "_event")

    def __init__(self, token_id: str, owner_id):
        self.token_id = token_id
        self.owner_id = owner_id
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()


_lock = threading.Lock()
_tokens: dict[str, CancelToken] = {}
_local = threading.local()


def new_token(owner_id) -> CancelToken:
    """Create and register a token for one transfer."""
    with _lock:
        token_id = secrets.token_hex(4)
        while token_id in _tokens:
            token_id = secrets.token_hex(4)
        token = CancelToken(token_id, owner_id)
        _tokens[token_id] = token
    return token


def release(token: CancelToken | None) -> None:
    if token is None:
        return
    with _lock:
        _tokens.pop(token.token_id, None)


def bind(token: CancelToken | None) -> None:
    """Attach the token to the current worker thread."""
    _local.token = token


def current() -> CancelToken | None:
    return getattr(_local, "token", None)


def is_cancelled(token: CancelToken | None = None) -> bool:
    token = token if token is not None else current()
    return bool(token and token.cancelled)


def check(token: CancelToken | None = None) -> None:
    """Raise ``DownloadCancelled`` if the bound/given token was cancelled."""
    if is_cancelled(token):
        raise DownloadCancelled()


def request_cancel(token_id: str, user_id, *, is_owner: bool = False) -> str:
    """Return ``ok``, ``forbidden`` or ``gone``."""
    with _lock:
        token = _tokens.get(str(token_id))
    if token is None:
        return "gone"
    if not (is_owner or (token.owner_id is not None and user_id == token.owner_id)):
        return "forbidden"
    token.cancel()
    return "ok"
