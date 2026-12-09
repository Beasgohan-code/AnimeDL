# AnimeDL — leech module. Based on LeechBot (MIT License) — see LICENSES/LeechBot-LICENSE.
# =============================================================================
# License   : MIT License
# =============================================================================

"""
Owner-only commands for managing RSS auto-download feeds.
"""

import logging

from pyrogram import filters, types

from leechbot import app, OWNER
from leechbot.utility.helper import message_deleter
from leechbot.utility.rss_manager import (
    add_feed, remove_feed, list_feeds, check_feeds_once, PersistenceError,
)

logger = logging.getLogger(__name__)


def _rss_usage() -> str:
    """One source of truth for the /rss_add syntax.

    The help menu used to advertise `/rss_add <url> <chat_id>`; the second
    argument is the download *command*, so following it stored `-100123...` as
    a mode, was silently coerced to plain leech, and never dispatched usefully.
    """
    from leechbot.utility.rss_manager import FEED_COMMANDS

    options = "\n".join(
        f"• <code>{cmd}</code> — {desc}"
        for cmd, desc in sorted(FEED_COMMANDS.items())
        if cmd not in ("tgm", "tg", "dl", "gd", "mirror", "yt", "gal",
                       "gallery", "dir")
    )
    return (
        "<b>📰 Add an RSS feed</b>\n\n"
        "<code>/rss_add &lt;rss_url&gt; &lt;command&gt; [interval_min]</code>\n\n"
        f"{options}\n\n"
        "<b>Interval:</b> optional, default 15 minutes (minimum 5)\n"
        "<b>Example:</b> <code>/rss_add https://example.com/feed.xml ytupload</code>"
    )


@app.on_message(filters.command("rss_add") & filters.private)
async def rss_add_command(client, message):
    """Add an RSS feed: /rss_add <url> <command> [interval_minutes]"""
    if message.chat.id != OWNER:
        return

    parts = message.command
    if len(parts) < 3:
        msg = await message.reply_text(_rss_usage())
        await message_deleter(message, msg)
        return

    url = parts[1]
    command = parts[2]
    interval = int(parts[3]) if len(parts) >= 4 else 15

    try:
        feed_id = add_feed(url, command, interval)
    except ValueError as e:
        # Bad input is not a crash: say what was wrong and show the choices.
        msg = await message.reply_text(
            f"<b>❌ Feed not added</b> — {e}\n\n{_rss_usage()}",
            link_preview_options=types.LinkPreviewOptions(is_disabled=True),
        )
        await message_deleter(message, msg)
        return
    except Exception as e:
        logger.error("rss_add failed: %s", e)
        msg = await message.reply_text(
            f"<b>❌ Feed not saved</b> — {e}\n"
            "<blockquote>The feed would not survive a restart, so it was not "
            "added. Check that the working directory is writable.</blockquote>",
            link_preview_options=types.LinkPreviewOptions(is_disabled=True),
        )
        await message_deleter(message, msg)
        return

    msg = await message.reply_text(
        f"<b>✅ RSS feed added</b>\n\n"
        f"<b>ID:</b> <code>{feed_id}</code>\n"
        f"<b>URL:</b> <code>{url[:200]}</code>\n"
        f"<b>Command:</b> <code>/{command}</code>\n"
        f"<b>Interval:</b> <code>{interval} min</code>\n\n"
        f"<blockquote>New items are checked every {interval} minutes. "
        f"See them with /rss_list.</blockquote>",
        link_preview_options=types.LinkPreviewOptions(is_disabled=True),
    )

    await message_deleter(message, msg)


@app.on_message(filters.command("rss_list") & filters.private)
async def rss_list_command(client, message):
    """List all RSS feeds."""
    if message.chat.id != OWNER:
        return

    feeds = list_feeds()
    if not feeds:
        msg = await message.reply_text("<b>ℹ️ No RSS feeds configured.</b>")
        await message_deleter(message, msg)
        return

    lines = []
    for f in feeds:
        status = "✅" if f.get("enabled", True) else "⏹"
        lines.append(
            f"{status} <b>ID {f['id']}</b> — <code>/{f['command']}</code> — {f['interval']}min\n"
            f"<code>{f['url'][:80]}</code>"
        )

    msg = await message.reply_text(
        "<b>📰 RSS Feeds</b>\n\n" + "\n\n".join(lines),
        link_preview_options=types.LinkPreviewOptions(is_disabled=True),
    )
    await message_deleter(message, msg)


@app.on_message(filters.command("rss_remove") & filters.private)
async def rss_remove_command(client, message):
    """Remove an RSS feed by id: /rss_remove <id>"""
    if message.chat.id != OWNER:
        return

    parts = message.command
    if len(parts) < 2:
        msg = await message.reply_text(
            "<b>⚠️ Usage:</b> <code>/rss_remove &lt;feed_id&gt;</code>"
        )
        await message_deleter(message, msg)
        return

    try:
        feed_id = int(parts[1])
    except ValueError:
        msg = await message.reply_text("<b>⚠️ Feed ID must be a number.</b>")
        await message_deleter(message, msg)
        return

    try:
        removed = remove_feed(feed_id)
    except PersistenceError as exc:
        msg = await message.reply_text(
            f"<b>❌ RSS feed {feed_id} not removed</b> — {exc}.\n"
            "<blockquote>It will keep running because the change could not be "
            "written to disk.</blockquote>"
        )
        await message_deleter(message, msg)
        return

    if removed:
        msg = await message.reply_text(f"<b>✅ RSS feed {feed_id} removed.</b>")
    else:
        msg = await message.reply_text(f"<b>ℹ️ Feed ID {feed_id} not found.</b>")

    await message_deleter(message, msg)


@app.on_message(filters.command("rss_check") & filters.private)
async def rss_check_command(client, message):
    """Manually trigger an RSS check."""
    if message.chat.id != OWNER:
        return

    msg = await message.reply_text("<b>🔍 Checking RSS feeds...</b>")
    try:
        await check_feeds_once()
        await msg.edit_text("<b>✅ RSS check complete.</b>")
    except Exception as e:
        logger.error("rss_check failed: %s", e)
        await msg.edit_text(f"<b>❌ RSS check failed:</b> <code>{e}</code>")

    await message_deleter(message, msg)
