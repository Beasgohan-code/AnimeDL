import re
import time
import html as _html
import asyncio
import uikit
from datetime import date, timedelta

# Use the merged process start time when available. Plugin loading happens
# after startup, so module-import time would incorrectly reset the uptime.
try:
    from leechbot.utility.variables import BotStats
    BOT_START_TIME = BotStats.start_time.timestamp()
except Exception:
    BOT_START_TIME = time.time()
import logging

# State dictionary to store what the admin is doing next
admin_states = {}

from wzgram import Client, filters, ContinuePropagation
from wzgram.enums import ParseMode, ChatMemberStatus, ChatType
from wzgram.errors import (
    FloodWait, InputUserDeactivated, UserIsBlocked,
    PeerIdInvalid, RPCError
)
from animedl.button import Button as InlineKeyboardButton
from wzgram.types import (
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message, ChatMemberUpdated
)

import config
from config import *
from Script import Dead
from animedl.core.database import db

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────
#  Admin filter
# ─────────────────────────────────────────────

async def check_admin(filter, client, message):
    try:
        user_id = message.from_user.id
        if user_id == OWNER_ID:
            return True
        return await db.is_admin(user_id)
    except Exception as e:
        logger.error(f"Exception in check_admin: {e}")
        return False

def _admin_url() -> str:
    """Contact link for moderation cards.

    ADMIN_URL is optional, and an empty url makes Telegram reject the whole
    message (Button_url_invalid), so fall back to the support link.
    """
    return (ADMIN_URL or "").strip() or config.support_url()


async def _edit_admin(client, callback_query, text, reply_markup=None, parse_mode=None, title="🛡️ Admin", **_kwargs):
    """Deliver an existing admin body through the shared rich UI pipeline.

    Admin callbacks and their permission checks stay unchanged.  Wrapping the
    established body in the common panel gives prompts, lists and stats the same
    rich delivery/fallback behavior as the rest of the bot.
    """
    import uikit
    from animedl.telegram.rich_cards import show_card

    return await show_card(
        client, callback_query, uikit.panel(title, text, level=3), reply_markup
    )


admin = filters.create(check_admin)

# ─────────────────────────────────────────────
#  Broadcast helper
# ─────────────────────────────────────────────

async def send_msg(user_id, message):
    try:
        await message.copy(chat_id=int(user_id))
        return 200
    except FloodWait as e:
        logger.warning(f"FloodWait for user {user_id}: waiting {e.value}s")
        await asyncio.sleep(e.value)
        return await send_msg(user_id, message)
    except InputUserDeactivated:
        logger.info(f"{user_id} : ᴅᴇᴀᴄᴛɪᴠᴀᴛᴇᴅ")
        return 400
    except UserIsBlocked:
        logger.info(f"{user_id} : ʙʟᴏᴄᴋᴇᴅ ᴛʜᴇ ʙᴏᴛ")
        return 400
    except PeerIdInvalid:
        logger.info(f"{user_id} : ᴜꜱᴇʀ ɪᴅ ɪɴᴠᴀʟɪᴅ")
        return 400
    except RPCError as e:
        logger.error(f"{user_id} : ʀᴘᴄ ᴇʀʀᴏʀ - {e}")
        return 500
    except Exception as e:
        logger.error(f"{user_id} : ᴜɴᴇxᴘᴇᴄᴛᴇᴅ ᴇʀʀᴏʀ - {e}")
        return 500

# ─────────────────────────────────────────────
#  Admin panel callback  (was /stats, /ban, etc.)
# ─────────────────────────────────────────────

@Client.on_callback_query(filters.regex("^admin_panel$") & admin)
async def cb_admin_panel(client: Client, callback_query):
    # Silently clear any pending admin state when returning to the dashboard
    user_id = callback_query.from_user.id
    if user_id in admin_states:
        del admin_states[user_id]

    start_t     = time.time()
    total_users = await db.total_users_count()
    end_t       = time.time()

    uptime      = time.strftime("%Hh %Mm %Ss", time.gmtime(time.time() - BOT_START_TIME))
    ping        = (end_t - start_t) * 1000

    try:
        fsub_count = len(await db.show_channels())
    except Exception:
        fsub_count = 0

    buttons = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🚫 Ban user", callback_data="admin_ban_prompt"),
            InlineKeyboardButton("✅ Unban user", callback_data="admin_unban_prompt"),
        ],
        [
            InlineKeyboardButton("📋 Ban list", callback_data="admin_banned_list"),
            InlineKeyboardButton("📢 Broadcast", callback_data="admin_broadcast"),
        ],
        [
            InlineKeyboardButton("📡 Force-join", callback_data="fsub_mode"),
            InlineKeyboardButton("📊 Stats", callback_data="admin_stats"),
        ],
        [
            InlineKeyboardButton("➕ Add channel", callback_data="admin_addchnl_prompt"),
            InlineKeyboardButton("➖ Remove channel", callback_data="admin_delchnl_prompt"),
        ],
        [InlineKeyboardButton("📜 List channels", callback_data="admin_listchnl")],
        [
            InlineKeyboardButton("❌ Close", callback_data="adl_close"),
            InlineKeyboardButton("⬅️ Back", callback_data="start"),
        ],
    ])
    import uikit
    body = (
        uikit.kv([
            ("Uptime", uikit.code(uptime)),
            ("Ping", uikit.code(f"{ping:.3f} ms")),
            ("Users", uikit.code(total_users)),
            ("Force-join", uikit.code(f"{fsub_count} channel(s)")),
        ])
        + uikit.heading("🛡 Moderation", level=4)
        + uikit.note("Ban or unban users by ID, and review the ban list.")
        + uikit.heading("📡 Force-join", level=4)
        + uikit.note("Turn force-join on or off per channel, add or remove channels, and list them.")
        + uikit.heading("📣 Tools", level=4)
        + uikit.note("Broadcast to every user, and view bot statistics.")
    )
    await _edit_admin(client, callback_query, body, reply_markup=buttons, title="⚙️ Admin panel")

# ─────────────────────────────────────────────
#  Stats callback
# ─────────────────────────────────────────────

@Client.on_callback_query(filters.regex("^admin_stats$") & admin)
async def cb_stats(client: Client, callback_query):
    start_t     = time.time()
    total_users = await db.total_users_count()
    end_t       = time.time()

    uptime      = time.strftime("%Hʜ %Mᴍ %Sꜱ", time.gmtime(time.time() - BOT_START_TIME))
    ping        = (end_t - start_t) * 1000

    import uikit
    body = (
        uikit.note("Current bot performance metrics")
        + uikit.kv([
            ("Uptime", uikit.code(uptime)),
            ("Ping", uikit.code(f"{ping:.3f} ms")),
            ("Version", uikit.code(config.VERSION)),
            ("Users", uikit.code(total_users)),
        ])
    )
    await _edit_admin(
        client, callback_query, body,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("⬅️ ʙᴀᴄᴋ", callback_data="admin_panel")]
        ]),
        title="📊 Bot status",
    )

# ─────────────────────────────────────────────
#  Ban / Unban  (prompt → ForceReply or inline state)
# ─────────────────────────────────────────────

@Client.on_callback_query(filters.regex("^admin_ban_prompt$") & admin)
async def cb_ban_prompt(client: Client, callback_query):
    admin_states[callback_query.from_user.id] = "ban"
    await _edit_admin(
        client, callback_query, Dead.ADMIN_BAN_PROMPT,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("⬅️ ʙᴀᴄᴋ", callback_data="admin_panel")]
        ]),
        title="🚫 Ban user",
    )


@Client.on_callback_query(filters.regex("^admin_unban_prompt$") & admin)
async def cb_unban_prompt(client: Client, callback_query):
    admin_states[callback_query.from_user.id] = "unban"
    await _edit_admin(
        client, callback_query, Dead.ADMIN_UNBAN_PROMPT,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("⬅️ ʙᴀᴄᴋ", callback_data="admin_panel")]
        ]),
        title="✅ Unban user",
    )


@Client.on_message(filters.private & admin)
async def handle_admin_states(client: Client, message: Message):
    user_id = message.from_user.id
    text = message.text.strip() if message.text else ""

    if text.lower() == "/cancel":
        if user_id in admin_states:
            del admin_states[user_id]
            return await uikit.reply(message, uikit.notice("✅ Action cancelled."))
        else:
            return await uikit.reply(message, uikit.notice("❌ Nothing to cancel."))

    if user_id not in admin_states:
        # Not in any state, continue normal propagation
        raise ContinuePropagation

    state = admin_states[user_id]

    # ── BAN ──
    if state == "ban":
        if not text:
            return await uikit.reply(message, uikit.notice("❌ Invalid text", "Please send a valid text message."))
        parts = text.split(maxsplit=1)
        if not parts[0].isdigit():
            return await uikit.reply(message, uikit.notice("❌ Invalid user ID", "Please send a numeric user ID."))

        target_id = int(parts[0])
        reason = parts[1] if len(parts) > 1 else "ɴᴏ ʀᴇᴀꜱᴏɴ ᴘʀᴏᴠɪᴅᴇᴅ"

        try:
            user = await client.get_users(target_id)
            user_mention = user.mention
        except:
            user_mention = f"<code>{target_id}</code>"

        await db.ban_data.update_one(
            {"_id": target_id},
            {"$set": {
                "ban_status.is_banned":  True,
                "ban_status.ban_reason": reason,
                "ban_status.banned_on":  date.today().isoformat()
            }},
            upsert=True
        )
        await message.reply(
            f"<b>🚫 ᴜꜱᴇʀ ʙᴀɴɴᴇᴅ ꜱᴜᴄᴄᴇꜱꜱꜰᴜʟʟʏ</b>\n\n"
            f"<b>• ᴜꜱᴇʀ: {user_mention}\n"
            f"⚡ ᴜꜱᴇʀ ɪᴅ: <code>{target_id}</code>\n"
            f"📝 ʀᴇᴀꜱᴏɴ: {reason}\n"
            f"📅 ʙᴀɴɴᴇᴅ ᴏɴ: {date.today().strftime('%d-%m-%Y')}</b>"
        )
        try:
            await client.send_message(
                chat_id=target_id,
                text=(
                    f"<b>🚫 ʏᴏᴜ ʜᴀᴠᴇ ʙᴇᴇɴ ʙᴀɴɴᴇᴅ</b>\n\n"
                    f"<blockquote><b>ʀᴇᴀꜱᴏɴ: {reason}\n"
                    f"ᴅᴀᴛᴇ: {date.today().strftime('%d-%m-%Y')}</b></blockquote>"
                ),
                reply_markup=(
                    InlineKeyboardMarkup(
                        [[InlineKeyboardButton("ᴄᴏɴᴛᴀᴄᴛ ᴀᴅᴍɪɴ", url=_admin_url())]]
                    ) if _admin_url() else None
                )
            )
        except:
            pass
        del admin_states[user_id]
        return

    # ── UNBAN ──
    elif state == "unban":
        if not text or not text.isdigit():
            return await uikit.reply(message, uikit.notice("❌ Invalid user ID", "Please send a numeric user ID."))

        target_id = int(text)
        try:
            user = await client.get_users(target_id)
            user_mention = user.mention
        except:
            user_mention = f"<code>{target_id}</code>"

        await db.ban_data.update_one(
            {"_id": target_id},
            {"$set": {
                "ban_status.is_banned":  False,
                "ban_status.ban_reason": "",
                "ban_status.banned_on":  None
            }}
        )
        await message.reply(
            f"<b>✅ ᴜꜱᴇʀ ᴜɴʙᴀɴɴᴇᴅ ꜱᴜᴄᴄᴇꜱꜱꜰᴜʟʟʏ</b>\n\n"
            f"<b>• ᴜꜱᴇʀ: {user_mention}\n"
            f"⚡ ᴜꜱᴇʀ ɪᴅ: <code>{target_id}</code>\n"
            f"📅 ᴜɴʙᴀɴɴᴇᴅ ᴏɴ: {date.today().strftime('%d-%m-%Y')}</b>"
        )
        try:
            await client.send_message(
                chat_id=target_id,
                text=(
                    "<b>✅ ʏᴏᴜ ʜᴀᴠᴇ ʙᴇᴇɴ ᴜɴʙᴀɴɴᴇᴅ</b>\n\n"
                    f"<blockquote><b>ʏᴏᴜ ᴄᴀɴ ɴᴏᴡ ᴜꜱᴇ ᴛʜᴇ ʙᴏᴛ ᴀɢᴀɪɴ!\n"
                    f"ᴅᴀᴛᴇ: {date.today().strftime('%d-%m-%Y')}</b></blockquote>"
                )
            )
        except:
            pass
        del admin_states[user_id]
        return

    # ── ADDCHNL ──
    elif state == "addchnl":
        import uikit

        async def _card(title, *sections, level=3):
            return await uikit.reply(message, uikit.panel(title, *sections, level=level), client=client)

        if not text:
            return await _card("➕ Add force-join channel",
                               uikit.note("Send the channel ID, for example -1001234567890."))

        parts = text.split()
        try:
            channel_id = int(parts[0])
        except ValueError:
            return await _card("⚠️ Invalid channel ID",
                               uikit.note("Send a number such as -1001234567890."))

        all_channels     = await db.show_channels()
        channel_ids_only = [cid if isinstance(cid, int) else cid[0] for cid in all_channels]
        if channel_id in channel_ids_only:
            try:
                chat = await client.get_chat(channel_id)
                name = uikit.esc(chat.title or str(channel_id))
            except Exception:
                name = uikit.esc(str(channel_id))
            del admin_states[user_id]
            return await _card("ℹ️ Already in the list",
                               uikit.kv([("Channel", name), ("ID", uikit.code(channel_id))]),
                               uikit.note("Change its mode from 📡 Force-join."))

        try:
            chat = await client.get_chat(channel_id)
            if chat.type != ChatType.CHANNEL:
                del admin_states[user_id]
                return await _card("⚠️ Not a channel",
                                   uikit.note("Only public or private channels can be added."))

            member = await client.get_chat_member(chat.id, "me")
            if member.status not in [ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER]:
                del admin_states[user_id]
                return await _card("⚠️ Bot is not an admin",
                                   uikit.note("Add the bot as an admin of that channel first."))

            try:
                link = await client.export_chat_invite_link(chat.id)
            except Exception:
                link = f"https://t.me/{chat.username}" if chat.username else None

            await db.add_fsub_channel(channel_id)
            name = uikit.esc(chat.title or str(channel_id))
            label = (f'<a href="{_html.escape(link, quote=True)}">{name}</a>' if link else name)
            await _card("✅ Force-join channel added",
                        uikit.kv([("Channel", label), ("ID", uikit.code(channel_id))]),
                        uikit.note("It starts OFF. Turn it on from 📡 Force-join."))
        except Exception as e:
            await uikit.reply(message, uikit.error_panel("Could not add the channel", e), client=client)

        del admin_states[user_id]
        return

    # ── DELCHNL ──
    elif state == "delchnl":
        import uikit

        async def _card(title, *sections, level=3):
            return await uikit.reply(message, uikit.panel(title, *sections, level=level), client=client)

        if not text:
            return await _card("➖ Remove force-join channel",
                               uikit.note("Send the channel ID to remove, or type all."))

        parts = text.split()
        all_channels = await db.show_channels()
        if parts[0].lower() == "all":
            if not all_channels:
                await _card("ℹ️ Nothing to remove", uikit.note("There are no force-join channels."))
            else:
                for ch_id in all_channels:
                    await db.remove_fsub_channel(ch_id)
                await _card("✅ All channels removed",
                            uikit.note(f"{len(all_channels)} force-join channel(s) were removed."))
            del admin_states[user_id]
            return

        try:
            ch_id = int(parts[0])
        except ValueError:
            await _card("⚠️ Invalid channel ID", uikit.note("Send a number such as -1001234567890."))
            del admin_states[user_id]
            return

        try:
            chat = await client.get_chat(ch_id)
            name = uikit.esc(chat.title or str(ch_id))
        except Exception:
            name = uikit.esc(str(ch_id))

        if ch_id in all_channels:
            await db.remove_fsub_channel(ch_id)
            await _card("✅ Channel removed",
                        uikit.kv([("Channel", name), ("ID", uikit.code(ch_id))]))
        else:
            await _card("ℹ️ Not in the list",
                        uikit.kv([("Channel", name), ("ID", uikit.code(ch_id))]),
                        uikit.note("Only channels in the force-join list can be removed."))

        del admin_states[user_id]
        return

    # ── BROADCAST ──
    elif state == "broadcast":
        del admin_states[user_id]

        users = await db.get_all_users()
        b_msg = await uikit.reply(message, uikit.notice("📢 Broadcast starting…"))
        success, failed = 0, 0
        start_time = time.time()

        async for user in users:
            try:
                await message.copy(chat_id=user["_id"])
                success += 1
            except FloodWait as e:
                await asyncio.sleep(e.value)
                await message.copy(chat_id=user["_id"])
                success += 1
            except Exception:
                failed += 1

        time_taken = round(time.time() - start_time, 2)
        await b_msg.edit_text(
            f"<b>📣 ʙʀᴏᴀᴅᴄᴀꜱᴛ ᴄᴏᴍᴘʟᴇᴛᴇᴅ!</b>\n\n"
            f"<b>✅ ꜱᴜᴄᴄᴇꜱꜱ:</b> <code>{success}</code>\n"
            f"<b>❌ ꜰᴀɪʟᴇᴅ:</b> <code>{failed}</code>\n"
            f"<b>⏱️ ᴛɪᴍᴇ ᴛᴀᴋᴇɴ:</b> <code>{time_taken}ꜱ</code>"
        )
        return

# ─────────────────────────────────────────────
#  Banned list callback
# ─────────────────────────────────────────────

@Client.on_callback_query(filters.regex("^admin_banned_list$") & admin)
async def cb_banned_list(client: Client, callback_query):
    await callback_query.answer()
    msg    = await uikit.reply(callback_query.message, uikit.notice("⏳ Please wait…"))
    cursor = db.ban_data.find({"ban_status.is_banned": True})
    lines  = []
    count  = 0

    async for user in cursor:
        count      += 1
        uid         = user['_id']
        reason      = user.get('ban_status', {}).get('ban_reason', 'ɴᴏ ʀᴇᴀꜱᴏɴ')
        banned_date = user.get('ban_status', {}).get('banned_on', 'ᴜɴᴋɴᴏᴡɴ')
        try:
            user_obj = await client.get_users(uid)
            name     = user_obj.mention
        except PeerIdInvalid:
            name = f"<code>{uid}</code>"
        except:
            name = f"<code>{uid}</code>"

        lines.append(
            f"<b>{count}. {name}\n"
            f"⚡ ɪᴅ: <code>{uid}</code>\n"
            f"📝 ʀᴇᴀꜱᴏɴ: {reason}\n"
            f"📅 ᴅᴀᴛᴇ: {banned_date}</b>\n"
        )

    back_btn = InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ ʙᴀᴄᴋ", callback_data="admin_panel")]])

    if not lines:
        await msg.edit(
            "<b><blockquote>✅ ɴᴏ ᴜꜱᴇʀ(ꜱ) ɪꜱ ᴄᴜʀʀᴇɴᴛʟʏ ʙᴀɴɴᴇᴅ</blockquote></b>",
            reply_markup=back_btn
        )
    else:
        banned_text = f"<b>🚫 ʙᴀɴɴᴇᴅ ᴜꜱᴇʀꜱ ʟɪꜱᴛ</b>\n\n{''.join(lines[:50])}"
        if len(lines) > 50:
            banned_text += f"\n...ᴀɴᴅ {len(lines) - 50} ᴍᴏʀᴇ"
        await msg.edit(banned_text, reply_markup=back_btn, parse_mode=ParseMode.HTML)

# ─────────────────────────────────────────────
#  Channel management callbacks  (was /addchnl, /delchnl, /listchnl)
# ─────────────────────────────────────────────

@Client.on_callback_query(filters.regex("^admin_addchnl_prompt$") & admin)
async def cb_addchnl_prompt(client: Client, callback_query):
    admin_states[callback_query.from_user.id] = "addchnl"
    await _edit_admin(
        client, callback_query, Dead.ADMIN_ADDCHNL_PROMPT,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("⬅️ ʙᴀᴄᴋ", callback_data="admin_panel")]
        ]),
        title="➕ Add force-sub channel",
    )


@Client.on_callback_query(filters.regex("^admin_delchnl_prompt$") & admin)
async def cb_delchnl_prompt(client: Client, callback_query):
    admin_states[callback_query.from_user.id] = "delchnl"
    await _edit_admin(
        client, callback_query, Dead.ADMIN_DELCHNL_PROMPT,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("⬅️ ʙᴀᴄᴋ", callback_data="admin_panel")]
        ]),
        title="➖ Delete force-sub channel",
    )


@Client.on_callback_query(filters.regex("^admin_listchnl$") & admin)
async def cb_listchnl(client: Client, callback_query):
    import uikit
    channels = await db.show_channels()
    if not channels:
        return await callback_query.answer("No force-join channels yet.", show_alert=True)

    rows = []
    for ch_id in channels:
        try:
            chat = await client.get_chat(ch_id)
        except Exception:
            rows.append(("Unavailable", uikit.code(ch_id)))
            continue
        # A missing invite link must not hide a channel that does exist.
        link = chat.invite_link
        if not link:
            try:
                link = await client.export_chat_invite_link(chat.id)
            except Exception:
                link = None
        name = uikit.esc(chat.title or str(ch_id))
        label = f'<a href="{_html.escape(link, quote=True)}">{name}</a>' if link else name
        rows.append((label, uikit.code(ch_id)))

    body = uikit.kv(rows)
    await _edit_admin(
        client, callback_query, body,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("⬅️ Back", callback_data="fsub_mode")],
            [InlineKeyboardButton("🏠 Dashboard", callback_data="admin_panel")],
        ]),
        title="📜 Force-join channels",
    )


# ─────────────────────────────────────────────
#  Broadcast callback
# ─────────────────────────────────────────────

@Client.on_callback_query(filters.regex("^admin_broadcast$") & admin)
async def cb_broadcast_prompt(client: Client, callback_query):
    admin_states[callback_query.from_user.id] = "broadcast"
    await _edit_admin(
        client, callback_query, Dead.ADMIN_BROADCAST_PROMPT,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("⬅️ ʙᴀᴄᴋ", callback_data="admin_panel")]
        ]),
        title="📢 Broadcast",
    )


