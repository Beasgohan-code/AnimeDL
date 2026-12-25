from wzgram import Client, filters
from wzgram.enums import ParseMode, ChatMemberStatus
from wzgram.types import InlineKeyboardMarkup, ChatMemberUpdated, LinkPreviewOptions
from animedl.button import Button as InlineKeyboardButton
from config import *
from animedl.core.database import db
from .admin import admin
import re
import uikit
from animedl.telegram.rich_cards import show_card

# ─────────────────────────────────────────────
#  Force-join hub (admin panel → 📡 Force-join)
#
#  Every callback here is admin-only.  Before this, the per-channel toggle
#  callbacks had no admin check, so any user who crafted the callback data
#  could switch force-join on or off.
# ─────────────────────────────────────────────

_TOGGLE_RE = re.compile(r"^rfs_toggle_(-?\d+)_(on|off)$")


async def _channel_rows(client, channels):
    """(channel_id, raw title, mode) for every configured force-join channel.

    The raw title is used for button labels (plain text); cards escape it.
    """
    rows = []
    for ch_id in channels:
        mode = await db.get_channel_mode(ch_id)
        try:
            chat = await client.get_chat(ch_id)
            title = chat.title or str(ch_id)
        except Exception:
            title = f"Unavailable ({ch_id})"
        rows.append((ch_id, title, mode))
    return rows


async def fsub_hub(client):
    """Return (card_html, markup) for the force-join screen."""
    channels = await db.show_channels()
    rows = await _channel_rows(client, channels)
    enforced = sum(1 for _, _, mode in rows if mode == "on")

    body = uikit.kv([
        ("Channels", uikit.code(len(rows))),
        ("Enforced", uikit.code(f"{enforced} of {len(rows)}")),
    ])
    body += uikit.note(
        "🟢 ON: members must join the channel before they can use the bot.\n"
        "🔴 OFF: the channel stays listed but is not enforced."
    )
    if not FSUB_ENABLED:
        body += uikit.note(
            "⚠️ Enforcement is switched off at the server (FSUB_ENABLED is not true). "
            "ON toggles will not block anyone until it is set to true and the bot restarts."
        )
    buttons = []
    if rows:
        body += uikit.heading("📡 Channels", level=4)
        body += uikit.kv([
            (f"{'🟢' if mode == 'on' else '🔴'} {uikit.esc(title)}",
             uikit.code(f"{'ON' if mode == 'on' else 'OFF'} · {ch_id}"))
            for ch_id, title, mode in rows
        ])
        for ch_id, title, mode in rows:
            new_mode = "off" if mode == "on" else "on"
            short = title[:22]
            label = (f"🔴 Turn OFF · {short}" if mode == "on"
                     else f"🟢 Turn ON · {short}")
            buttons.append([InlineKeyboardButton(label, callback_data=f"rfs_toggle_{ch_id}_{new_mode}")])
    else:
        body += uikit.note("No force-join channels yet. Add one to start enforcing.")

    buttons.append([
        InlineKeyboardButton("➕ Add channel", callback_data="admin_addchnl_prompt"),
        InlineKeyboardButton("➖ Remove channel", callback_data="admin_delchnl_prompt"),
    ])
    buttons.append([InlineKeyboardButton("📜 List channels", callback_data="admin_listchnl")])
    buttons.append([InlineKeyboardButton("⬅️ Dashboard", callback_data="admin_panel")])
    return uikit.panel("📡 Force-join", body, level=3), InlineKeyboardMarkup(buttons)


@Client.on_callback_query(filters.regex("^fsub_mode$") & admin)
async def cb_fsub_mode(client: Client, callback_query):
    html_text, markup = await fsub_hub(client)
    await show_card(client, callback_query, html_text, markup)


@Client.on_callback_query(filters.regex("^fsub_back$") & admin)
async def cb_fsub_back(client: Client, callback_query):
    html_text, markup = await fsub_hub(client)
    await show_card(client, callback_query, html_text, markup)


# Older buttons pointed at a per-channel screen; it is now the hub itself.
@Client.on_callback_query(filters.regex(r"^rfs_ch_") & admin)
async def cb_rfs_channel(client: Client, callback_query):
    html_text, markup = await fsub_hub(client)
    await show_card(client, callback_query, html_text, markup)


@Client.on_callback_query(filters.regex(r"^rfs_toggle_") & admin)
async def cb_rfs_toggle(client: Client, callback_query):
    match = _TOGGLE_RE.match(callback_query.data or "")
    if not match:
        return await callback_query.answer("Unknown action", show_alert=True)
    cid, mode = int(match.group(1)), match.group(2)

    # Only channels already in the force-join list can be changed.
    if cid not in await db.show_channels():
        return await callback_query.answer("That channel is not in the force-join list.", show_alert=True)
    if getattr(db, "fsub_data", None) is None:
        return await callback_query.answer("Force-join needs MongoDB; try again later.", show_alert=True)

    await db.set_channel_mode(cid, mode)
    await callback_query.answer(f"Force-join {'ON' if mode == 'on' else 'OFF'}")
    html_text, markup = await fsub_hub(client)
    await show_card(client, callback_query, html_text, markup)


# ─────────────────────────────────────────────
#  Chat member events
# ─────────────────────────────────────────────

@Client.on_chat_member_updated()
async def handle_chat_members(client, chat_member_updated: ChatMemberUpdated):
    chat_id     = chat_member_updated.chat.id
    old_member  = chat_member_updated.old_chat_member

    if not old_member:
        return

    user_id = old_member.user.id

    if old_member.status == ChatMemberStatus.MEMBER:
        if await db.req_user_exist(chat_id, user_id):
            await db.del_req_user(chat_id, user_id)


@Client.on_chat_join_request()
async def handle_join_request(client, chat_join_request):
    chat_id      = chat_join_request.chat.id
    user_id      = chat_join_request.from_user.id
    all_channels = await db.show_channels()

    if chat_id in all_channels:
        if not await db.req_user_exist(chat_id, user_id):
            await db.req_user(chat_id, user_id)
