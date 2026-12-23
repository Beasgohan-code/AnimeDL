import logging
import os

from wzgram import Client, filters

import config
import uikit
from animedl import ui
from animedl.core.database import db
from animedl.telegram.rich_cards import (
    help_card, show_card, start_card, start_keyboard,
)

logger = logging.getLogger(__name__)


def _framework_label() -> str:
    """Live framework string for the About panel (e.g. "WZGram 3.1.8")."""
    try:
        import shared
        info = shared.framework_info()
        return f"{info['name']} {info['version']}"
    except Exception:
        return "WZGram"


def _console_url() -> str:
    """Public URL of the web console, when the deployment has one."""
    raw = (os.getenv("WEB_URL")
           or os.getenv("RENDER_EXTERNAL_URL")
           or "").strip().rstrip("/")
    if not raw:
        return ""
    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw
    return raw


# ─────────────────────────────────────────────
#  Start / About / Help  (navigation callbacks)
# ─────────────────────────────────────────────

@Client.on_callback_query(filters.regex("^start$"))
async def cb_start(client: Client, callback_query):
    is_admin = await db.is_admin(callback_query.from_user.id)
    markup = start_keyboard(
        callback_query.from_user.id,
        is_admin=is_admin,
        console_url=_console_url(),
    )
    await show_card(client, callback_query, start_card(callback_query.from_user), markup)
    try:
        await callback_query.answer()
    except Exception:
        pass


@Client.on_callback_query(filters.regex("^adl_about$"))
async def cb_about(client: Client, callback_query):
    """About panel — rich layout with a graceful classic fallback."""
    console = _console_url()
    body = (
        uikit.heading("✦ About AnimeDL", level=3)
        + uikit.note(
            "One bot · two engines — a full anime downloader and a "
            "universal file leecher, running in a single process."
        )
        + uikit.kv([
            ("🎬 Anime sources", uikit.code("133")),
            ("🗂️ Individual adapters", uikit.code("127")),
            ("📥 Leech hosts", uikit.code("2000+")),
            ("⚙️ Database", uikit.code("MongoDB")),
            ("🧩 Framework", uikit.code(_framework_label())),
            ("🎞️ Engine", uikit.code("Aria2c · yt-dlp · ffmpeg")),
            ("🛡️ Reliability", uikit.code("keep-alive + watchdog")),
        ])
        + uikit.details("🔗 Links", uikit.kv([
            ("GitHub", f'<a href="{config.BOT_REPO}">repo</a>'),
            ("Console", f'<a href="{console}">open</a>' if console else "not configured"),
        ]))
        + uikit.footer()
    )
    markup = ui.kb([
        ui.btn("Back", "start", icon="⬅️"),
        ui.btn("Close", "adl_close", icon="❌", color="danger"),
    ])
    await show_card(client, callback_query, body, markup)
    try:
        await callback_query.answer()
    except Exception:
        pass


@Client.on_callback_query(filters.regex("^help$"))
async def cb_help(client: Client, callback_query):
    markup = ui.kb([
        ui.btn("Back", "start", icon="⬅️"),
        ui.btn("Close", "adl_close", icon="❌", color="danger"),
    ])
    await show_card(client, callback_query, help_card(callback_query.from_user), markup)
    try:
        await callback_query.answer()
    except Exception:
        pass


# ─────────────────────────────────────────────
#  Cancel / close
# ─────────────────────────────────────────────

@Client.on_callback_query(filters.regex("^(adl_cancel|adl_close)$"))
async def on_cancel_or_close(client, callback_query):
    try:
        await callback_query.message.delete()
    except Exception:
        pass
    try:
        await callback_query.message.reply_to_message.delete()
    except Exception:
        pass
