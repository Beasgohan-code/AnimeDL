import logging
import os

from wzgram import Client, filters

import config
import uikit
from animedl import ui
from animedl.core.database import db
from animedl.telegram.rich_cards import (
    help_keyboard, help_pages, show_card, start_card, start_keyboard,
)

logger = logging.getLogger(__name__)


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
            "One bot · anime downloads and universal file tools, "
            "running together with live progress and safe retries."
        )
        + uikit.kv([
            ("🎬 Anime sources", uikit.code("163")),
            ("🗂️ Individual adapters", uikit.code("157")),
            ("📥 Leech hosts", uikit.code("2000+")),
            ("⚙️ Storage", uikit.code("Database")),
            ("📥 Downloads", uikit.code("Anime, videos, galleries & files")),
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


@Client.on_callback_query(filters.regex("^anylink_info$"))
async def cb_anylink(client: Client, callback_query):
    """Explain the any-link DM download feature."""
    body = (
        uikit.heading("📥 Download any link", level=3)
        + uikit.note(
            "Send or paste any public link in this chat. Magic prepares it "
            "and the file comes back here in your DM."
        )
        + uikit.kv([
            ("🎬 Video pages", uikit.code("YouTube, TikTok, X, Vimeo, Reddit")),
            ("📡 Streams", uikit.code("HLS .m3u8 and DASH .mpd")),
            ("📁 Files", uikit.code("direct links, ZIP, APK, PDF, images")),
            ("🗂️ Clouds", uikit.code("Drive, Mega, GoFile, Pixeldrain, Mediafire")),
            ("🧲 Torrents", uikit.code("magnet links")),
            ("📸 Galleries", uikit.code("image posts and albums")),
            ("⚡ Commands", uikit.code("/dl <link> or /tupload <link>")),
        ])
        + uikit.note(
            "Pick <b>Regular</b>, <b>Compress</b>, <b>Extract</b> or "
            "<b>Unzip+Zip</b> — the uploaded file is copied to this chat too."
        )
        + uikit.footer("Any link · DM delivery")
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
    pages = help_pages(callback_query.from_user)
    await show_card(
        client, callback_query, pages[0], help_keyboard(0, len(pages)),
    )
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
