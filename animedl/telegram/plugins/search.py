from wzgram import Client, filters
from wzgram.enums import ParseMode
from animedl import ui
from animedl.telegram.rich_cards import (
    download_status_card, esc, result_keyboard, search_card, show_card,
)
from richgram import rich_thinking
import asyncio
import re

from animedl.core.database import db
from animedl.scraper.search import search_anime
from animedl.scraper.animedltv import AnimeTVDownloader
from animedl.core.state import (
    current_urls, user_episodes, user_search_results, user_search_queries,
)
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
        searching_card = (
            ui.head("🔍 Searching anime", level=3)
            + ui.note(
                f"Multi-source race · <code>{_esc_query(url)}</code><br>"
                "The best available sources will appear here."
            )
            + rich_thinking()
        )
        status_msg = await show_card(
            client, message, searching_card,
            ui.kb([ui.btn("Cancel", "adl_cancel", icon="❌", color="danger")]),
        )
        if status_msg is None:
            return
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
            empty_card = (
                ui.head("❌ No anime found", level=3)
                + ui.note(
                    f"Query: <code>{_esc_query(url)}</code><br>"
                    f"Sources tried: {_html.escape(tried_line)}"
                )
                + ui.details(
                    "💡 What to try",
                    ui.note("The sites may be blocking this server or temporarily down. Retry in a minute or change the source in /settings."),
                )
                + rich_thinking()
            )
            await show_card(
                client, status_msg, empty_card,
                ui.kb([
                    [ui.btn("Retry", f"retry_search_{message.id}", icon="🔁", color="primary")],
                    [ui.btn("Source settings", "settings_menu", icon="⚙️", color="primary")],
                ]),
                edit=True,
            )
            # Remember the failed query so the retry button can replay it.
            try:
                from animedl.core.state import pending_queries
                pending_queries[message.from_user.id] = (url, message.chat.id)
            except Exception:
                pass
            return

        user_search_results[message.from_user.id] = results
        # Result buttons retain global indexes: existing anime_ix_* callbacks
        # resolve them against this per-user, bounded result list.
        keyboard = result_keyboard(results)
        updated = await show_card(
            client, status_msg, search_card(url, results), keyboard, edit=True
        )
        if updated is None:
            # Richgram is preferred, but classic Telegram must retain the same
            # global indexes and safely escaped result titles.
            buttons = []
            for index, res in enumerate(results):
                label = f"{_esc_query(res['title'])} ({esc(res['type'])})"
                buttons.append([ui.btn(label, f"anime_ix_{index}")])
            buttons.append([ui.btn("Close", "adl_cancel", icon="❌", color="danger")])
            await status_msg.edit_text(
                text=ui.note(f"Search results for <code>{_esc_query(url)}</code>"),
                parse_mode=ParseMode.HTML, reply_markup=ui.kb(buttons),
            )
        return

    is_episode = "ep=" in url or "episode-" in url or (is_animetsu and "/watch/" in url) or (
        is_provider_link and ("allanime://" in url.lower() or "://" in url)
    )

    if is_episode:
        from animedl.telegram.pages import post_to_main_channel
        status_msg = await show_card(
            client, message,
            download_status_card("<blockquote>🔄 <b>Preparing download...</b></blockquote>")
            + rich_thinking(),
        )
        if status_msg is None:
            return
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
            await show_card(
                client, message,
                download_status_card("<blockquote>❌ <b>Could not fetch episodes.</b></blockquote>"),
                ui.kb([[ui.btn("Back", "start", icon="⬅️")]]),
            )
            return

        count = len(entries)
        anime_title = entries[0].get('title', 'Unknown') if entries else 'Unknown'
        episode_rows = []
        for index, entry in enumerate(entries, 1):
            row = dict(entry)
            number = str(row.get('ep_number') or row.get('number') or index)
            row['ep_number'] = number
            row['number'] = number
            row.setdefault('title', f'Episode {number}')
            episode_rows.append(row)
        user_episodes[message.from_user.id] = {
            'title': anime_title,
            'anime_title': anime_title,
            'episodes': episode_rows,
            'url': url,
            'page': 0,
            'adult': bool(catalog.is_adult_url(url)),
        }
        rows = [(esc(anime_title), f"{count} episode(s)")]
        for idx, entry in enumerate(entries[:40], 1):
            ep_title = entry.get('title', f'Episode {idx}')
            rows.append((f"{idx}. {esc(ep_title)}", esc(entry.get('type') or "")))
        card = (
            ui.head("📺 Anime episodes", level=3)
            + ui.note(f"<b>{count}</b> episode(s) found — choose a download option below.")
            + ui.kv(rows)
            + rich_thinking()
        )
        keyboard = ui.kb([
            [
                ui.btn("Browse episodes", "ep_0", icon="📺", color="primary"),
                ui.btn("Download all", "download_all_opts", icon="📥", color="success"),
            ],
            [ui.btn("Cancel", "adl_cancel", icon="❌", color="danger")],
        ])
        await show_card(client, message, card, keyboard)

        current_urls[message.from_user.id] = url
