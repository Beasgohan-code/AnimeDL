# AnimeDL — leech module. Based on LeechBot (MIT License) — see LICENSES/LeechBot-LICENSE.
# =============================================================================
# License   : MIT License
# =============================================================================

"""
Owner-only commands for managing RSS auto-download feeds.
"""

import html
import logging

from wzgram import filters, types

import uikit
from leechbot import app, OWNER
from leechbot.utility.helper import message_deleter
from leechbot.utility.rss_manager import (
    add_feed, remove_feed, list_feeds, check_feeds_once, PersistenceError,
)

logger = logging.getLogger(__name__)


def _rss_usage_body() -> str:
    """One source of truth for the /rss_add syntax.

    The help menu used to advertise `/rss_add <url> <chat_id>`; the second
    argument is the download *command*, so following it stored `-100123...` as
    a mode, was silently coerced to plain leech, and never dispatched usefully.
    """
    from leechbot.utility.rss_manager import FEED_COMMANDS

    rows = [
        (uikit.code(cmd), desc)
        for cmd, desc in sorted(FEED_COMMANDS.items())
        if cmd not in ("tgm", "tg", "dl", "gd", "mirror", "yt", "gal", "gallery", "dir")
    ]
    return (
        uikit.kv([("Usage", uikit.code("/rss_add <rss_url> <command> [interval_min]"))])
        + uikit.heading("Commands", level=4)
        + uikit.kv(rows)
        + uikit.note("Interval is optional: default 15 minutes, minimum 5.")
        + uikit.note("Example: <code>/rss_add https://example.com/feed.xml ytupload</code>")
    )


def _rss_usage() -> str:
    return uikit.panel("📰 Add an RSS Feed", _rss_usage_body(), level=3)


@app.on_message(filters.command("rss_add") & filters.private)
async def rss_add_command(client, message):
    """Add an RSS feed: /rss_add <url> <command> [interval_minutes]"""
    if message.chat.id != OWNER:
        return

    parts = message.command
    if len(parts) < 3:
        msg = await uikit.reply(message, _rss_usage(), client=client)
        await message_deleter(message, msg)
        return

    url = parts[1]
    command = parts[2]
    interval = int(parts[3]) if len(parts) >= 4 else 15

    try:
        feed_id = add_feed(url, command, interval)
    except ValueError as e:
        # Bad input is not a crash: say what was wrong and show the choices.
        msg = await uikit.reply(message, uikit.error_panel(
            "The feed was not added.", e, hint="See the usage below."),
            client=client)
        await message_deleter(message, msg)
        msg = await uikit.reply(message, _rss_usage(), client=client)
        await message_deleter(message, msg)
        return
    except Exception as e:
        logger.error("rss_add failed: %s", e)
        msg = await uikit.reply(message, uikit.error_panel(
            "The feed was not saved.", e,
            hint="It would not survive a restart. Check that the working directory is writable."),
            client=client)
        await message_deleter(message, msg)
        return

    body = uikit.kv([
        ("ID", uikit.code(feed_id)),
        ("URL", uikit.code(url[:200])),
        ("Command", uikit.code(f"/{command}")),
        ("Interval", uikit.code(f"{interval} min")),
    ]) + uikit.note(f"New items are checked every {interval} minutes. See them with /rss_list.")
    msg = await uikit.reply(message, uikit.panel("✅ RSS Feed Added", body, level=3),
                            client=client)

    await message_deleter(message, msg)


@app.on_message(filters.command("rss_list") & filters.private)
async def rss_list_command(client, message):
    """List all RSS feeds."""
    if message.chat.id != OWNER:
        return

    feeds = list_feeds()
    if not feeds:
        msg = await uikit.reply(message, uikit.panel(
            "📰 RSS Feeds", uikit.note("No RSS feeds yet. Add one with /rss_add."), level=3),
            client=client)
        await message_deleter(message, msg)
        return

    rows = []
    for f in feeds:
        status = "✅ on" if f.get("enabled", True) else "⏹ paused"
        rows.append((
            f"ID {f['id']} · {status}",
            f"{uikit.code('/' + str(f['command']))} every {f['interval']} min"
            f"<br>{uikit.code(str(f['url'])[:80])}",
        ))
    msg = await uikit.reply(message, uikit.panel("📰 RSS Feeds", uikit.kv(rows), level=3),
                            client=client)
    await message_deleter(message, msg)


@app.on_message(filters.command("rss_remove") & filters.private)
async def rss_remove_command(client, message):
    """Remove an RSS feed by id: /rss_remove <id>"""
    if message.chat.id != OWNER:
        return

    parts = message.command
    if len(parts) < 2:
        msg = await uikit.reply(message, _usage_card(
            "🗑 Remove RSS Feed", "/rss_remove <feed_id>"), client=client)
        await message_deleter(message, msg)
        return

    try:
        feed_id = int(parts[1])
    except ValueError:
        msg = await uikit.reply(message, uikit.panel(
            "⚠️ Invalid ID", uikit.note("The feed ID must be a number."), level=3), client=client)
        await message_deleter(message, msg)
        return

    try:
        removed = remove_feed(feed_id)
    except PersistenceError as exc:
        msg = await uikit.reply(message, uikit.error_panel(
            f"RSS feed {feed_id} was not removed.", exc,
            hint="It keeps running because the change could not be written to disk."),
            client=client)
        await message_deleter(message, msg)
        return

    if removed:
        msg = await uikit.reply(message, uikit.panel(
            "✅ RSS Feed Removed", uikit.note(f"Feed {uikit.code(feed_id)} was removed."),
            level=3), client=client)
    else:
        msg = await uikit.reply(message, uikit.panel(
            "ℹ️ Not Found", uikit.note(f"There is no feed with ID {uikit.code(feed_id)}."),
            level=3), client=client)

    await message_deleter(message, msg)


def _usage_card(title: str, usage: str) -> str:
    return uikit.panel(title, uikit.kv([("Usage", uikit.code(usage))]), level=3)


@app.on_message(filters.command("rss_check") & filters.private)
async def rss_check_command(client, message):
    """Manually trigger an RSS check."""
    if message.chat.id != OWNER:
        return

    msg = await uikit.reply(message, uikit.panel(
        "🔍 RSS Check", uikit.note("Checking all feeds…"), level=3), client=client)
    try:
        await check_feeds_once()
        await uikit.edit(msg, uikit.panel(
            "✅ RSS Check Complete", uikit.note("All feeds were checked."), level=3), client=client)
    except Exception as e:
        logger.error("rss_check failed: %s", e)
        await uikit.edit(msg, uikit.error_panel("The RSS check failed.", e), client=client)

    await message_deleter(message, msg)
