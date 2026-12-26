# AnimeDL — shared Wzgram bot client
# One Telegram session is shared by the anime core and leech engine.
from __future__ import annotations

import asyncio
import logging
import wzgram
import wzgram.utils as wz_utils

if hasattr(wz_utils, "MIN_CHANNEL_ID"):
    wz_utils.MIN_CHANNEL_ID = -100999999999999


def _verify_framework_integrity() -> None:
    if not hasattr(wz_utils, "unbound_handler_args"):
        raise RuntimeError(
            "Broken Wzgram install. Reinstall with:\n"
            "pip uninstall -y wzgram\n"
            "pip install --force-reinstall --no-cache-dir 'wzgram>=3.1.7'"
        )


_verify_framework_integrity()

from wzgram.enums import ParseMode

import config
from telegram_client import AnimeDLClient
from telegram_storage import SerializedSQLiteStorage

logger = logging.getLogger(__name__)

client_kwargs = dict(
    name="animedl_session",
    api_id=config.API_ID,
    api_hash=config.API_HASH,
    bot_token=config.BOT_TOKEN,
    workdir=str(config.SESSIONS_PATH),
    # Wzgram's update batches write peers/usernames/state concurrently.  Keep
    # the existing session file, but serialize its SQLite connection so one
    # batch cannot corrupt another batch's aiosqlite operation.
    storage_engine=SerializedSQLiteStorage("animedl_session", config.SESSIONS_PATH),
    start_attempts=int(getattr(config, "TELEGRAM_START_ATTEMPTS", 5) or 5),
    workers=int(getattr(config, "CLIENT_WORKERS", 100) or 100),
    parse_mode=ParseMode.HTML,
    max_concurrent_transmissions=int(
        getattr(config, "MAX_CONCURRENT_TRANSMISSIONS", 10) or 10),
    # Anime command/callback plugins are auto-loaded from this package;
    # the leech module registers its handlers explicitly at import time.
    plugins=dict(root="animedl.telegram.plugins"),
)

# Optional Wzgram client settings; unsupported options are removed on retry.
for key, value in (
    ("link_preview_options", None),          # handled per-call by uikit
    ("max_listeners", 0),                    # 0 = unlimited pending listeners
    ("auto_no_updates", False),
):
    if value is not None:
        client_kwargs.setdefault(key, value)

try:
    app = AnimeDLClient(**client_kwargs)
except TypeError as exc:  # pragma: no cover - unknown kwarg on older forks
    logger.warning("Client() rejected an optional kwarg (%s) — retrying minimal",
                   exc)
    for optional in (
        "max_listeners", "auto_no_updates", "link_preview_options", "storage_engine",
    ):
        client_kwargs.pop(optional, None)
    app = AnimeDLClient(**client_kwargs)
    if not isinstance(app.storage, SerializedSQLiteStorage):
        # Older Wzgram releases do not accept storage_engine.  Replace the
        # default backend immediately rather than silently losing the fix.
        app.storage = SerializedSQLiteStorage(
            app.name, app.workdir,
            session_string=getattr(app, "session_string", None),
            in_memory=getattr(app, "in_memory", None),
        )

def _detect_framework() -> str:
    return "Wzgram"


logger.info("Shared AnimeDL client created — framework=%s",
            _detect_framework())


def anime_admin_pending(user_id) -> bool:
    """True while the anime core is waiting for a text input from this admin
    (ban/unban/add-channel prompts). Used by the leech URL filter so admin
    link inputs are not hijacked by the leech downloader."""
    try:
        from animedl.telegram.plugins.callbacks.admin import admin_states
        return user_id in admin_states
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Framework introspection (reported by /health and the web console)
# ---------------------------------------------------------------------------

def _framework_name() -> str:
    return _detect_framework()


def _framework_version() -> str:
    try:
        import wzgram
        return str(getattr(wzgram, "__version__", "?"))
    except Exception:
        return "?"


def framework_info() -> dict:
    """Small dict for status/health surfaces."""
    import wzgram
    return {
        "name": _framework_name(),
        "module": "wzgram",
        "version": _framework_version(),
        "path": getattr(wzgram, "__file__", ""),
    }


# ---------------------------------------------------------------------------
# Handler-level resilience (WZGram shares Pyrogram's dispatcher semantics)
# ---------------------------------------------------------------------------
# Longest startup wait we will sit through in-process.  Anything longer is
# surfaced so the operator can see it instead of the bot silently hanging.
MAX_STARTUP_FLOOD_WAIT = 3600


async def start_with_flood_wait(client, max_wait: int = MAX_STARTUP_FLOOD_WAIT) -> None:
    """Start the client, waiting out a login FloodWait instead of crashing.

    A crash makes the host restart the process, which asks Telegram to sign in
    again and renews the same wait.  Waiting here, then disconnecting cleanly
    before retrying, avoids that loop.  Other errors propagate unchanged.
    """
    while True:
        try:
            await client.start()
            return
        except Exception as exc:  # noqa: BLE001 - only FloodWait is handled
            if type(exc).__name__ != "FloodWait":
                raise
            wait = int(getattr(exc, "value", 0) or 0)
            if wait > max_wait:
                raise
            logger.warning("Telegram rate-limited the bot login; waiting %ss before retrying", wait)
            try:
                await client.stop()  # a half-started client cannot be started again
            except Exception:  # noqa: BLE001
                pass
            await asyncio.sleep(wait + 5)


def install_global_flood_wait_guard(flood_threshold: int = 0) -> None:
    """Auto-sleep through short FloodWaits instead of dropping the update.

    WZGram/Pyrogram raise ``FloodWait`` out of a handler and the update is
    lost unless the handler catches it. Setting a sleep threshold on the
    client makes the library wait and retry transparently for any wait below
    ``flood_threshold`` seconds; long waits still raise so the operator can
    see them in the console feed.
    """
    try:
        if flood_threshold:
            app.sleep_threshold = flood_threshold
        logger.info("FloodWait guard: auto-sleep up to %ss",
                    getattr(app, "sleep_threshold", 0))
    except Exception as e:  # pragma: no cover
        logger.debug("flood guard not applied: %s", e)


# ---------------------------------------------------------------------------
# Global error handler — unblock the spinner, log the traceback, stay alive
# ---------------------------------------------------------------------------
_ERROR_TAIL_KEY = "_animedl_err_tail"


async def _on_handler_error(client, exception, update_handler, update,
                            users, chats):  # noqa: ARG001 - fixed signature
    """Central handler for exceptions that escaped a message/callback handler.

    Without this, a failing handler leaves the tapped button spinning forever
    and writes nothing anyone can read. Here we log a deduplicated traceback to
    the console feed and clear the spinner with a short, non-technical message.
    """
    import traceback

    name = type(exception).__name__
    where = getattr(update_handler, "callback", None)
    where = getattr(where, "__qualname__", "?")
    tb = "".join(traceback.format_exception(exception))[-1800:]

    # Log once per (handler, error) pair per minute — a hot loop must not
    # flood the log file or the console activity feed.
    import time
    now = time.time()
    memo = app.__dict__.setdefault(_ERROR_TAIL_KEY, {})
    key = (where, name, str(exception)[:80])
    last = memo.get(key, 0)
    if now - last > 60:
        memo[key] = now
        logger.error("Unhandled %s in %s: %s", name, where, exception)
        logger.debug("Traceback for %s:\n%s", where, tb)
        try:
            import console_api
            console_api.add_activity(f"⚠️ {name} in {where} — {exception}", "warn")
        except Exception:
            pass
        try:
            if len(memo) > 200:            # keep the memo bounded
                memo.clear()
                memo[key] = now
        except Exception:
            pass

    # Clear the user's spinner with something they can act on.
    try:
        from wzgram.raw.types import InputMessageCallbackQuery
        if isinstance(update, InputMessageCallbackQuery):
            await client.answer_callback_query(
                update.query_id,
                "⚠️ ᴛʜᴀᴛ ᴀᴄᴛɪᴏɴ ʜɪᴛ ᴀɴ ᴇʀʀᴏʀ — ᴛʀʏ ᴀɢᴀɪɴ",
                show_alert=False,
            )
    except Exception:
        pass


def install_error_handler() -> bool:
    """Register the global error handler on the shared client (idempotent)."""
    try:
        from wzgram.errors import FloodWait, RPCError
        app.add_handler(
            __import__("wzgram.handlers", fromlist=["ErrorHandler"]).ErrorHandler(
                _on_handler_error, exceptions=[Exception]
            ),
            group=-1,                      # runs before user groups
        )
        logger.info("Global error handler installed")
        return True
    except Exception as e:  # pragma: no cover - older fork without on_error
        logger.debug("global error handler not installed: %s", e)
        return False
