# AnimeDL — leech module. Based on LeechBot (MIT License) — see LICENSES/LeechBot-LICENSE.
# =============================================================================
# License   : MIT License
# =============================================================================

"""
All /command handlers for the bot.
"""

import logging
import os
import html
import signal
import sys
from datetime import datetime
from wzgram import filters, types
from wzgram.types import InlineKeyboardButton, InlineKeyboardMarkup
from leechbot import app, OWNER, LOG_FILE
from leechbot.utility.variables import BOT, BotStats, BotTimes, Transfer, Messages, Queue, Paths
from leechbot.utility.task_manager import task_starter
from leechbot.utility.helper import (
    send_settings, message_deleter, format_stats, sysINFO, getTime, sizeUnit,
)
from leechbot.utility.handler import cancelTask
from leechbot.aliases import (
    set_alias, remove_alias, get_aliases, AliasPersistenceError,
)
import config
import uikit

logger = logging.getLogger(__name__)


def _usage(title: str, usage: str, example: str = "") -> str:
    """Usage card shared by the option commands."""
    rows = [("Usage", uikit.code(usage))]
    if example:
        rows.append(("Example", uikit.code(example)))
    return uikit.panel(title, uikit.kv(rows), level=3)


def _done(title: str, body: str) -> str:
    return uikit.panel(title, uikit.note(body), level=3)


# =============================================================================
# /setname
# =============================================================================
@app.on_message(filters.command("setname") & filters.private)
async def setname_command(client, message):
    if len(message.command) < 2:
        msg = await uikit.reply(message, _usage(
            "📝 Set Filename", "/setname <filename>", "/setname movie.mp4"), client=client)
    else:
        BOT.Options.file_name = " ".join(message.command[1:])
        msg = await uikit.reply(message, _done(
            "📝 Filename Saved",
            f"Next upload will be named {uikit.code(BOT.Options.file_name)}."), client=client)
    await message_deleter(message, msg)

# =============================================================================
# /formats <url>
# =============================================================================
@app.on_message(filters.command("formats") & filters.private)
async def formats_command(client, message):
    from leechbot.downloader.ytdl import list_formats

    if message.chat.id != OWNER:
        return

    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        msg = await uikit.reply(message, _usage(
            "🎞 Formats", "/formats <url>",
            "/formats https://youtube.com/watch?v=..."), client=client)
        await message_deleter(message, msg)
        return

    url = parts[1].strip()
    status = await uikit.reply(message, uikit.panel(
        "🎞 Formats", uikit.note("🔍 Fetching available formats…"), level=3), client=client)
    try:
        text = await list_formats(url)
        await status.edit_text(text, link_preview_options=types.LinkPreviewOptions(is_disabled=True))
    except Exception as e:
        logger.exception("formats_command failed")
        await uikit.edit(status, uikit.error_panel("Could not list formats for this link.", e),
                         client=client)
    await message_deleter(message, status)

# =============================================================================
# /preview <url>
# =============================================================================
@app.on_message(filters.command("preview") & filters.private)
async def preview_command(client, message):
    from leechbot.downloader.gallery import list_gallery_content

    if message.chat.id != OWNER:
        return

    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        msg = await uikit.reply(message, _usage(
            "🖼 Gallery Preview", "/preview <gallery_url>",
            "/preview https://imgur.com/a/abc123"), client=client)
        await message_deleter(message, msg)
        return

    url = parts[1].strip()
    status = await uikit.reply(message, uikit.panel(
        "🖼 Gallery Preview", uikit.note("🔍 Inspecting gallery…"), level=3), client=client)
    try:
        text = await list_gallery_content(url)
        await status.edit_text(text, link_preview_options=types.LinkPreviewOptions(is_disabled=True))
    except Exception as e:
        logger.exception("preview_command failed")
        await uikit.edit(status, uikit.error_panel("Could not preview this gallery.", e),
                         client=client)
    await message_deleter(message, status)

# =============================================================================
# /zipaswd  (the password is never echoed back into the chat)
# =============================================================================
@app.on_message(filters.command("zipaswd") & filters.private)
async def zipaswd_command(client, message):
    if len(message.command) != 2:
        msg = await uikit.reply(message, _usage(
            "🔐 Zip Password", "/zipaswd <password>", "/zipaswd mypassword123"), client=client)
    else:
        BOT.Options.zip_pswd = message.command[1]
        msg = await uikit.reply(message, _done(
            "🔐 Zip Password Saved",
            "New archives will be protected. The password is not shown here."), client=client)
    await message_deleter(message, msg)

# =============================================================================
# /unzipaswd
# =============================================================================
@app.on_message(filters.command("unzipaswd") & filters.private)
async def unzipaswd_command(client, message):
    if len(message.command) != 2:
        msg = await uikit.reply(message, _usage(
            "🔓 Extract Password", "/unzipaswd <password>", "/unzipaswd mypassword123"),
            client=client)
    else:
        BOT.Options.unzip_pswd = message.command[1]
        msg = await uikit.reply(message, _done(
            "🔓 Extract Password Saved",
            "Protected archives will be opened with it. The password is not shown here."),
            client=client)
    await message_deleter(message, msg)

# =============================================================================
# /alias <name> <target>
# =============================================================================
@app.on_message(filters.command("alias") & filters.private)
async def alias_command(client, message):
    if message.chat.id != OWNER:
        return

    if len(message.command) < 3:
        msg = await uikit.reply(message, uikit.panel(
            "🔀 Command Alias",
            uikit.kv([("Usage", uikit.code("/alias <name> <target>"))]),
            uikit.note("Example: <code>/alias dl tupload</code> — then <code>/dl</code> "
                       "behaves like <code>/tupload</code>."),
            level=3), client=client)
        await message_deleter(message, msg)
        return

    name = message.command[1]
    target = message.command[2]
    try:
        applied = set_alias(name, target)
    except AliasPersistenceError as exc:
        # Do not claim success for an alias that will vanish on restart.
        msg = await uikit.reply(message, uikit.error_panel(
            "The alias was not saved.", exc,
            hint="It would not survive a restart. Check that the working directory is writable."),
            client=client)
        await message_deleter(message, msg)
        return
    if applied:
        msg = await uikit.reply(message, uikit.panel(
            "✅ Alias Saved",
            uikit.kv([("Shortcut", uikit.code(f"/{name}")),
                      ("Runs", uikit.code(f"/{target}"))]),
            level=3), client=client)
    else:
        msg = await uikit.reply(message, uikit.panel(
            "⚠️ Invalid Alias",
            uikit.note("The name and target cannot be empty or the same."), level=3),
            client=client)
    await message_deleter(message, msg)

# =============================================================================
# /aliases
# =============================================================================
@app.on_message(filters.command("aliases") & filters.private)
async def aliases_command(client, message):
    if message.chat.id != OWNER:
        return

    aliases = get_aliases()
    if not aliases:
        msg = await uikit.reply(message, uikit.panel(
            "🔀 Command Aliases", uikit.note("No aliases set yet. Create one with /alias."),
            level=3), client=client)
        await message_deleter(message, msg)
        return

    rows = [(uikit.code(f"/{name}"), uikit.code(f"/{target}"))
            for name, target in aliases.items()]
    msg = await uikit.reply(message, uikit.panel(
        "🔀 Command Aliases", uikit.kv(rows), level=3), client=client)
    await message_deleter(message, msg)

# =============================================================================
# /unalias <name>
# =============================================================================
@app.on_message(filters.command("unalias") & filters.private)
async def unalias_command(client, message):
    if message.chat.id != OWNER:
        return

    if len(message.command) < 2:
        msg = await uikit.reply(message, _usage("🔀 Remove Alias", "/unalias <name>"),
                                client=client)
        await message_deleter(message, msg)
        return

    name = message.command[1]
    try:
        removed = remove_alias(name)
    except AliasPersistenceError as exc:
        msg = await uikit.reply(message, uikit.error_panel(
            "The alias was not removed.", exc,
            hint="It is still active because the change could not be written to disk."),
            client=client)
        await message_deleter(message, msg)
        return
    if removed:
        msg = await uikit.reply(message, _done(
            "✅ Alias Removed", f"{uikit.code('/' + name)} no longer works."), client=client)
    else:
        msg = await uikit.reply(message, _done(
            "ℹ️ Not Found", f"There is no alias named {uikit.code('/' + name)}."), client=client)
    await message_deleter(message, msg)
