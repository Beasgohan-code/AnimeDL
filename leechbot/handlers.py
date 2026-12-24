# AnimeDL — leech module. Based on LeechBot (MIT License) — see LICENSES/LeechBot-LICENSE.
# =============================================================================
# License   : MIT License
# =============================================================================

"""
Message handlers for replies, URLs, photos, and text input.
"""

import logging
from wzgram import filters, types

from leechbot import app, OWNER
from leechbot.utility.variables import BOT, Paths, MSG, BotTimes, BotStats
from leechbot.utility.helper import (
    isLink, setThumbnail, message_deleter, send_settings, extract_links,
)
from shared import anime_admin_pending

logger = logging.getLogger(__name__)


# =============================================================================
# Queue helpers
# =============================================================================
# A queued link must keep the mode that was active when the user sent it
# (/leech, /mirror, ...). Reading BOT.Mode later would pick up whatever the
# *next* user selected, so the mode is snapshotted into the queue item.
DEFAULT_MODES = {"leech", "mirror", "dir-leech", "ytdl", "mega", "gdrive", "torrent"}


def _queued_mode() -> str:
    mode = getattr(BOT.Mode, "mode", "") or ""
    return mode if mode in DEFAULT_MODES else "leech"


def _queued_type() -> str:
    return getattr(BOT.Mode, "type", "") or "normal"


# =============================================================================
# Reply Handlers (prefix/suffix)
# =============================================================================
def _leech_reply_pending(_, __, m) -> bool:
    """Only claim replies while the leech module expects prefix/suffix input.
    In the merged bot this avoids swallowing other handlers' reply flows."""
    return bool(getattr(BOT.State, "prefix", False) or getattr(BOT.State, "suffix", False))


@app.on_message(filters.reply & filters.create(_leech_reply_pending))
async def handle_reply(client, message):
    """Handle reply messages for setting prefix/suffix."""
    from leechbot.utility.preferences import snapshot as preference_snapshot, persist_global_changes
    before_preferences = preference_snapshot()
    text = message.text or message.caption
    if not text:
        return  # Ignore non-text replies (photos, stickers, etc.)

    if BOT.State.prefix:
        BOT.Setting.prefix = text
        BOT.State.prefix = False
        await send_settings(client, message, message.reply_to_message_id, False)
        await message.delete()
    elif BOT.State.suffix:
        BOT.Setting.suffix = text
        BOT.State.suffix = False
        await send_settings(client, message, message.reply_to_message_id, False)
        await message.delete()
    await persist_global_changes(before_preferences)


# =============================================================================
# Link Handler
# =============================================================================
# URLs served by the anime core (search / episode listing) — not leechable links
ANIME_URL_PATTERNS = ("hianime", "aniwatchtv", "animetsu.", "animedl")

def _leech_link_ok(_, __, m) -> bool:
    """Claim a URL message only if it belongs to the leech module:
    not an anime-site link, no anime-admin prompt pending, and no leech
    text-input flow active."""
    text = (m.text or m.caption or "").strip()
    if not text:
        return False
    if any(h in text.lower() for h in ANIME_URL_PATTERNS):
        return False
    if m.from_user and anime_admin_pending(m.from_user.id):
        return False
    st = BOT.State
    if getattr(st, "prefix", False) or getattr(st, "suffix", False):
        return False
    if any(getattr(st, flag, False) for flag in (
        "setting_autodelete_delay", "set_ss_watermark", "metadata_title",
        "metadata_author", "metadata_caption",
    )):
        return False
    return True


@app.on_message(filters.create(isLink) & filters.create(_leech_link_ok) & ~filters.photo)
async def handle_url(client, message):
    """
    Handle URL messages for download processing.
    Parses options like custom name, zip password, and unzip password.
    """
    from wzgram.types import InlineKeyboardButton, InlineKeyboardMarkup

    # Disk-pressure guard — the watchdog refuses tasks when space is critical
    try:
        import reliability
        if reliability.watchdog.disk_pressure:
            msg = await message.reply_text(
                "<b>💽 Disk space critically low — task refused.</b>\n"
                "Old downloads are being cleaned up. Please try again in a few minutes.",
            )
            try:
                await message.delete()
            except Exception:
                pass
            return
    except ImportError:
        pass

    # Reset options
    BOT.Options.custom_name = ""
    BOT.Options.zip_pswd = ""
    BOT.Options.unzip_pswd = ""

    if hasattr(BOT, '_src_request_msg') and BOT._src_request_msg:
        try:
            await BOT._src_request_msg.delete()
        except Exception:
            pass

    _dm_chat = (
        getattr(getattr(message, "chat", None), "id", None)
        if getattr(getattr(message, "chat", None), "id", None)
        == getattr(getattr(message, "from_user", None), "id", None)
        else None
    )
    BOT.State.request_dm = _dm_chat

    if not BOT.State.task_going and BOT.State.started:
        BOT.State.request_user_id = getattr(getattr(message, "from_user", None), "id", None) or OWNER
        temp_source = message.text.splitlines()

        # Parse options from message
        for _ in range(3):
            if not temp_source:
                break
            if temp_source[-1][0] == "[":
                BOT.Options.custom_name = temp_source[-1][1:-1]
                temp_source.pop()
            elif temp_source[-1][0] == "{":
                BOT.Options.zip_pswd = temp_source[-1][1:-1]
                temp_source.pop()
            elif temp_source[-1][0] == "(":
                BOT.Options.unzip_pswd = temp_source[-1][1:-1]
                temp_source.pop()
            else:
                break

        # Extract all URLs (and magnets) from the remaining text. Handles
        # forwarded messages where multiple links may share a line, and
        # deduplicates while preserving first-seen order.
        BOT.SOURCE = extract_links("\n".join(temp_source))

        # Gallery mode: skip type selection, go straight to download
        if BOT.Mode.gallery:
            from datetime import datetime
            from asyncio import get_running_loop
            from leechbot.utility.task_manager import taskScheduler

            BOT.Mode.type = "normal"

            MSG.status_msg = await app.send_message(
                chat_id=OWNER,
                text="<b>🚀 Initializing Gallery Download...</b>\n\nPlease wait while I prepare your download",
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("🚫 Cancel", callback_data="cancel")]]
                ),
                link_preview_options=types.LinkPreviewOptions(is_disabled=True)
            )

            await message.delete()
            BOT.State.task_going = True
            BOT.State.started = False
            BotTimes.start_time = datetime.now()

            event_loop = get_running_loop()
            BotStats.total_tasks += 1
            BOT.TASK = event_loop.create_task(taskScheduler())
            try:
                await BOT.TASK
            finally:
                # A queued task may already have taken over; see the same
                # guard in callbacks/upload.py.
                if not BOT.State.started:
                    BOT.State.task_going = False
            return

        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("📄 Regular ✨", callback_data="normal")],
            [
                InlineKeyboardButton("🗜️ Compress", callback_data="zip"),
                InlineKeyboardButton("Extract 📂", callback_data="unzip"),
            ],
            [InlineKeyboardButton("🔄 Unzip+Zip ✨", callback_data="undzip")],
        ])

        mode_text = BOT.Mode.mode.capitalize()
        options_text = f"""<b>🎯 Select Upload Type For {mode_text}</b>

📄 <b>Regular</b> — Normal file upload
🗜️ <b>Compress</b> — Zip file upload
📂 <b>Extract</b> — Extract archive before upload
🔄 <b>Unzip+Zip</b> — Extract then compress"""

        await message.reply_text(text=options_text, reply_markup=keyboard)

    elif BOT.State.started:
        # A URL arrived while the bot is waiting for another user's links.
        # Queue it so it actually runs when the current task finishes — the
        # queue previously had no writer at all, so /queue could only ever be
        # empty and the links were silently dropped.
        await message.delete()
        links = extract_links(message.text or "")
        if links:
            from leechbot.utility.variables import Queue
            Queue.add(
                links, mode=_queued_mode(), upload_type=_queued_type(),
                user_id=getattr(getattr(message, "from_user", None), "id", None) or OWNER,
                dm_chat_id=_dm_chat,
            )
            queued = Queue.pending
            msg = await message.reply_text(
                f"<b>📋 Queued</b> — {len(links)} link(s) added.\n"
                f"<blockquote>Position {queued} in the queue. "
                f"They start automatically when the current task finishes.</blockquote>"
            )
        else:
            msg = await message.reply_text("<b>⏳ I'm Already Working! Please Wait...</b>")
        await message_deleter(message, msg)


# =============================================================================
# Photo Handler (Thumbnail)
# =============================================================================
@app.on_message(filters.photo & filters.private)
async def handle_photo(client, message):
    """Handle photo messages to set thumbnail."""
    msg = await message.reply_text("<b>🖼️ Processing Thumbnail...</b>")
    success = await setThumbnail(message)
    if success:
        await msg.edit_text("<b>✅ Thumbnail Set Successfully</b>")
        await message.delete()
    else:
        await msg.edit_text("<b>❎ Failed To Set Thumbnail</b>")
    await message_deleter(message, msg)


# =============================================================================
# Document Handler (Cookies.txt upload)
# =============================================================================
@app.on_message(filters.document & filters.private)
async def handle_document(client, message):
    """Handle document uploads — auto-detect cookies.txt for yt-dlp."""
    if message.chat.id != OWNER:
        return

    file_name = message.document.file_name or ""
    if file_name.lower() == "cookies.txt":
        msg = await message.reply_text("<b>🍪 Downloading cookies file...</b>")
        try:
            await message.download(file_name=Paths.COOKIE_FILE)
            await msg.edit_text(
                "<b>✅ Cookies file saved!</b>\n\n"
                "YouTube downloads should now work.\n"
                "Use <code>/cookies</code> to verify status."
            )
            logger.info("Cookies file uploaded and saved to %s", Paths.COOKIE_FILE)
        except Exception as e:
            await msg.edit_text(f"<b>❌ Failed to save cookies:</b> <code>{e}</code>")
            logger.error("Cookie file save error: %s", e)
        await message_deleter(message, msg)


# =============================================================================
# Text Input Handler (Auto-Delete Delay)
# =============================================================================
# Every input prompt this module can arm. A pending prompt must never outlive
# the moment the user walks away from it.
PROMPT_FLAGS = (
    "setting_autodelete_delay", "set_ss_watermark", "prefix", "suffix",
    "metadata_title", "metadata_author", "metadata_caption",
)

# Any of these means "I am not answering that question any more".
_COMMANDS = [
    "start", "tupload", "gdupload", "drupload", "ytupload", "glupload",
    "settings", "help", "setname", "zipaswd", "unzipaswd",
    "stats", "cancel", "cancel_all", "queue", "format", "formats", "preview",
    "speed", "broadcast", "admin", "cookies", "setcookies",
    "clearcookies", "update",
]


def clear_prompts() -> list:
    """Disarm every waiting input prompt; return the names that were armed.

    The prompt flags were one-way: the text handler set them and only a
    *successful* answer cleared them. A user who changed their mind and sent
    /help (or any other command) left the prompt armed forever, and the next
    plain message — an anime search, a link title — was then swallowed as an
    answer: "Invalid number. Please try again." for the auto-delete delay.
    """
    cleared = []
    for flag in PROMPT_FLAGS:
        if getattr(BOT.State, flag, False):
            setattr(BOT.State, flag, False)
            cleared.append(flag)
    return cleared


def _leech_text_pending(_, __, m) -> bool:
    """Only claim free text while a leech settings flow expects input.
    Prefix/suffix use the reply handler above and must not be claimed here."""
    text_flags = (
        "setting_autodelete_delay", "set_ss_watermark", "metadata_title",
        "metadata_author", "metadata_caption",
    )
    return any(getattr(BOT.State, flag, False) for flag in text_flags)


@app.on_message(filters.command(_COMMANDS) & filters.private & filters.create(
    lambda _, __, m: bool(clear_prompts())))
async def _abort_pending_prompt(client, message):
    """A command always cancels a pending prompt.

    Registered only while a prompt is actually armed, so it never interferes
    with the command handlers, and it does not reply — the command the user
    sent answers them. The disarm happens inside the filter, so it applies even
    though this coroutine carries no work of its own.
    """


@app.on_message(filters.text & filters.private & ~filters.command(_COMMANDS) & filters.create(_leech_text_pending))
async def handle_text_input(client, message):
    """Handle text inputs for settings flow."""
    from leechbot.utility.preferences import snapshot as preference_snapshot, persist_global_changes
    before_preferences = preference_snapshot()

    # Metadata fields use the same bounded, private text-input flow as the
    # existing settings prompts.  Keeping this here avoids a second handler
    # competing with anime search for ordinary messages.
    from media_utils import clean_display_metadata
    for field in ("title", "author", "caption"):
        flag = f"metadata_{field}"
        if not getattr(BOT.State, flag, False):
            continue
        raw = (message.text or "").strip()
        value = "" if raw.lower() in ("cancel", "/cancel") else clean_display_metadata(raw, 500)
        setattr(BOT.Setting, flag, value)
        setattr(BOT.Options, flag, value)
        BOT.Setting.media_options_enabled = True
        setattr(BOT.State, flag, False)
        await message.reply_text(
            f"<b>✅ Metadata {field} saved.</b>\n"
            + ("<i>Empty values use the automatic filename or no value.</i>" if not value else "")
        )
        await message.delete()
        await persist_global_changes(before_preferences)
        return

    # Auto-delete delay
    if getattr(BOT.State, "setting_autodelete_delay", False):
        try:
            delay = int(message.text.strip())
            if 5 <= delay <= 300:
                BOT.Setting.auto_delete_delay = delay
                BOT.State.setting_autodelete_delay = False
                await message.reply_text(f"<b>✅ Auto-delete delay set to {delay} seconds.</b>")
                await message.delete()
            else:
                await message.reply_text("<b>⚠️ Please enter a number between 5 and 300.</b>")
                await message.delete()
        except ValueError:
            await message.reply_text("<b>⚠️ Invalid number. Please try again.</b>")
            await message.delete()

    # Screenshot watermark text
    if getattr(BOT.State, "set_ss_watermark", False):
        text = message.text.strip()
        if text == "/cancel":
            BOT.Setting.screenshot_watermark = ""
            BOT.State.set_ss_watermark = False
            await message.reply_text("<b>✅ Watermark cleared.</b>")
        else:
            BOT.Setting.screenshot_watermark = text
            BOT.State.set_ss_watermark = False
            await message.reply_text(f"<b>✅ Watermark set to:</b> <code>{text}</code>")
        await message.delete()
    await persist_global_changes(before_preferences)
