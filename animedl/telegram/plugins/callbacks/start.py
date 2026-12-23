from wzgram import Client, filters
from wzgram.types import InlineKeyboardMarkup, InputMediaPhoto
from animedl.button import Button as InlineKeyboardButton
from wzgram.enums import ButtonStyle, ParseMode
from config import *
import config
from Script import Dead
import logging
import os
import uikit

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
    """Public URL of the web console, when the deployment has one.

    Render exposes RENDER_EXTERNAL_URL automatically; other hosts can set
    WEB_URL. The button is simply omitted when neither is configured.
    """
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

from animedl.core.database import db

@Client.on_callback_query(filters.regex("^start$"))
async def cb_start(client: Client, callback_query):
    buttons = []
    is_admin = await db.is_admin(callback_query.from_user.id)
    if is_admin or callback_query.from_user.id == OWNER_ID:
        buttons.append([
            InlineKeyboardButton("⚙️ ᴀᴅᴍɪɴ ᴘᴀɴᴇʟ", callback_data="admin_panel", style=ButtonStyle.PRIMARY),
            InlineKeyboardButton("🔄 ᴏɴɢᴏɪɴɢ", callback_data="toggle_ongoing", style=ButtonStyle.PRIMARY)
        ])

    if is_admin or callback_query.from_user.id == OWNER_ID:
        buttons.append([
            InlineKeyboardButton("❤ ғᴀᴠᴏʀɪᴛᴇꜱ", callback_data="favorites", style=ButtonStyle.SUCCESS)
        ])

    buttons.append([
        InlineKeyboardButton("✦ ᴀʙᴏᴜᴛ", callback_data="adl_about", style=ButtonStyle.DEFAULT),
        InlineKeyboardButton("ʜᴇʟᴘ ✦",  callback_data="help", style=ButtonStyle.PRIMARY)
    ])

    console_url = _console_url()
    if console_url:
        buttons.append([InlineKeyboardButton("📊 ᴡᴇʙ ᴄᴏɴsᴏʟᴇ", url=console_url, style=ButtonStyle.PRIMARY)])

    inline_buttons = InlineKeyboardMarkup(buttons)
    try:
        await callback_query.edit_message_media(
            InputMediaPhoto(
                START_PIC,
                Dead.START_MSG.format(
                    first    = callback_query.from_user.first_name,
                    last     = callback_query.from_user.last_name or "",
                    username = f"@{callback_query.from_user.username}" if callback_query.from_user.username else "ɴᴏɴᴇ",
                    mention  = callback_query.from_user.mention,
                    id       = callback_query.from_user.id
                )
            ),
            reply_markup=inline_buttons
        )
    except Exception as e:
        logger.error(f"ᴇʀʀᴏʀ ꜱᴇɴᴅɪɴɢ ꜱᴛᴀʀᴛ ᴘʜᴏᴛᴏ: {e}")
        await callback_query.edit_message_text(
            Dead.START_MSG.format(
                first    = callback_query.from_user.first_name,
                last     = callback_query.from_user.last_name or "",
                username = f"@{callback_query.from_user.username}" if callback_query.from_user.username else "ɴᴏɴᴇ",
                mention  = callback_query.from_user.mention,
                id       = callback_query.from_user.id
            ),
            reply_markup=inline_buttons,
            parse_mode=ParseMode.HTML
        )


@Client.on_callback_query(filters.regex("^adl_about$"))
async def cb_about(client: Client, callback_query):
    """About panel — rich layout with a graceful classic fallback."""
    console = _console_url()
    body = (
        uikit.heading("✦ ᴀʙᴏᴜᴛ ᴀɴɪᴍᴇᴅʟ", level=3)
        + uikit.note(
            "ᴏɴᴇ ʙᴏᴛ · ᴛᴡᴏ ᴇɴɢɪɴᴇs — ᴀ ꜰᴜʟʟ ᴀɴɪᴍᴇ ᴅᴏᴡɴʟᴏᴀᴅᴇʀ ᴀɴᴅ ᴀ "
            "ᴜɴɪᴠᴇʀsᴀʟ ꜰɪʟᴇ ʟᴇᴇᴄʜᴇʀ, ʀᴜɴɴɪɴɢ ɪɴ ᴀ sɪɴɢʟᴇ ᴘʀᴏᴄᴇss.")
        + uikit.kv([
            ("🎬 Anime sources", uikit.code("133")),
            ("🗂️ Individual adapters", uikit.code("127")),
            ("📥 Leech hosts", uikit.code("2000+")),
            ("⚙️ Database", uikit.code("MongoDB")),
            ("🧩 Framework", uikit.code(_framework_label())),
            ("🎞️ Engine", uikit.code("Aria2c · yt-dlp · ffmpeg")),
            ("🛡️ Reliability", uikit.code("keep-alive + watchdog")),
        ])
        + uikit.details("🔗 ʟɪɴᴋs", uikit.kv([
            ("GitHub", f'<a href="{config.BOT_REPO}">repo</a>'),
            ("Console", f'<a href="{console}">open</a>' if console else "not configured"),
        ]))
        + uikit.footer()
    )
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("⬅️ ʙᴀᴄᴋ", callback_data="start"),
        InlineKeyboardButton("❌ ᴄʟᴏꜱᴇ", callback_data="adl_close"),
    ]])
    try:
        await uikit.edit(callback_query.message, body, client=client,
                         reply_markup=keyboard)
    except Exception:
        # classic fallback
        await callback_query.edit_message_text(
            Dead.ABOUT_TXT, reply_markup=keyboard, parse_mode=ParseMode.HTML)


@Client.on_callback_query(filters.regex("^help$"))
async def cb_help(client: Client, callback_query):
    await callback_query.edit_message_media(
        InputMediaPhoto(
            "https://envs.sh/Wdj.jpg",
            Dead.HELP_TXT.format(
                first    = callback_query.from_user.first_name,
                last     = callback_query.from_user.last_name or "",
                username = f"@{callback_query.from_user.username}" if callback_query.from_user.username else "ɴᴏɴᴇ",
                mention  = callback_query.from_user.mention,
                id       = callback_query.from_user.id
            )
        ),
        reply_markup=InlineKeyboardMarkup([
            [
                InlineKeyboardButton("⬅️ ʙᴀᴄᴋ",  callback_data="start"),
                InlineKeyboardButton("❌ ᴄʟᴏꜱᴇ", callback_data="adl_close")
            ]
        ])
    )

# ─────────────────────────────────────────────
#  Cancel / close
# ─────────────────────────────────────────────

@Client.on_callback_query(filters.regex("^(adl_cancel|adl_close)$"))
async def on_cancel_or_close(client, callback_query):
    try:
        await callback_query.message.delete()
    except:
        pass
    try:
        await callback_query.message.reply_to_message.delete()
    except:
        pass
