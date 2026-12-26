# AnimeDL — leech module. Based on LeechBot (MIT License) — see LICENSES/LeechBot-LICENSE.
# =============================================================================
# License   : MIT License
# =============================================================================

"""
All /command handlers for the bot.
"""

import logging
import html
import os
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
import config
import uikit

logger = logging.getLogger(__name__)


# =============================================================================
# /cancel
# =============================================================================
@app.on_message(filters.command("cancel") & filters.private)
async def cancel_command(client, message):
    if BOT.State.task_going:
        await cancelTask("User cancelled the task")
        msg = await uikit.reply(message, uikit.panel(
            "🚫 Task Cancelled", uikit.note("The active task was stopped."), level=3), client=client)
    elif Queue.pending:
        # Nothing is running, but links are waiting. Saying "no active task"
        # here used to be a dead end — the only way to stop the queue was
        # /cancel_all, which also kills a running task it may have started.
        count = Queue.pending
        Queue.clear()
        msg = await uikit.reply(message, uikit.panel(
            "📭 Queue Cleared",
            uikit.note(f"{count} waiting task(s) dropped. Nothing was running, "
                       "so no download was interrupted."), level=3), client=client)
    else:
        msg = await uikit.reply(message, uikit.panel(
            "ℹ️ Nothing to Cancel", uikit.note("No task is running and the queue is empty."),
            level=3), client=client)
    await message_deleter(message, msg)


# =============================================================================
# /cancel_all
# =============================================================================
@app.on_message(filters.command("cancel_all") & filters.private)
async def cancel_all_command(client, message):
    if message.chat.id != OWNER:
        return

    Queue.clear()

    if BOT.State.task_going:
        await cancelTask("User cancelled all tasks")
        msg = await uikit.reply(message, uikit.panel(
            "🚫 All Tasks Cancelled",
            uikit.note("The active task was stopped and the queue is empty."), level=3),
            client=client)
    else:
        msg = await uikit.reply(message, uikit.panel(
            "📭 Queue Cleared", uikit.note("No active task to cancel."), level=3), client=client)

    await message_deleter(message, msg)


# =============================================================================
# /admin
# =============================================================================
def _allowed_rows():
    """Allowed-user rows for the /admin card (IDs are numbers, safe to show)."""
    if not config.ALLOWED_USERS:
        return uikit.note("No users are allowed yet.")
    return uikit.kv([(f"User {i}", uikit.code(uid)) for i, uid in enumerate(config.ALLOWED_USERS, 1)])


@app.on_message(filters.command("admin") & filters.private)
async def admin_command(client, message):
    if message.chat.id != OWNER:
        return

    usage = uikit.note("Use <code>/admin add &lt;user_id&gt;</code>, "
                       "<code>/admin remove &lt;user_id&gt;</code> or <code>/admin list</code>.")

    if len(message.command) < 2:
        msg = await uikit.reply(message, uikit.panel(
            "👥 Admin Panel", uikit.heading("Allowed users", level=4), _allowed_rows(), usage,
            level=3), client=client)
        await message_deleter(message, msg)
        return

    action = message.command[1].lower()

    if action == "add" and len(message.command) >= 3:
        try:
            new_uid = int(message.command[2])
            if new_uid not in config.ALLOWED_USERS:
                config.ALLOWED_USERS.append(new_uid)
                body = uikit.note(f"User {uikit.code(new_uid)} can now use the bot.")
                title = "✅ User Added"
            else:
                body = uikit.note(f"User {uikit.code(new_uid)} is already allowed.")
                title = "ℹ️ Already Allowed"
        except ValueError:
            body, title = uikit.note("That is not a valid user ID."), "⚠️ Invalid User ID"
    elif action == "remove" and len(message.command) >= 3:
        try:
            rm_uid = int(message.command[2])
            if rm_uid in config.ALLOWED_USERS:
                config.ALLOWED_USERS.remove(rm_uid)
                body = uikit.note(f"User {uikit.code(rm_uid)} can no longer use the bot.")
                title = "✅ User Removed"
            else:
                body = uikit.note(f"User {uikit.code(rm_uid)} was not in the allowed list.")
                title = "ℹ️ Not In List"
        except ValueError:
            body, title = uikit.note("That is not a valid user ID."), "⚠️ Invalid User ID"
    elif action == "list":
        title, body = "👥 Allowed Users", _allowed_rows()
    else:
        title, body = "⚠️ Admin Usage", usage

    msg = await uikit.reply(message, uikit.panel(title, body, level=3), client=client)
    await message_deleter(message, msg)


# =============================================================================
# /broadcast
# =============================================================================
# Disabled in merged bot: /broadcast is owned by the anime core.
# @app.on_message(filters.command("broadcast") & filters.private)
async def broadcast_command(client, message):
    from asyncio import sleep

    if message.chat.id != OWNER:
        return

    if not BOT.State.task_going and not Transfer.sent_file:
        msg = await uikit.reply(message, uikit.notice(
            "ℹ️ No files to broadcast", "Upload something first with /tupload."))
        await message_deleter(message, msg)
        return

    if len(message.command) < 2:
        msg = await uikit.reply(message, uikit.panel("📢 Broadcast Usage", uikit.kv([
            ("Usage", uikit.code("/broadcast chat_id1, chat_id2, ...")),
            ("Example", uikit.code("/broadcast -1001234567890, -1009876543210")),
        ]) + uikit.note("💡 Send the last uploaded file to multiple chats."), level=3))
        await message_deleter(message, msg)
        return

    chat_ids = []
    for cid in " ".join(message.command[1:]).split(","):
        cid = cid.strip()
        try:
            chat_ids.append(int(cid))
        except ValueError:
            pass

    if not chat_ids:
        msg = await uikit.reply(message, uikit.notice("⚠️ No valid chat IDs", "Provide at least one numeric chat ID."))
        await message_deleter(message, msg)
        return

    last_file = Transfer.sent_file[-1] if Transfer.sent_file else None
    if not last_file:
        msg = await uikit.reply(message, uikit.notice("⚠️ Nothing to broadcast", "There is no file to send."))
        await message_deleter(message, msg)
        return

    msg = await uikit.reply(message, uikit.notice("📢 Broadcasting", f"Sending to {len(chat_ids)} chat(s)…"))

    success = 0
    failed = 0
    for chat_id in chat_ids:
        try:
            await last_file.copy(chat_id)
            success += 1
        except Exception as e:
            logger.error(f"Broadcast to {chat_id} failed: {e}")
            failed += 1
        await sleep(1)

    await uikit.edit(msg, uikit.panel("📢 Broadcast Complete", uikit.kv([
        ("✅ Success", uikit.code(success)),
        ("❌ Failed", uikit.code(failed)),
        ("📊 Total", uikit.code(len(chat_ids))),
    ]), level=3))

# =============================================================================
# /cookies
# =============================================================================
@app.on_message(filters.command("cookies") & filters.private)
async def cookies_command(client, message):
    import asyncio
    import subprocess

    cookies_file = getattr(config, "YTDL_COOKIES_FILE", "")
    default_path = Paths.COOKIE_FILE

    file_ok = cookies_file and os.path.isfile(cookies_file)
    uploaded_ok = os.path.isfile(default_path)

    def _pot_installed() -> bool:
        try:
            result = subprocess.run(
                ["pip", "show", "bgutil-ytdlp-pot-provider"],
                capture_output=True, text=True, timeout=10)
            return result.returncode == 0
        except Exception:
            return False

    # pip can take seconds; run it off the event loop so other commands keep working.
    pot_installed = await asyncio.to_thread(_pot_installed)

    rows = [("Automatic authentication",
             "✅ active" if pot_installed else "❌ unavailable")]
    if file_ok:
        rows.append(("Cookies file (env)", uikit.code(cookies_file)))
    elif uploaded_ok:
        rows.append(("Cookies file (uploaded)", uikit.code(default_path)))
    else:
        rows.append(("Cookies", "⚠️ not configured (fallback)"))

    body = (
        uikit.kv(rows)
        + uikit.heading("How it works", level=4)
        + uikit.note("Automatic authentication runs in the background. A cookies file is a "
                     "manual fallback, needed only if automatic authentication fails.")
        + uikit.heading("If YouTube still fails", level=4)
        + uikit.note('Upload a <code>cookies.txt</code> file here as a backup. Install '
                     '<a href="https://chromewebstore.google.com/detail/get-cookiestxt-locally/'
                     'cclelndahbckbenkjhflpdbgdldlbecc">Get cookies.txt LOCALLY</a>, open '
                     '<code>youtube.com</code>, click the extension, choose <b>Export</b>, '
                     'then send the file here.')
    )
    msg = await uikit.reply(message, uikit.panel("🍪 Video Site Authentication", body, level=3),
                            client=client)
    await message_deleter(message, msg)


# =============================================================================
# /setcookies
# =============================================================================
@app.on_message(filters.command("setcookies") & filters.private)
async def setcookies_command(client, message):
    if message.chat.id != OWNER:
        return

    link = ('<a href="https://chromewebstore.google.com/detail/get-cookiestxt-locally/'
            'cclelndahbckbenkjhflpdbgdldlbecc">Get cookies.txt LOCALLY</a>')
    body = (
        uikit.note("Send your <code>cookies.txt</code> file <b>as a document</b>, not as text.")
        + uikit.heading("Chrome, Edge or Brave", level=4)
        + uikit.note(f"1. Install {link}<br>2. Open <code>youtube.com</code> while logged in"
                     "<br>3. Click the extension, then <b>Export</b><br>4. Upload that file here")
        + uikit.heading("Firefox", level=4)
        + uikit.note('1. Install <a href="https://addons.mozilla.org/en-US/firefox/addon/'
                     'cookies-txt/">cookies.txt</a><br>2. Open <code>youtube.com</code> while '
                     'logged in<br>3. Click the extension, then <b>Export</b>, and upload here')
        + uikit.note("⚠️ Cookies contain your session tokens. The bot stores them locally and "
                     "never shares them. Delete them with <code>/clearcookies</code>.")
    )
    msg = await uikit.reply(message, uikit.panel("🍪 Upload Cookies File", body, level=3),
                            client=client)
    await message_deleter(message, msg)


# =============================================================================
# /clearcookies
# =============================================================================
@app.on_message(filters.command("clearcookies") & filters.private)
async def clearcookies_command(client, message):
    if message.chat.id != OWNER:
        return

    cookie_path = Paths.COOKIE_FILE
    if os.path.isfile(cookie_path):
        try:
            os.remove(cookie_path)
            msg = await uikit.reply(message, uikit.panel(
                "✅ Cookies Deleted", uikit.note("The saved cookies file was removed."), level=3),
                client=client)
        except OSError as e:
            msg = await uikit.reply(message, uikit.error_panel(
                "The cookies file could not be deleted.", e), client=client)
    else:
        msg = await uikit.reply(message, uikit.panel(
            "ℹ️ No Cookies", uikit.note("There is no cookies file to delete."), level=3),
            client=client)

    await message_deleter(message, msg)


# =============================================================================
# /restart
# =============================================================================
# Disabled in merged bot: /restart is owned by the anime core.
# @app.on_message(filters.command("restart") & filters.private)
async def restart_command(client, message):
    if message.chat.id != OWNER:
        return

    if BOT.State.task_going:
        try:
            await cancelTask("Bot restarting")
        except Exception:
            pass

    restart_text = uikit.panel("🔄 Restarting AnimeDL", uikit.kv([
        ("Version", uikit.code(f"v{config.VERSION}")),
        ("Action", "Sending SIGTERM to self"),
        ("Wrapper", "Will respawn the process"),
    ]) + uikit.note("⏳ Bot will be back in 5-10 seconds."), level=3)
    msg = await uikit.reply(message, restart_text)
    await message_deleter(message, msg)

    logger.warning(
        "🔄 Restart requested by user %s — exiting for wrapper respawn",
        message.from_user.id if message.from_user else "unknown",
    )

    import asyncio
    await asyncio.sleep(1)

    try:
        os.kill(os.getpid(), signal.SIGTERM)
    except Exception:
        sys.exit(0)

# =============================================================================
# /logs
# =============================================================================
@app.on_message(filters.command("logs") & filters.private)
async def logs_command(client, message):
    if message.chat.id != OWNER:
        return

    args = message.text.split(maxsplit=1)
    try:
        n_lines = int(args[1]) if len(args) > 1 else 30
        n_lines = max(1, min(n_lines, 100))
    except ValueError:
        n_lines = 30

    log_file = LOG_FILE or str(config.LOGS_PATH / "leechbot.log")

    if not os.path.isfile(log_file):
        msg = await uikit.reply(message, uikit.panel(
            "📋 Logs",
            uikit.kv([("File", uikit.code(log_file))]),
            uikit.note("File logging may be disabled (read-only filesystem)."),
            level=3), client=client)
        await message_deleter(message, msg)
        return

    try:
        fsize = os.path.getsize(log_file)
        read_size = min(fsize, 256 * 1024)

        with open(log_file, "rb") as f:
            if fsize > read_size:
                f.seek(fsize - read_size)
                _ = f.readline()
            data = f.read().decode("utf-8", errors="replace")

        all_lines = data.splitlines()
        tail_lines = all_lines[-n_lines:]

        if not tail_lines:
            tail_lines = ["(log file is empty)"]

        # Log lines are raw text: escape them, or a "<" or "&" breaks the HTML.
        shown = "\n".join(html.escape(line, quote=False) for line in tail_lines)
        head = uikit.panel(
            "📋 Recent Logs",
            uikit.kv([("Lines", uikit.code(len(tail_lines))), ("File", uikit.code(log_file))]),
            level=3, with_footer=False)
        log_text = head + f"<pre>{shown}</pre>"
        if len(log_text) > 4000:
            # Keep the head and the tail, dropping the middle so the card fits.
            keep = max(1, (4000 - len(head) - 200) // 2 // 80)
            shown = ("\n".join(html.escape(l, quote=False) for l in tail_lines[:keep])
                     + "\n\n… truncated …\n\n"
                     + "\n".join(html.escape(l, quote=False) for l in tail_lines[-keep:]))
            log_text = head + f"<pre>{shown}</pre>"

        msg = await uikit.reply(message, log_text, client=client)
        await message_deleter(message, msg)
    except Exception as e:
        logger.error(f"Failed to read log file: {e}")
        msg = await uikit.reply(message, uikit.error_panel("Could not read the log file.", e),
                                client=client)
        await message_deleter(message, msg)


# =============================================================================
# /update
# =============================================================================
@app.on_message(filters.command("update") & filters.private)
async def update_command(client, message):
    from leechbot.updater import check_for_updates, get_local_version, get_changelog_since

    if message.chat.id != OWNER:
        return

    msg = await uikit.reply(message, uikit.panel(
        "🔄 Update", uikit.note("Checking for updates…"), level=3), client=client)

    info = check_for_updates()
    version = get_local_version()
    local = info["local"]

    if not info["available"]:
        await uikit.edit(msg, uikit.panel(
            "✅ Already Up To Date",
            uikit.kv([("Version", uikit.code(version)), ("Commit", uikit.code(local))]),
            level=3), client=client)
        await message_deleter(message, msg)
        return

    changelog = get_changelog_since(local)
    changelog_text = ""
    if changelog:
        # Commit messages are free text: escape them so they cannot break the card.
        changelog_text = (uikit.heading("Changes", level=4)
                          + f"<pre>{html.escape(changelog[:1500], quote=False)}</pre>")

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Update Now", callback_data="do_update"),
            InlineKeyboardButton("❌ Cancel", callback_data="close"),
        ]
    ])

    body = uikit.kv([
        ("Current", uikit.code(local)),
        ("Latest", uikit.code(info["remote"])),
        ("Behind", uikit.code(f"{info['behind']} commits")),
    ]) + changelog_text
    await uikit.edit(msg, uikit.panel("🔄 Update Available", body, level=3),
                     client=client, reply_markup=keyboard)

