# ============================================================================
#  AnimeDL — Unified Entry Point
# ============================================================================
#  Runs the merged bot:
#    • anime downloader core  (animedl/ — plugins auto-loaded at start)
#    • leech engine           (leechbot/  — handlers registered at import)
#
#  Both cores share ONE Wzgram client (see shared.py) so the whole bot
#  runs as a single Telegram session in a single process.
#
#  Usage:  python main.py        (or: python -m animedl)
# ============================================================================

import os
import sys
import asyncio
from wzgram.enums import ParseMode  # noqa: E402
import logging

# ---------------------------------------------------------------------------
# Logging (before any bot imports)
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
# Wzgram 3.x exposes its implementation under the ``pyrogram`` logger name
# even when imported as ``wzgram``.  Set both names so reconnect INFO spam is
# suppressed while warnings and errors remain visible to the operator.
logging.getLogger("wzgram").setLevel(logging.WARNING)
logging.getLogger("pyrogram").setLevel(logging.WARNING)
logger = logging.getLogger("animedl")

import config  # noqa: E402

# ---------------------------------------------------------------------------
# Configuration pre-flight check
# ---------------------------------------------------------------------------
# Malformed values (API_ID=abc, WATCHDOG_ENABLED=maybe …) are collected by
# config's typed readers instead of crashing the import. Show them once, here,
# where an operator will actually read them.
if getattr(config, "PROBLEMS", None):
    print("=" * 62)
    print("  AnimeDL configuration warnings (defaults applied):")
    for _problem in config.PROBLEMS:
        print(f"   ! {_problem}")
    print("=" * 62)

_missing = config.missing_required()
if _missing:
    print("=" * 62)
    print("  AnimeDL cannot start — missing required configuration:")
    for name in _missing:
        print(f"   ✗ {name}")
    print("-" * 62)
    print("  Set them in your environment or in a .env file:")
    print("    API_ID / API_HASH  → https://my.telegram.org")
    print("    BOT_TOKEN          → https://t.me/BotFather")
    print("    OWNER_ID           → your numeric Telegram user ID")
    print("    MONGO_URL          → MongoDB connection string")
    print("=" * 62)
    sys.exit(1)

# ---------------------------------------------------------------------------
# Shared client + leech handler registration
# ---------------------------------------------------------------------------
# Importing `leechbot` attaches the shared client and sets up its logging;
# importing its submodules registers the leech command/callback/message
# handlers on the shared client. The anime core's handlers are registered
# automatically from the plugins root when the client starts.
import shared  # noqa: E402
from shared import app  # noqa: E402

# WZGram: transparently sleep through short FloodWaits instead of dropping the
# update (configurable with FLOOD_SLEEP_THRESHOLD=0 to disable).
shared.install_global_flood_wait_guard(config.FLOOD_SLEEP_THRESHOLD)

# Catch anything that escapes a handler: log it once and clear the user's
# spinner instead of leaving the button spinning forever with a silent traceback.
shared.install_error_handler()

import leechbot  # noqa: E402,F401  (client wiring + logging)
import leechbot.aliases  # noqa: E402,F401  (alias pre-processor — first)
import leechbot.commands  # noqa: E402,F401
import leechbot.callbacks  # noqa: E402,F401
import leechbot.handlers  # noqa: E402,F401

# ---------------------------------------------------------------------------
# Health-check web server (also used by Heroku / containers)
# ---------------------------------------------------------------------------
from aiohttp import web  # noqa: E402
from datetime import datetime  # noqa: E402

START_TIME = datetime.utcnow()


async def handle_root(request):
    return web.Response(text="AnimeDL is running 🚀")


async def handle_health(request):
    # Fully guarded: a probe (or the keep-alive pinger) must ALWAYS get a
    # 200-series answer, never a handler-crash 500 that reads as downtime.
    payload = {
        "status": "ok",
        "version": config.VERSION,
        "uptime_s": 0,
        "leech_task_active": False,
        "queue_size": 0,
    }
    try:
        payload["uptime_s"] = int((datetime.utcnow() - START_TIME).total_seconds())
        from leechbot.utility.variables import BOT, Queue
        payload["leech_task_active"] = bool(getattr(BOT.State, "task_going", False))
        payload["queue_size"] = Queue.size() if hasattr(Queue, "size") else 0
    except Exception:
        pass
    try:
        import reliability
        payload["keepalive"] = reliability.keepalive.stats()
        payload["watchdog"] = reliability.watchdog.stats()
        payload["status"] = "degraded" if reliability.watchdog.disk_pressure else "ok"
    except Exception:
        pass
    return web.json_response(payload)


async def handle_live(request):
    """Cheap liveness endpoint for Render and Docker health checks.

    Unlike /health, this deliberately does not depend on Telegram, MongoDB,
    or the watchdog being ready, so a starting instance can still pass its
    container/Render liveness probe.
    """
    try:
        import reliability
        keepalive = reliability.keepalive.stats()
    except Exception:
        keepalive = {}
    return web.json_response({
        "status": "ok",
        "bot": "AnimeDL",
        "version": config.VERSION,
        "uptime_s": int((datetime.utcnow() - START_TIME).total_seconds()),
        "keepalive": keepalive,
    })


async def handle_ping(request):
    """Fiona-compatible alias for the lightweight liveness endpoint."""
    return await handle_live(request)


async def start_health_server():
    web_app = web.Application()
    web_app.router.add_get("/health", handle_health)
    web_app.router.add_get("/live", handle_live)
    web_app.router.add_get("/ping", handle_ping)
    web_app.router.add_get("/ready", handle_health)

    # Console (dashboard) + v1 API live on the PRIMARY port — the only port
    # Render exposes publicly. console_api mounts:
    #   /            → the console SPA (public/index.html)
    #   /assets/*    → its stylesheet + script
    #   /api/v1/*    → aggregated JSON (status / logs / cancel / probe …)
    # The optional standalone server can be started directly for local
    # debugging.  Production always uses this single primary listener.
    import console_api
    console_api.register_routes(web_app)
    # Mirror WARNING+ logs into the console activity feed (once, globally).
    console_api.install_log_bridge()
    web_app.router.add_get("/probe", handle_health)   # Render HEAD / probes → 200

    runner = web.AppRunner(web_app)
    await runner.setup()
    port = int(os.getenv("KEEP_ALIVE_PORT") or os.getenv("PORT", "8080"))
    host = getattr(config, "KEEP_ALIVE_HOST", "0.0.0.0")
    site = web.TCPSite(runner, host, port)
    await site.start()
    ext = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
    base = ext or f"http://0.0.0.0:{port}"
    logger.warning("🖥️  Console: %s/", base)
    logger.warning("🌐 Health : %s/health", base)
    logger.warning("🔌 API    : %s/api/v1/status", base)
    if not console_api.auth_token():
        logger.warning("🔓 Console is OPEN — set WEB_TOKEN to require a token")
    else:
        logger.warning("🔐 Console is token-protected (WEB_TOKEN set)")


# ---------------------------------------------------------------------------
# Peer resolution (fresh sessions don't have channel peers cached)
# ---------------------------------------------------------------------------
async def _resolve_peer(peer_id, label: str):
    if not peer_id:
        return
    try:
        await app.resolve_peer(peer_id)
        logger.info("✅ %s peer resolved: %s", label, peer_id)
        return
    except Exception:
        pass
    try:
        chat = await app.get_chat(peer_id)
        logger.info("✅ %s peer resolved via get_chat: %s", label, peer_id)
        return
    except Exception:
        pass
    try:
        msg = await app.send_message(peer_id, "🔄 AnimeDL restarted — peer cache refreshed.")
        await msg.delete()
        logger.info("✅ %s peer resolved via test message: %s", label, peer_id)
        return
    except Exception:
        pass
    logger.warning(
        "⚠️ Could not resolve %s (%s). The bot will retry when first used.",
        label, peer_id,
    )


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------
def _log_target():
    """Where lifecycle/alert posts go — one unified chain for the whole bot.

    Users historically only set DUMP_ID (error reports), so announcements
    that looked only at LOG_CHANNEL silently went nowhere. Every notifier
    now resolves the same way: LOG_CHANNEL → DUMP_ID → OWNER_ID.
    Returns (chat_id or None, source_name).
    """
    for name in ("LOG_CHANNEL", "DUMP_ID", "OWNER_ID"):
        raw = getattr(config, name, None)
        if not raw:
            continue
        try:
            cid = int(raw)
        except (TypeError, ValueError):
            continue
        if cid:
            return cid, name
    return None, None


async def _announce(text: str):
    """Post a lifecycle event (start/stop/restart) to the log target. Non-fatal."""
    target, source = _log_target()
    if target is None:
        logger.info(
            "📣 Lifecycle post skipped — set LOG_CHANNEL (or DUMP_ID) to see "
            "start/stop posts in Telegram"
        )
        return
    try:
        await asyncio.wait_for(
            app.send_message(target, text, parse_mode=ParseMode.HTML),
            timeout=8,
        )
    except Exception as e:
        logger.debug("lifecycle announce failed (%s): %s", source, e)


async def run():
    await start_health_server()
    await app.start()

    # Unified bot-command menu (anime + leech)
    from animedl.telegram.utils import set_bot_commands
    await set_bot_commands(app)

    # Hot-path DB indexes (idempotent, non-fatal) — keeps ban/fsub/favourite
    # lookups off collection scans as the user base grows.
    try:
        from animedl.core.database import db
        await db.ensure_indexes()
    except Exception as e:
        logger.debug("index setup skipped: %s", e)

    # The admin /adult command persists its master switch in Mongo.  Restore
    # it before any catalog route is used so a restart cannot silently change
    # the effective global policy back to the environment default.
    try:
        from animedl.core.database import db
        config.ALLOW_ADULT = config.as_bool(await db.get_user_setting(
            0, "allow_adult", config.ALLOW_ADULT))
    except Exception as e:
        # Do not let an unreadable persisted policy re-enable 18+ sources.
        config.ALLOW_ADULT = False
        logger.warning("adult policy restore failed; adult sources disabled: %s", e)

    # Restore "restarted" marker (anime core)
    try:
        restart_msg_id = await db.get_user_setting(config.OWNER_ID, "restart_msg_id")
        restart_chat_id = await db.get_user_setting(config.OWNER_ID, "restart_chat_id")
        if restart_msg_id and restart_chat_id:
            try:
                from wzgram.enums import ParseMode
                await app.edit_message_text(
                    chat_id=restart_chat_id,
                    message_id=restart_msg_id,
                    text="<b>✅ ʙᴏᴛ ʀᴇꜱᴛᴀʀᴛᴇᴅ ꜱᴜᴄᴄᴇꜱꜱғᴜʟʟʏ!</b>",
                    parse_mode=ParseMode.HTML,
                )
            except Exception as e:
                logger.error("Failed to edit restart message: %s", e)
            await db.set_user_setting(config.OWNER_ID, "restart_msg_id", None)
            await db.set_user_setting(config.OWNER_ID, "restart_chat_id", None)
    except Exception as e:
        logger.error("Error checking restart status: %s", e)

    # Resolve leech peers (dump channel + owner)
    await _resolve_peer(config.DUMP_ID, "dump channel")
    await _resolve_peer(config.OWNER_ID, "owner")

    # Leech engine: Telegram error reporting (logs → dump channel)
    try:
        from leechbot.debug import setup_error_reporting
        await setup_error_reporting(app, config.DUMP_ID, config.OWNER_ID)
    except Exception as e:
        logger.warning("Leech error reporting not installed: %s", e)

    # Leech engine: RSS auto-download poller
    try:
        from leechbot.utility.rss_manager import start_rss_poller
        start_rss_poller()
        logger.info("📰 RSS auto-download poller started")
    except Exception as e:
        logger.warning("RSS poller failed to start: %s", e)

    # The primary health/console server mounts the dashboard, v1 API, WebSocket,
    # and legacy API aliases.  Never open a second listener on Render: its
    # health check and public route both target the port supplied in PORT.
    primary_port = int(os.getenv("KEEP_ALIVE_PORT") or os.getenv("PORT", "8080"))
    logger.info("🌐 Dashboard available on primary port %d/dashboard", primary_port)

    # Ongoing-episode auto-download scheduler (anime core)
    from animedl.telegram.ongoing import ongoing_task
    bg_tasks = [asyncio.create_task(ongoing_task(app))]
    logger.info("📺 Ongoing-episode auto-download scheduler started")

    # Reliability layer: keep-alive pinger + watchdog
    import reliability
    reliability.start(app)

    # Console: record the boot event so the dashboard activity feed starts
    # with something meaningful instead of an empty list.
    try:
        import console_api
        console_api.add_activity(f"Bot online — v{config.VERSION}", "ok")
        console_api.add_activity("Keep-alive pinger + watchdog started", "info")
        _public = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
        if _public:
            console_api.add_activity(f"Console reachable at {_public}/", "acc")
    except Exception:
        pass

    _fw = shared.framework_info()
    logger.info("🚀 AnimeDL v%s fully started — %s %s",
                config.VERSION, _fw["name"], _fw["version"])
    _lt, _lsrc = _log_target()
    if _lt is None:
        logger.info("📣 No LOG_CHANNEL / DUMP_ID set — start/stop posts disabled")
    else:
        logger.info("📣 Lifecycle posts (start/stop/errors) → %s (via %s)", _lt, _lsrc)

    # Lifecycle → Telegram log channel (visible on the phone, not just Render)
    _dash = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
    await _announce(
        f"<blockquote>🟢 <b>ʙᴏᴛ ᴏɴʟɪɴᴇ</b> — ᴠ{config.VERSION}</blockquote>\n"
        f"<blockquote>⏱ ᴜᴘᴛɪᴍᴇ ᴄʟᴏᴄᴋ ꜱᴛᴀʀᴛᴇᴅ · 💓 ᴋᴇᴇᴘ-ᴀʟɪᴠᴇ ᴀᴄᴛɪᴠᴇ</blockquote>"
        + (f"\n<blockquote>📊 <a href=\"{_dash}/dashboard\">ᴅᴀꜱʜʙᴏᴀʀᴅ</a></blockquote>" if _dash else "")
    )
    import wzgram
    await wzgram.idle()

    # Graceful shutdown — block new leech tasks before stopping the client
    try:
        from leechbot.utility.variables import BOT
        BOT.State.shutting_down = True
        from leechbot.utility.rss_manager import stop_rss_poller
        stop_rss_poller()
        try:
            from leechbot.web.server import stop_web_server
            await stop_web_server()
        except Exception:
            pass
        for _t in bg_tasks:
            _t.cancel()
        if bg_tasks:
            await asyncio.gather(*bg_tasks, return_exceptions=True)
        import reliability
        await reliability.stop_all()
    except Exception:
        pass
    _up = int((datetime.utcnow() - START_TIME).total_seconds()) // 60
    logger.warning("🛑 Stop signal received (uptime %dm) — draining…", _up)
    try:
        import console_api
        console_api.add_activity(f"Shutdown requested — uptime {_up}m", "warn")
    except Exception:
        pass
    await _announce(
        f"<blockquote>🛑 <b>ʙᴏᴛ ꜱᴛᴏᴘᴘᴇᴅ</b> — ᴠ{config.VERSION}</blockquote>\n"
        f"<blockquote>⏱ ᴜᴘᴛɪᴍᴇ: {_up}ᴍ · ʀᴇꜱᴛᴀʀᴛɪɴɢ/ꜱʟᴇᴇᴘɪɴɢ…</blockquote>"
    )
    await app.stop()


def main():
    import os as _os
    import time as _time
    _t0 = _time.time()
    logger.warning(
        "🟢 START AnimeDL ULTRA v%s — pid=%s port=%s work=%s",
        config.VERSION, _os.getpid(), _os.environ.get("PORT", "8080"),
        str(config.WORK_PATH),
    )
    loop = asyncio.get_event_loop()
    try:
        loop.run_until_complete(run())
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        _mins = int((_time.time() - _t0) // 60)
        logger.warning(
            "🛑 STOP AnimeDL v%s — uptime %dm%s — bye 👋",
            config.VERSION, _mins,
            " (stop signal)" if _mins >= 0 else "",
        )
        loop.close()


if __name__ == "__main__":
    main()
