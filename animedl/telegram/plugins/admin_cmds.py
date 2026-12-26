from wzgram import Client, filters
from wzgram.enums import ParseMode, ChatMemberStatus
import html as _html
import time
import sys
import os
import asyncio
import psutil
import platform

from animedl.core.database import db
from config import OWNER_ID
import uikit

async def check_admin(filter, client, message):
    try:
        user_id = message.from_user.id
        if user_id == OWNER_ID:
            return True
        return await db.is_admin(user_id)
    except Exception:
        return False

admin = filters.create(check_admin)

def _card(title, *sections):
    return uikit.panel(title, *sections, level=3)


def _deny_admin():
    return _card("🔒 Admins Only", uikit.note("This command is for administrators only."))


def _deny_owner():
    return _card("🔒 Owner Only", uikit.note("Only the bot owner can use this command."))


@Client.on_message(filters.private & filters.command("setmap"))
async def handle_setmap(client: Client, message):
    if message.from_user.id != OWNER_ID:
        is_admin = await db.is_admin(message.from_user.id)
        if not is_admin:
            return await uikit.reply(message, _deny_admin(), client=client)

    if len(message.command) < 3:
        return await uikit.reply(message, _card(
            "🗺 Map Anime",
            uikit.note("Link an anime to a channel so new episodes go there."),
            uikit.kv([("Usage", uikit.code("/setmap -100xxxxxxxx Anime Name"))]),
        ), client=client)

    try:
        chat_id = int(message.command[1])
    except ValueError:
        return await uikit.reply(message, _card("⚠️ Invalid Channel", uikit.note(
            "The channel ID must be a number, such as -100xxxxxxxx.")), client=client)

    anime_name = " ".join(message.command[2:])
    await db.set_mapped_channel(anime_name, chat_id)

    try:
        chat = await client.get_chat(chat_id)
        chat_title = chat.title
    except Exception:
        chat_title = "Unknown channel"

    await uikit.reply(message, _card("✅ Mapping Saved", uikit.kv([
        ("Anime", uikit.code(anime_name)),
        ("Channel", uikit.code(f"{chat_title} ({chat_id})")),
    ])), client=client)


@Client.on_message(filters.private & filters.command("maplist"))
async def handle_maplist(client: Client, message):
    if message.from_user.id != OWNER_ID:
        is_admin = await db.is_admin(message.from_user.id)
        if not is_admin:
            return await uikit.reply(message, _deny_admin(), client=client)

    mappings = await db.get_all_mappings()
    if not mappings:
        return await uikit.reply(message, _card(
            "🗺 Anime Mappings", uikit.note("No mappings yet. Create one with /setmap.")),
            client=client)

    rows = [(uikit.code(m["_id"]), uikit.code(", ".join(m.get("anime_names", []) or ["—"])))
            for m in mappings]
    await uikit.reply(message, _card("🗺 Anime Mappings", uikit.kv(rows)), client=client)


@Client.on_message(filters.private & filters.command("unmap"))
async def handle_unmap(client: Client, message):
    if message.from_user.id != OWNER_ID:
        is_admin = await db.is_admin(message.from_user.id)
        if not is_admin:
            return await uikit.reply(message, _deny_admin(), client=client)

    if len(message.command) < 2:
        return await uikit.reply(message, _card(
            "🗺 Remove Mapping",
            uikit.kv([("Usage", uikit.code("/unmap -100xxxxxxxx"))]),
        ), client=client)

    try:
        chat_id = int(message.command[1])
    except ValueError:
        return await uikit.reply(message, _card("⚠️ Invalid Channel", uikit.note(
            "The channel ID must be a number, such as -100xxxxxxxx.")), client=client)

    await db.remove_mapped_channel(chat_id)

    try:
        chat = await client.get_chat(chat_id)
        chat_title = chat.title
    except Exception:
        chat_title = "Unknown channel"

    await uikit.reply(message, _card("✅ Mapping Removed", uikit.kv([
        ("Channel", uikit.code(f"{chat_title} ({chat_id})")),
    ])), client=client)


@Client.on_message(filters.private & filters.command("add_admin"))
async def handle_add_admin(client: Client, message):
    if message.from_user.id != OWNER_ID:
        return await uikit.reply(message, _deny_owner(), client=client)

    user_id = None
    user_name = "Admin"

    if message.reply_to_message:
        user_id = message.reply_to_message.from_user.id
        user_name = message.reply_to_message.from_user.first_name or "Admin"
    elif len(message.command) > 1:
        try:
            user_id = int(message.command[1])
        except ValueError:
            return await uikit.reply(message, _card("⚠️ Invalid User ID", uikit.note(
                "The user ID must be a number.")), client=client)

    if not user_id:
        return await uikit.reply(message, _card("ℹ️ Who Should Be Admin?", uikit.note(
            "Reply to a user's message, or send their user ID.")), client=client)

    await db.add_admin(user_id, user_name)
    await uikit.reply(message, _card("✅ Admin Added", uikit.kv([
        ("Name", uikit.code(user_name)),
        ("User ID", uikit.code(user_id)),
    ])), client=client)


@Client.on_message(filters.private & filters.command("rm_admin"))
async def handle_rm_admin(client: Client, message):
    if message.from_user.id != OWNER_ID:
        return await uikit.reply(message, _deny_owner(), client=client)

    user_id = None
    if message.reply_to_message:
        user_id = message.reply_to_message.from_user.id
    elif len(message.command) > 1:
        try:
            user_id = int(message.command[1])
        except ValueError:
            return await uikit.reply(message, _card("⚠️ Invalid User ID", uikit.note(
                "The user ID must be a number.")), client=client)

    if not user_id:
        return await uikit.reply(message, _card("ℹ️ Who Should Be Removed?", uikit.note(
            "Reply to a user's message, or send their user ID.")), client=client)

    await db.remove_admin(user_id)
    await uikit.reply(message, _card("✅ Admin Removed", uikit.kv([
        ("User ID", uikit.code(user_id)),
    ])), client=client)


@Client.on_message(filters.private & filters.command("admins"))
async def handle_admins_list(client: Client, message):
    is_admin = await db.is_admin(message.from_user.id)
    if message.from_user.id != OWNER_ID and not is_admin:
        return await uikit.reply(message, _deny_admin(), client=client)

    admins = await db.get_all_admins()
    rows = [("👑 Owner", uikit.code(OWNER_ID))]
    for admin_doc in admins or []:
        # kv labels are raw HTML: escape the name a user chose in Telegram.
        name = _html.escape(str(admin_doc.get("name", "Admin")), quote=False)
        rows.append((name, uikit.code(admin_doc["_id"])))
    await uikit.reply(message, _card("🛡️ Administrators", uikit.kv(rows)), client=client)


@Client.on_message(filters.private & filters.command("users"))
async def handle_users_count(client: Client, message):
    is_admin = await db.is_admin(message.from_user.id)
    if message.from_user.id != OWNER_ID and not is_admin:
        return await uikit.reply(message, _deny_admin(), client=client)

    count = await db.get_user_count()
    await uikit.reply(message, _card("👥 Users", uikit.kv([
        ("Total users", uikit.code(count)),
    ])), client=client)


@Client.on_message(filters.private & filters.command("stats"))
async def handle_stats(client: Client, message):
    is_admin = await db.is_admin(message.from_user.id)
    if message.from_user.id != OWNER_ID and not is_admin:
        return await uikit.reply(message, uikit.notice("❌ Admins only", "This command is for administrators only."))

    sts = await uikit.reply(message, uikit.note("📊 Fetching statistics…"), client=client)

    total_users = await db.get_user_count()
    total_admins = len(await db.get_all_admins()) + 1  # +1 for owner
    processed_eps = await db.get_processed_count()
    ongoing_enabled = await db.get_user_setting(0, "ongoing_enabled", False)

    def fmt(b):
        if b < 1024*1024:
            return f"{b/1024:.2f} KB"
        if b < 1024*1024*1024:
            return f"{b/(1024*1024):.2f} MB"
        return f"{b/(1024*1024*1024):.2f} GB"

    bot_pairs = [
        ("👤 Users", uikit.code(total_users)),
        ("🛡️ Admins", uikit.code(total_admins)),
        ("📼 Episodes processed", uikit.code(processed_eps)),
        ("📡 Ongoing auto-download", uikit.code("ON" if ongoing_enabled else "OFF")),
    ]

    storage_pairs = []
    db_stats = await db.get_db_stats()
    if db_stats:
        used_bytes = db_stats['storage_size']
        total_bytes = 512 * 1024 * 1024  # Atlas M0
        percent = (used_bytes / total_bytes) * 100
        storage_pairs = [
            ("🗄️ DB storage", uikit.code(f"{uikit.bar(percent, 12)} {percent:.1f}%")),
            ("💽 DB used", uikit.code(f"{fmt(used_bytes)} / 512 MB")),
        ]

    cpu_usage = psutil.cpu_percent()
    ram = psutil.virtual_memory()
    disk = psutil.disk_usage('/')
    sys_pairs = [
        ("🖥️ CPU", uikit.code(f"{uikit.bar(cpu_usage, 12)} {cpu_usage:.0f}%")),
        ("💽 RAM", uikit.code(f"{uikit.bar(ram.percent, 12)} {fmt(ram.used)} / {fmt(ram.total)}")),
        ("💾 Disk", uikit.code(f"{uikit.bar(disk.percent, 12)} {fmt(disk.used)} / {fmt(disk.total)}")),
    ]

    specs_pairs = [
        ("🖥️ OS", uikit.code(f"{platform.system()} {platform.release()}")),
        ("🧩 Arch", uikit.code(platform.machine())),
        ("🐍 Python", uikit.code(platform.python_version())),
    ]

    panel = uikit.stats_panel(bot_pairs, uikit.kv(storage_pairs) if storage_pairs else "", sys_pairs, specs_pairs)
    await uikit.edit(sts, panel, client=client)

def _ping_uptime() -> str:
    """Use the same process-start timestamp as /health and /status."""
    try:
        from datetime import datetime
        from leechbot.utility.helper import getTime
        from leechbot.utility.variables import BotStats
        return getTime((datetime.now() - BotStats.start_time).total_seconds())
    except Exception:
        return "unknown"


@Client.on_message(filters.command("ping"))
async def handle_ping(client: Client, message):
    # perf_counter is unaffected by wall-clock adjustments, so latency stays
    # accurate even if the host clock changes during the reply.
    start_t = time.perf_counter()
    msg = await message.reply(uikit.notice("🏓 Pinging…", "Measuring latency."), parse_mode=ParseMode.HTML)
    ping = max(0.0, (time.perf_counter() - start_t) * 1000)

    quality = "Excellent" if ping < 200 else ("Good" if ping < 500 else ("Average" if ping < 1000 else "Poor"))
    uptime = _ping_uptime()
    try:
        ram = psutil.virtual_memory()
        sys_pairs = [
            ("🖥️ CPU", uikit.code(f"{psutil.cpu_percent(interval=None):.0f}%")),
            ("💽 RAM", uikit.code(f"{ram.percent}%")),
        ]
    except Exception:
        sys_pairs = []
    panel = uikit.ping_panel(ping, uptime, quality, sys_pairs)
    await uikit.edit(msg, panel, client=client)


@Client.on_message(filters.private & filters.command("restart"))
async def handle_restart(client: Client, message):
    is_admin = await db.is_admin(message.from_user.id)
    if message.from_user.id != OWNER_ID and not is_admin:
        return await uikit.reply(message, _card("🔒 Admins Only", uikit.note(
            "Only admins or the bot owner can restart the bot.")), client=client)

    msg = await uikit.reply(message, _card("🔄 Restarting", uikit.note(
        "The bot is restarting. It will be back in a moment.")), client=client)

    # Save the restart message info to DB so it can be updated after restart
    await db.set_user_setting(OWNER_ID, "restart_msg_id", msg.id)
    await db.set_user_setting(OWNER_ID, "restart_chat_id", msg.chat.id)

    # Restart the current process
    os.execl(sys.executable, sys.executable, "-m", "animedl")


@Client.on_message(filters.private & filters.command("broadcast") & admin & filters.reply)
async def handle_broadcast(client: Client, message):
    broadcast_msg = message.reply_to_message
    sts = await uikit.reply(message, _card("📣 Broadcast", uikit.note("Starting…")), client=client)

    users = await db.get_all_users()
    count = 0
    success = 0
    failed = 0

    async for user in users:
        user_id = user["_id"]
        try:
            await broadcast_msg.copy(user_id)
            success += 1
        except Exception:
            failed += 1

        count += 1
        if count % 20 == 0:
            try:
                await uikit.edit(sts, _card("📣 Broadcasting", uikit.kv([
                    ("Sent", uikit.code(success)),
                    ("Failed", uikit.code(failed)),
                ])), client=client)
            except Exception:
                pass

        await asyncio.sleep(0.5)  # Avoid flood limits

    await uikit.edit(sts, _card("✅ Broadcast Complete", uikit.kv([
        ("Total users", uikit.code(success + failed)),
        ("Delivered", uikit.code(success)),
        ("Failed", uikit.code(failed)),
    ])), client=client)


@Client.on_message(filters.private & filters.command("broadcast") & admin & ~filters.reply)
async def handle_broadcast_no_reply(client: Client, message):
    await uikit.reply(message, _card("📣 Broadcast", uikit.note(
        "Reply to the message you want to send, then use /broadcast.")), client=client)


# ═══════════════════════════════════════════════════════════
#  BAN / UNBAN / BANLIST  — /ban <id|reply> [reason] · /unban · /banlist
# ═══════════════════════════════════════════════════════════

def _target_id(message):
    """user id from the command args or from a replied-to message."""
    parts = list(message.command)
    if len(parts) >= 2:
        try:
            return int(parts[1]), " ".join(parts[2:])
        except ValueError:
            return None, ""
    if message.reply_to_message and message.reply_to_message.from_user:
        return message.reply_to_message.from_user.id, ""
    return None, ""


@Client.on_message(filters.private & filters.command("ban") & admin)
async def handle_ban(client: Client, message):
    uid, reason = _target_id(message)
    if uid is None:
        return await uikit.reply(message, _card("🔨 Ban User", uikit.kv([
            ("Usage", uikit.code("/ban 123456789 spamming")),
        ]), uikit.note("Or reply to a user's message with /ban.")), client=client)
    if uid == OWNER_ID:
        return await uikit.reply(message, _card("⛔ Not Allowed", uikit.note(
            "The owner cannot be banned.")), client=client)
    ok = await db.ban_user(uid, reason)
    if ok:
        rows = [("User ID", uikit.code(uid))]
        if reason:
            rows.append(("Reason", uikit.code(reason[:100])))
        return await uikit.reply(message, _card("🔨 User Banned", uikit.kv(rows)), client=client)
    await uikit.reply(message, _card("⚠️ Not Saved", uikit.note(
        "The ban could not be saved. Please try again.")), client=client)


@Client.on_message(filters.private & filters.command("unban") & admin)
async def handle_unban(client: Client, message):
    uid, _ = _target_id(message)
    if uid is None:
        return await uikit.reply(message, _card("🕊 Unban User", uikit.kv([
            ("Usage", uikit.code("/unban 123456789")),
        ]), uikit.note("Or reply to a user's message with /unban.")), client=client)
    ok = await db.unban_user(uid)
    if ok:
        return await uikit.reply(message, _card("🕊 User Unbanned", uikit.kv([
            ("User ID", uikit.code(uid)),
        ])), client=client)
    await uikit.reply(message, _card("⚠️ Not Saved", uikit.note(
        "The unban could not be saved. Please try again.")), client=client)


@Client.on_message(filters.private & filters.command("banlist") & admin)
async def handle_banlist(client: Client, message):
    banned = await db.banned_users()
    if not banned:
        return await uikit.reply(message, _card("🔨 Banned Users", uikit.note(
            "No users are banned.")), client=client)
    rows = []
    for u in banned[:25]:
        reason = (u.get("ban_status") or {}).get("ban_reason", "") or "no reason"
        rows.append((uikit.code(u["_id"]), uikit.code(reason[:60])))
    more = uikit.note(f"Showing 25 of {len(banned)}.") if len(banned) > 25 else ""
    await uikit.reply(message, _card(f"🔨 Banned Users ({len(banned)})", uikit.kv(rows), more),
                      client=client)


# ═══════════════════════════════════════════════════════════
#  PREMIUM ADMIN — /addpremium <id> [days] · /delpremium <id> · /premiumlist
# ═══════════════════════════════════════════════════════════

@Client.on_message(filters.private & filters.command("addpremium") & admin)
async def handle_addpremium(client: Client, message):
    parts = list(message.command)
    if len(parts) < 2:
        return await uikit.reply(message, _card("💎 Grant Premium", uikit.kv([
            ("Usage", uikit.code("/addpremium 123456789 30")),
        ]), uikit.note("The number of days is optional and defaults to 30.")), client=client)
    try:
        uid = int(parts[1])
    except ValueError:
        return await uikit.reply(message, _card("⚠️ Invalid User ID", uikit.note(
            "The user ID must be a number.")), client=client)
    days = 30
    if len(parts) >= 3:
        try:
            days = max(1, int(parts[2]))
        except ValueError:
            pass
    ok = await db.set_premium(uid, days)
    if ok:
        from datetime import date, timedelta
        until = (date.today() + timedelta(days=days)).isoformat()
        return await uikit.reply(message, _card("💎 Premium Granted", uikit.kv([
            ("User ID", uikit.code(uid)),
            ("Until", uikit.code(until)),
            ("Length", uikit.code(f"{days} days")),
        ])), client=client)
    await uikit.reply(message, _card("⚠️ Not Saved", uikit.note(
        "Premium could not be saved. Please try again.")), client=client)


@Client.on_message(filters.private & filters.command("delpremium") & admin)
async def handle_delpremium(client: Client, message):
    uid, _ = _target_id(message)
    if uid is None:
        return await uikit.reply(message, _card("🧹 Revoke Premium", uikit.kv([
            ("Usage", uikit.code("/delpremium 123456789")),
        ])), client=client)
    ok = await db.remove_premium(uid)
    if ok:
        return await uikit.reply(message, _card("🧹 Premium Revoked", uikit.kv([
            ("User ID", uikit.code(uid)),
        ])), client=client)
    await uikit.reply(message, _card("⚠️ Not Saved", uikit.note(
        "Premium could not be revoked. Please try again.")), client=client)


@Client.on_message(filters.private & filters.command("premiumlist") & admin)
async def handle_premiumlist(client: Client, message):
    prem = await db.list_premium()
    if not prem:
        return await uikit.reply(message, _card("💎 Premium Users", uikit.note(
            "No users have Premium.")), client=client)
    rows = []
    for u in prem[:25]:
        until = ((u.get("premium_status") or {}).get("premium_until") or "?")[:10]
        rows.append((uikit.code(u["_id"]), uikit.code(f"until {until}")))
    more = uikit.note(f"Showing 25 of {len(prem)}.") if len(prem) > 25 else ""
    await uikit.reply(message, _card(f"💎 Premium Users ({len(prem)})", uikit.kv(rows), more),
                      client=client)
