# AnimeDL — leech module. Based on LeechBot (MIT License) — see LICENSES/LeechBot-LICENSE.
# =============================================================================
# License   : MIT License
# =============================================================================

"""
All /command handlers for the bot.
"""

import logging
import re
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
import uikit
from leechbot.utility.handler import cancelTask
import config

logger = logging.getLogger(__name__)


# =============================================================================
# /ping
# =============================================================================
# Disabled in merged bot: /ping is owned by the anime core.
# @app.on_message(filters.command("ping") & filters.private)
async def ping_command(client, message):
    start = datetime.now()
    msg = await message.reply_text("<b>🏓 Pinging...</b>")
    latency_ms = (datetime.now() - start).total_seconds() * 1000
    uptime = getTime(int((datetime.now() - BotStats.start_time).total_seconds()))

    if latency_ms < 200:
        quality = "Excellent"
    elif latency_ms < 500:
        quality = "Good"
    elif latency_ms < 1000:
        quality = "Average"
    else:
        quality = "Poor"

    pct = max(5, min(100, int((1 - latency_ms / 2000) * 100)))
    filled = pct // 5
    empty = 20 - filled
    bar = f"{'█' * filled}{'░' * empty}"

    server_status = "Online" if latency_ms < 5000 else "Slow"
    ping_text = f"""<code>
┌───────────────────────────────┐
        🏓  PONG
├───────────────────────────────┤
  ⚡  Latency   »  {latency_ms:.1f} ms
  📊  Quality   »  {quality}
  {bar}  {pct}%
  ⏱️  Uptime    »  {uptime}
  🤖  Version   »  v{config.VERSION}
  📡  Server    »  {server_status}
└───────────────────────────────┘
</code>"""
    await msg.edit(ping_text, link_preview_options=types.LinkPreviewOptions(is_disabled=True))
    await message_deleter(message, msg)

# =============================================================================
# /status
# =============================================================================
@app.on_message(filters.command("status") & filters.private)
async def status_command(client, message):
    if message.chat.id != OWNER and message.chat.id not in config.ALLOWED_USERS:
        return

    if BOT.State.task_going:
        task_elapsed = ""
        try:
            secs = (datetime.now() - BotTimes.task_start).total_seconds()
            task_elapsed = getTime(int(secs))
        except Exception:
            pass

        down_total = sizeUnit(sum(Transfer.down_bytes))
        up_total = sizeUnit(sum(Transfer.up_bytes))
        remaining = sizeUnit(max(Transfer.total_down_size - sum(Transfer.down_bytes), 0))

        mode = f"{BOT.Mode.type.capitalize()} {BOT.Mode.mode.capitalize()}"
        if BOT.Mode.ytdl:
            mode += " (video)"
        elif BOT.Mode.gallery:
            mode += " (gallery)"

        # uikit.code escapes its value, so names and links from users are safe here.
        rows = [
            ("🎯 Mode", uikit.code(mode)),
            ("⏱ Running", uikit.code(task_elapsed or "—")),
            ("⬇️ Downloaded", uikit.code(f"{down_total} ({len(Transfer.down_bytes)} chunks)")),
            ("⬆️ Uploaded", uikit.code(f"{up_total} ({len(Transfer.up_bytes)} chunks)")),
            ("📦 Remaining", uikit.code(remaining)),
            ("📁 Files sent", uikit.code(len(Transfer.sent_file))),
        ]
        if Messages.status_head:
            head_clean = re.sub(r"<[^>]+>", "", Messages.status_head).replace("\n", " · ")[:120]
            rows.append(("▶️ Current", uikit.code(head_clean)))
        active_section = uikit.heading("🎯 Active Task", level=4) + uikit.kv(rows)
    else:
        active_section = uikit.heading("🎯 Active Task", level=4) + uikit.note("No task running")

    pending = Queue.pending
    current = Queue.current
    if pending or current:
        queue_section = uikit.heading(f"📋 Queue · {pending} pending", level=4)
        if current:
            first_link = current["links"][0]
            link = first_link[:60] + ("…" if len(first_link) > 60 else "")
            queue_section += uikit.kv([
                ("🔄 Current", uikit.code(link)),
                ("🔗 Links", uikit.code(len(current["links"]))),
            ])
        items = Queue.list_items()[:5]
        if items:
            queue_section += uikit.note("\n".join(items))
        if pending > 5:
            queue_section += uikit.note(f"… and {pending - 5} more")
    else:
        queue_section = uikit.heading("📋 Queue", level=4) + uikit.note("Queue is empty")

    status_panel = uikit.status_panel(active_section, queue_section)
    msg = await uikit.reply(message, status_panel, client=client)
    await message_deleter(message, msg)

# =============================================================================
# /stats
# =============================================================================
# Renamed in merged bot: /stats is owned by the anime core.
@app.on_message(filters.command("sysstats") & filters.private)
async def stats_command(client, message):
    stats_panel = uikit.panel("📊 Statistics", format_stats() + sysINFO(), level=3)
    msg = await uikit.reply(message, stats_panel, client=client)
    await message_deleter(message, msg)

# =============================================================================
# /queue
# =============================================================================
@app.on_message(filters.command("queue") & filters.private)
async def queue_command(client, message):
    if message.chat.id != OWNER and message.chat.id not in config.ALLOWED_USERS:
        return

    items = Queue.list_items()
    current = Queue.current

    if current:
        active_html = uikit.kv([
            ("🔄 Active", uikit.code(current.get("name", "Unknown"))),
            ("📦 Links", uikit.code(len(current.get("links", [])))),
        ])
    else:
        active_html = uikit.note("No active task")

    if items:
        queue_html = uikit.note("\n".join(items[:5]))
        if len(items) > 5:
            queue_html += uikit.note(f"… and {len(items) - 5} more")
    else:
        queue_html = uikit.note("📭 Queue is empty")

    queue_panel = uikit.panel(
        "📋 Download Queue",
        active_html + queue_html + uikit.heading("📊 Session", level=4) + session_html,
        level=3,
    )
    msg = await uikit.reply(message, queue_panel, client=client)
    await message_deleter(message, msg)

