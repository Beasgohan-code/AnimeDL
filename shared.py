# AnimeDL — shared bot client
# Single Telegram client shared by the anime downloader (cantarella/) and the
# leech engine (leechbot/). Both register their handlers on this one instance,
# so the whole bot runs as a single Telegram session / single process.
#
# Framework: **WZGram** (github.com/rjriajul/wzgram) — a high-performance
# Pyrogram fork. It still imports as ``pyrogram`` (so every existing import in
# this repo keeps working) but ships a much faster MTProto crypto core
# (warpcrypto), newer Telegram layers, sqlite-backed sessions and extra
# Bot API helpers. We import ``wzgram`` first so it is explicit, and fall back
# to a plain ``pyrogram`` install for older environments.
#
# License: GPL-3.0 (anime core), MIT (leech core) — see LICENSE and LICENSES/.

from __future__ import annotations

import logging

try:  # WZGram (preferred) — provides the ``pyrogram`` module name
    import wzgram  # noqa: F401
except Exception:  # pragma: no cover - legacy Pyrogram/Kurigram install
    pass

import pyrogram.utils as pyro_utils

# WZGram 3.x dropped the old ``MIN_CHANNEL_ID`` monkey-patch helper: 64-bit
# channel ids are supported natively. Keep the patch only when it still exists
# so both 2.x (Kurigram) and 3.x (WZGram) installs behave correctly.
if hasattr(pyro_utils, "MIN_CHANNEL_ID"):
    pyro_utils.MIN_CHANNEL_ID = -100999999999999

# ---------------------------------------------------------------------------
# Upgrade-integrity guard
# ---------------------------------------------------------------------------
# Mixing an old Kurigram install with WZGram leaves a stale ``pyrogram/utils/``
# *package* next to WZGram's ``pyrogram/utils.py`` *module*. Imports then
# resolve to the wrong one and every ``@Client.on_*`` decorator dies with
#     AttributeError: module 'pyrogram.utils' has no attribute 'unbound_handler_args'
# Detect that exact state up-front and fail with an actionable message instead
# of a confusing traceback somewhere deep in a plugin.
def _verify_framework_integrity() -> None:
    import pyrogram.utils as _pu
    if hasattr(_pu, "unbound_handler_args"):
        return
    raise RuntimeError(
        "Broken Telegram framework install: pyrogram.utils is a stale package "
        f"({getattr(_pu, '__file__', '?')}). A leftover Kurigram install is "
        "shadowing WZGram. Fix it with:\n\n"
        "    pip uninstall -y kurigram pyrogram wzgram\n"
        "    pip install --force-reinstall --no-cache-dir 'wzgram>=3.1.7'\n"
        "    pip install 'wzgram>=3.1.7'"
    )


_verify_framework_integrity()

from pyrogram import Client
from pyrogram.enums import ParseMode

import config

logger = logging.getLogger(__name__)

client_kwargs = dict(
    name="animedl_session",
    api_id=config.API_ID,
    api_hash=config.API_HASH,
    bot_token=config.BOT_TOKEN,
    workdir=str(config.SESSIONS_PATH),
    workers=int(getattr(config, "CLIENT_WORKERS", 100) or 100),
    parse_mode=ParseMode.HTML,
    max_concurrent_transmissions=int(
        getattr(config, "MAX_CONCURRENT_TRANSMISSIONS", 10) or 10),
    # Anime command/callback plugins are auto-loaded from this package;
    # the leech module registers its handlers explicitly at import time.
    plugins=dict(root="cantarella.telegram.plugins"),
)

# WZGram-only niceties (ignored by Pyrogram 2.x if unsupported).
for key, value in (
    ("link_preview_options", None),          # handled per-call by uikit
    ("max_listeners", 0),                    # 0 = unlimited pending listeners
    ("auto_no_updates", False),
):
    if value is not None:
        client_kwargs.setdefault(key, value)

try:
    app = Client(**client_kwargs)
except TypeError as exc:  # pragma: no cover - unknown kwarg on older forks
    logger.warning("Client() rejected an optional kwarg (%s) — retrying minimal",
                   exc)
    for optional in ("max_listeners", "auto_no_updates", "link_preview_options"):
        client_kwargs.pop(optional, None)
    app = Client(**client_kwargs)

def _detect_framework() -> str:
    """True when the installed ``pyrogram`` package is the WZGram fork.

    WZGram ships its fast crypto core as the ``warpcrypto`` dependency, which
    stock Pyrogram does not have — a reliable, cheap probe.
    """
    try:
        import warpcrypto  # noqa: F401
        return "WZGram"
    except Exception:
        return "Pyrogram"


logger.info("Shared AnimeDL client created — framework=%s",
            _detect_framework())


def anime_admin_pending(user_id) -> bool:
    """True while the anime core is waiting for a text input from this admin
    (ban/unban/add-channel prompts). Used by the leech URL filter so admin
    link inputs are not hijacked by the leech downloader."""
    try:
        from cantarella.telegram.plugins.callbacks.admin import admin_states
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
        import pyrogram
        return str(getattr(pyrogram, "__version__", "?"))
    except Exception:
        return "?"


def framework_info() -> dict:
    """Small dict for status/health surfaces."""
    import pyrogram
    return {
        "name": _framework_name(),
        "module": "pyrogram",
        "version": _framework_version(),
        "path": getattr(pyrogram, "__file__", ""),
    }


# ---------------------------------------------------------------------------
# Handler-level resilience (WZGram shares Pyrogram's dispatcher semantics)
# ---------------------------------------------------------------------------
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
        from pyrogram.raw.types import InputMessageCallbackQuery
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
        from pyrogram.errors import FloodWait, RPCError
        app.add_handler(
            __import__("pyrogram.handlers", fromlist=["ErrorHandler"]).ErrorHandler(
                _on_handler_error, exceptions=[Exception]
            ),
            group=-1,                      # runs before user groups
        )
        logger.info("Global error handler installed")
        return True
    except Exception as e:  # pragma: no cover - older fork without on_error
        logger.debug("global error handler not installed: %s", e)
        return False
