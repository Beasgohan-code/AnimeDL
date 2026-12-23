from wzgram import Client, filters
from wzgram.enums import ParseMode
from wzgram.types import InlineKeyboardMarkup
from animedl.button import Button as InlineKeyboardButton
import asyncio
import re

from animedl.core.database import db
from animedl.core.images import get_random_image
from animedl.scraper.search import search_anime
from animedl.scraper.animedltv import AnimeTVDownloader
from animedl.core.state import current_urls, user_search_results, user_search_queries
from animedl.scraper import catalog
from animedl.telegram.download import _handle_download
from animedl.telegram.adult import adult_allowed
from config import OWNER_ID, TARGET_CHAT_ID


def _esc_query(value: str) -> str:
    """HTML-escape + length-limit a user query for display in a caption."""
    import html as _h
    return _h.escape((value or "").strip())[:80]

@Client.on_message(filters.private & filters.text & ~filters.regex(r"^/"))
async def handle_url(client: Client, message):
    url = message.text.strip()

    # --- Access Control ---
    is_admin = await db.is_admin(message.from_user.id)
    if message.from_user.id != OWNER_ID and not is_admin:
        return await message.reply("<blockquote>❌ <b>ᴏɴʟʏ ᴀᴜᴛʜᴏʀɪᴢᴇᴅ ᴀᴅᴍɪɴɪꜱᴛʀᴀᴛᴏʀꜱ ᴄᴀɴ ꜱᴇᴀʀᴄʜ ᴏʀ ᴅᴏᴡɴʟᴏᴀᴅ ᴀɴɪᴍᴇ.</b>\n\nᴄᴏɴᴛᴀᴄᴛ ᴛʜᴇ ᴏᴡɴᴇʀ ɪғ ʏᴏᴜ ᴛʜɪɴᴋ ᴛʜɪꜱ ɪꜱ ᴀ ᴍɪꜱᴛᴀᴋᴇ.</blockquote>", parse_mode=ParseMode.HTML)

    is_animetsu = "animetsu.live" in url.lower() or "animetsu.bz" in url.lower()
    from anime_sources import is_provider_url
    is_provider_link = is_provider_url(url)

    if "hianime" not in url.lower() and "animedl" not in url.lower() and "aniwatchtv.to" not in url.lower() and not is_animetsu and not is_provider_link:
        # Treat as a search query
        status_msg = await client.send_photo(
            message.chat.id,
            photo=get_random_image(),
            caption=(
                "<blockquote>🔍 <b>ꜱᴇᴀʀᴄʜɪɴɢ ᴀɴɪᴍᴇ, ᴘʟᴇᴀꜱᴇ ᴡᴀɪᴛ…</b>\n"
                f"ᴍᴜʟᴛɪ-ꜱᴏᴜʀᴄᴇ ʀᴀᴄᴇ · <code>{_esc_query(url)}</code></blockquote>"
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("❌ ᴄᴀɴᴄᴇʟ", callback_data="adl_cancel")]]
            ),
        )
        active_source = await db.get_user_setting(0, "active_source", "all")
        valid_keys = {row["key"] for row in catalog.source_rows()}
        keys = None if active_source in (None, "", "all") else [active_source]
        if keys and not set(keys) & valid_keys:
            keys = None
        adult = await adult_allowed(message.from_user.id)
        results = await catalog.search_all(url, keys=keys, allow_adult=adult)
        results = results[:50]
        tried = [(active_source, f"{len(results)} found")]
        user_search_queries[message.from_user.id] = url
        if not results:
            tried_line = " · ".join(
                f"{s}: {o}" for s, o in tried
            )
            import html as _html
            await status_msg.edit_caption(
                "<blockquote>❌ <b>ɴᴏ ᴀɴɪᴍᴇ ғᴏᴜɴᴅ ғᴏʀ ʏᴏᴜʀ ǫᴜᴇʀʏ.</b></blockquote>\n"
                f"<blockquote>🔎 ꜱᴏᴜʀᴄᴇs ᴛʀɪᴇᴅ: {_html.escape(tried_line)}\n\n"
                "💡 ᴛʜᴇ sɪᴛᴇs ᴍᴀʏ ʙᴇ ʙʟᴏᴄᴋɪɴɢ ᴛʜɪs sᴇʀᴠᴇʀ's ɪᴘ ᴏʀ ᴅᴏᴡɴ ʀɪɢʜᴛ ɴᴏᴡ.\n"
                "ʀᴇᴛʀʏ ɪɴ ᴀ ᴍɪɴᴜᴛᴇ ᴏʀ ᴄʜᴀɴɢᴇ ᴛʜᴇ ꜱᴏᴜʀᴄᴇ ɪɴ /ꜱᴇᴛᴛɪɴɢꜱ.</blockquote>",
                parse_mode=ParseMode.HTML,
                # A dead end needs a way out: retry in place, or open settings.
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🔁 ʀᴇᴛʀʏ", callback_data=f"retry_search_{message.id}")],
                    [InlineKeyboardButton("⚙️ ꜱᴏᴜʀᴄᴇ ꜱᴇᴛᴛɪɴɢꜱ", callback_data="settings_menu")],
                ]),
            )
            # Remember the failed query so the retry button can replay it.
            try:
                from animedl.core.state import pending_queries
                pending_queries[message.from_user.id] = (url, message.chat.id)
            except Exception:
                pass
            return

        user_search_results[message.from_user.id] = results
        served_by = "AnimeDL catalog" if active_source == "all" else active_source

        buttons = []
        for _idx, res in enumerate(results):
            # Index, not the provider id. Provider ids like
            # "animetsu:long-slug-2024-season-2" push `anime_<id>` past
            # Telegram's 64-byte callback_data limit, and truncating the middle
            # of an id made the button look up an anime that does not exist —
            # the tap then failed with "no episodes found". The result list is
            # already stored per user, so the index is all we need.
            cb_data = f"anime_ix_{_idx}"
            # Titles are user/source-controlled: escape before they go into an
            # HTML caption, or a title containing "<" makes Telegram reject it.
            label = f"{_esc_query(res['title'])} ({_esc_query(res['type'])})"
            buttons.append([InlineKeyboardButton(label, callback_data=cb_data)])

        buttons.append([InlineKeyboardButton("❌ ᴄʟᴏꜱᴇ", callback_data="adl_cancel")])

        keyboard = InlineKeyboardMarkup(buttons)
        await status_msg.edit_caption(
            caption=f"<blockquote>📺 <b>ꜱᴇᴀʀᴄʜ ʀᴇꜱᴜʟᴛꜱ:</b>\nꜱᴇʀᴠᴇᴅ ʙʏ: {served_by}</blockquote>",
            reply_markup=keyboard,
            parse_mode=ParseMode.HTML
        )
        return

    is_episode = "ep=" in url or "episode-" in url or (is_animetsu and "/watch/" in url) or (
        is_provider_link and ("allanime://" in url.lower() or "://" in url)
    )

    if is_episode:
        from animedl.telegram.pages import post_to_main_channel
        status_msg = await client.send_photo(
            message.chat.id,
            photo=get_random_image(),
            caption="<blockquote>🔄 <b>ᴘʀᴇᴘᴀʀɪɴɢ ᴅᴏᴡɴʟᴏᴀᴅ...</b></blockquote>",
            parse_mode=ParseMode.HTML
        )
        target_chat = int(TARGET_CHAT_ID) if TARGET_CHAT_ID else message.chat.id
        uploaded_msgs, _ = await _handle_download(
            client, message, url, status_msg, is_playlist=False, quality="all",
            chat_id=target_chat, allow_adult=await adult_allowed(message.from_user.id),
        )

        if uploaded_msgs:
            quality_map = {}
            for msg in uploaded_msgs:
                match = re.search(r'\[(\d+p)\]', msg.caption or "")
                if match:
                    quality_map[match.group(1)] = msg.id
                else:
                    quality_map["Auto"] = msg.id

            await post_to_main_channel(client, url, uploaded_msgs, quality_map)
    else:
        active_source = await db.get_user_setting(0, "active_source", "hianime")
        if is_animetsu:
            from animedl.scraper.animetsu import AnimetsuScraper
            entries = await asyncio.to_thread(AnimetsuScraper().list_episodes, url)
        else:
            entries = await asyncio.to_thread(AnimeTVDownloader().list_episodes, url)

        if not entries:
            await client.send_photo(
                message.chat.id,
                photo=get_random_image(),
                caption="<blockquote>❌ <b>ғᴀɪʟᴇᴅ ᴛᴏ ғᴇᴛᴄʜ ᴇᴘɪꜱᴏᴅᴇꜱ.</b></blockquote>",
                parse_mode=ParseMode.HTML
            )
            return

        count = len(entries)
        anime_title = entries[0].get('title', 'Unknown') if entries else 'Unknown'

        text = f"<blockquote>📺 <b>ᴀɴɪᴍᴇ:</b> {anime_title}\n"
        text += f"📼 <b>ᴛᴏᴛᴀʟ ᴇᴘɪꜱᴏᴅᴇꜱ:</b> {count}\n\n"
        text += "<b>ᴇᴘɪꜱᴏᴅᴇꜱ:</b>\n"
        for idx, entry in enumerate(entries, 1):
            ep_title = entry.get('title', f'Episode {idx}')
            text += f" {idx}. {ep_title}\n"
        text += "</blockquote>"

        await client.send_photo(
            message.chat.id,
            photo=get_random_image(),
            caption=text,
            parse_mode=ParseMode.HTML
        )

        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("📥 ᴅᴏᴡɴʟᴏᴀᴅ ᴀʟʟ", callback_data="download_all_opts")],
            [InlineKeyboardButton("❌ ᴄᴀɴᴄᴇʟ", callback_data="adl_cancel")]
        ])
        await message.reply("<blockquote>ᴄʜᴏᴏꜱᴇ ᴀɴ ᴏᴘᴛɪᴏɴ:</blockquote>", reply_markup=keyboard, parse_mode=ParseMode.HTML)

        current_urls[message.from_user.id] = url
