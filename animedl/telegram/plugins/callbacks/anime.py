import asyncio
import logging
import re
import time
from wzgram import Client, filters
from wzgram.enums import ParseMode, ChatType
from wzgram.errors import MessageNotModified
from wzgram.types import InlineKeyboardMarkup
from animedl.button import Button as InlineKeyboardButton
from animedl import ui
from animedl.telegram.rich_cards import (
    download_status_card, result_details_keyboard, result_details_pages,
    result_keyboard, search_card, show_card,
)
from richgram import rich_caption, rich_thinking

from animedl.core.state import (
    user_episodes, user_search_results, user_search_pages, user_range_data,
    user_watch_next, user_ani_search,
)
from animedl.core.database import db
from animedl.core.images import get_random_image
from config import *
from .helpers import check_fsub, send_fsub_prompt
from animedl.telegram.adult import adult_allowed

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────
#  Anime select & episode pagination
# ─────────────────────────────────────────────

def _safe_index(data: str, part: int = 1):
    """Parse an integer out of callback_data without raising.

    Callback payloads are user-visible state that can outlive the session they
    were minted in (an old message still in chat, a re-tapped keyboard). A bare
    `int(data.split("_")[1])` raised inside the handler and the user only saw
    the generic "something went wrong" — a silently dead button.
    """
    try:
        return int(str(data).split("_")[part])
    except (IndexError, ValueError, TypeError):
        return None


def _esc(value) -> str:
    """HTML-escape a source-supplied string before it enters a caption."""
    import html as _h
    return _h.escape(str(value or "").strip(), quote=False)[:80]


async def _load_result_details(row: dict, can_adult: bool) -> dict:
    """Best-effort enrichment for the details card, never a required download."""
    from animedl.scraper import catalog

    anime_id = str(row.get("id") or "")
    if not anime_id:
        return {}
    if row.get("catalog"):
        return await catalog.series(anime_id, allow_adult=can_adult) or {}

    provider = str(row.get("provider") or "")
    if not provider and ":" in anime_id:
        provider = anime_id.split(":", 1)[0]
    if provider and ":" in anime_id:
        from anime_sources import get_provider_details

        _provider_id, provider_anime_id = anime_id.split(":", 1)
        return await asyncio.get_running_loop().run_in_executor(
            None,
            lambda: get_provider_details(
                provider,
                provider_anime_id,
                title=row.get("title") or "",
                cover=row.get("cover") or row.get("image") or "",
                url=row.get("url") or row.get("canonical") or "",
            ),
        )

    # Legacy rows do not always carry a provider marker.  Try the catalog
    # facade, but the details card still works with the original row if this
    # optional enrichment fails.
    return await catalog.series(anime_id, allow_adult=can_adult) or {}


async def show_result_details(client: Client, callback_query, data: str):
    """Open full details for exactly the result referenced by the callback."""
    user_id = callback_query.from_user.id
    results = user_search_results.get(user_id) or []
    prefix = "anime_details_ix_"
    parts = data[len(prefix):].split("_") if data.startswith(prefix) else []
    try:
        if len(parts) not in (1, 2):
            raise ValueError
        index = int(parts[0])
        page = int(parts[1]) if len(parts) == 2 else 0
        if index < 0 or page < 0:
            raise ValueError
    except (TypeError, ValueError):
        index, page = -1, 0
    if not 0 <= index < len(results) or not isinstance(results[index], dict):
        await callback_query.answer("❌ This result list expired. Search again.", show_alert=True)
        return

    row = results[index]
    from animedl.scraper import catalog
    is_adult = bool(
        row.get("adult")
        or catalog.is_adult_id(str(row.get("id") or ""))
        or catalog.is_adult_url(str(row.get("url") or ""))
        or catalog.is_adult_url(str(row.get("canonical") or ""))
    )
    can_adult = await adult_allowed(user_id)
    if is_adult and not can_adult:
        await callback_query.answer(
            "🔞 18+ sources require Premium and /usettings opt-in.", show_alert=True
        )
        return

    from animedl.core.state import user_result_details

    cache_key = f"{user_id}:{index}"
    cached = user_result_details.get(cache_key)
    if cached and cached.get("row_id") == str(row.get("id")) and cached.get("row") == row:
        detail_row, info, enrichment_failed = cached["row"], cached["info"], False
    else:
        try:
            await callback_query.answer("Loading full details…")
        except Exception:
            pass
        try:
            info = await asyncio.wait_for(_load_result_details(row, can_adult), timeout=15)
            enrichment_failed = False
        except Exception:
            # Search results remain useful during provider outages.  Show every
            # field the search returned instead of leaving a dead/loading card.
            info, enrichment_failed = {}, True
        detail_row = row
        if not enrichment_failed:
            user_result_details[cache_key] = {
                "row_id": str(row.get("id")), "row": row, "info": info,
            }

    notice = (
        "Extra source metadata is temporarily unavailable; "
        "showing all details returned by search."
        if enrichment_failed else None
    )
    pages = result_details_pages(detail_row, info, notice=notice)
    page = min(page, len(pages) - 1)
    from animedl.core.result_details import merge_result, safe_http_url
    details_data = merge_result(detail_row, info)
    cover = ""
    for key in ("cover", "cover_url", "poster", "thumbnail", "thumb", "image"):
        cover = safe_http_url(details_data.get(key))
        if cover:
            break
    return await show_card(
        client, callback_query, pages[page],
        result_details_keyboard(index, detail_row, page, len(pages), info=info),
        picture=safe_http_url(cover) or None,
    )


@Client.on_callback_query(filters.regex("^anime_"))
async def on_anime_select(client: Client, callback_query):
    if not await check_fsub(client, callback_query.from_user.id):
        await callback_query.answer("🔒 ᴘʟᴇᴀꜱᴇ ᴊᴏɪɴ ᴛʜᴇ ᴄʜᴀɴɴᴇʟ ꜰɪʀꜱᴛ!", show_alert=True)
        return await send_fsub_prompt(client, callback_query.message)

    data = callback_query.data

    if data.startswith("anime_details_ix_"):
        return await show_result_details(client, callback_query, data)

    # Resolve the tapped result. New keyboards carry `anime_ix_<index>` because
    # a long provider id ("animetsu:<slug>-2024-season-2") does not fit
    # Telegram's 64-byte callback_data limit and truncating it made the tap look
    # up an anime that does not exist. Older messages still carry `anime_<id>`,
    # so both forms are understood.
    results = user_search_results.get(callback_query.from_user.id) or []
    selected_result = None
    if data.startswith("anime_ix_"):
        try:
            index = int(data[len("anime_ix_"):])
        except ValueError:
            await callback_query.answer("❌ This result list expired. Search again.",
                                        show_alert=True)
            return
        if not (0 <= index < len(results)):
            await callback_query.answer("❌ This result list expired. Search again.",
                                        show_alert=True)
            return
        selected_result = results[index]
        anime_id = selected_result.get("id")
        if not anime_id:
            await callback_query.answer("❌ This result is no longer available.",
                                        show_alert=True)
            return
    else:
        parts = data.split("_")
        if len(parts) < 2 or not parts[1]:
            await callback_query.answer("❌ Unknown selection.", show_alert=True)
            return
        anime_id = parts[1]

    user_id = callback_query.from_user.id
    from animedl.scraper import catalog
    can_adult = await adult_allowed(user_id)
    # Check the source-qualified id as well as the result marker.  This covers
    # old callbacks and favorites whose original result metadata is gone.
    is_adult = bool(
        (selected_result and selected_result.get("adult"))
        or catalog.is_adult_id(str(anime_id))
    )
    # Search results and saved favorites must obey the same effective 18+
    # permission as a fresh search.  In particular, a global master switch is
    # not enough for a regular user: Premium plus the user's opt-in is required.
    if is_adult and not can_adult:
        await callback_query.answer("🔞 18+ sources require Premium and /usettings opt-in.", show_alert=True)
        return

    # New catalog results carry an explicit marker. Resolve their series and
    # episode URLs through the same facade used by the download monitor.
    if selected_result and selected_result.get("catalog"):
        info = await catalog.series(str(anime_id), allow_adult=can_adult)
        entries = []
        for index, item in enumerate((info or {}).get("episodes") or [], 1):
            number = str(item.get("num") or index)
            entries.append({
                **item,
                "title": item.get("title") or f"Episode {number}",
                "url": catalog.catalog_url(str(anime_id), number),
                "ep_number": number,
                "ep_id": number,
                "series_title": (info or {}).get("title") or selected_result.get("title"),
            })
        if not entries:
            await callback_query.answer("❌ ɴᴏ ᴇᴘɪꜱᴏᴅᴇꜱ ꜰᴏᴜɴᴅ.")
            return
        cover = (info or {}).get("cover") or selected_result.get("cover") or ""
        for item in entries:
            if not item.get("thumbnail"):
                item["thumbnail"] = cover
        user_episodes[callback_query.from_user.id] = {
            "title": (info or {}).get("title") or selected_result.get("title") or str(anime_id),
            "anime_title": selected_result.get("title"),
            "episodes": entries,
            "url": catalog.catalog_series_url(str(anime_id)),
            "sid": str(anime_id),
            "cover": cover,
            "adult": bool(is_adult or selected_result.get("adult") or (info or {}).get("adult")),
            "page": 0,
        }
        return await show_episodes_page(client, callback_query, 0)

    # ── Multi-source engine: namespaced ids look like "hianime:slug" ──
    if ":" in anime_id:
        provider_id, provider_anime_id = anime_id.split(":", 1)
        try:
            from anime_sources import get_provider_details, get_provider
            provider = get_provider(provider_id)
        except Exception:
            await callback_query.answer("❌ Unknown source.", show_alert=True)
            return
        url = f"{provider_id}:{provider_anime_id}"
        _show = selected_result or next(
            (r for r in (user_search_results.get(callback_query.from_user.id) or [])
             if r.get("id") == anime_id), {}
        )
        # Fetch the complete series record, not just the episode list.  The
        # provider helper normalizes both dataclass and dictionary episodes.
        info = await client.loop.run_in_executor(
            None,
            lambda: get_provider_details(
                provider_id,
                provider_anime_id,
                title=_show.get("title") or "",
                cover=_show.get("cover") or _show.get("image") or "",
                url=_show.get("url") or _show.get("canonical") or "",
            ),
        )
        entries = info.get("episodes") or []
        if not entries:
            await callback_query.answer("❌ ɴᴏ ᴇᴘɪꜱᴏᴅᴇꜱ ғᴏᴜɴᴅ.")
            return
        # keep the human show title for downloads: the engine's filename and
        # cross-source recovery both need it when the source's own API is
        # throttled (v4.19.1 — allanime rate-limit outage)
        cover = info.get("cover") or _show.get("cover") or _show.get("image") or ""
        for item in entries:
            if not item.get("thumbnail"):
                item["thumbnail"] = cover
        user_episodes[callback_query.from_user.id] = {
            "title": info.get("title") or entries[0].get("title", provider.name),
            "anime_title": info.get("title") or _show.get("title") or None,
            "episodes": entries,
            "url": url,
            "cover": cover,
            "adult": bool(is_adult or _show.get("adult") or getattr(provider, "adult", False)),
            "page": 0,
        }
        return await show_episodes_page(client, callback_query, 0)

    active_source = await db.get_user_setting(callback_query.from_user.id, "active_source", None)
    if active_source is None:
        active_source = await db.get_user_setting(0, "active_source", "hianime")
    if active_source == "animetsu":
        url = f"https://animetsu.live/anime/{anime_id}"
        from animedl.scraper.animetsu import AnimetsuScraper
        downloader = AnimetsuScraper()
        from anime_sources.base import cached_episodes
        entries = await client.loop.run_in_executor(
            None, lambda: cached_episodes(
                f"list:animetsu:{anime_id}", downloader.list_episodes, anime_id))
    else:
        url = f"https://aniwatchtv.to/watch/{anime_id}"
        from animedl.scraper.animedltv import AnimeTVDownloader
        downloader = AnimeTVDownloader()
        from anime_sources.base import cached_episodes
        entries = await client.loop.run_in_executor(
            None, lambda: cached_episodes(f"list:aniwatchtv:{url}", downloader.list_episodes, url))

    if not entries:
        await callback_query.answer("❌ ɴᴏ ᴇᴘɪꜱᴏᴅᴇꜱ ꜰᴏᴜɴᴅ.")
        return

    _selected = next((r for r in (user_search_results.get(callback_query.from_user.id) or [])
                      if r.get('id') == anime_id), {})
    _cover = _selected.get('cover') or _selected.get('image') or ''
    for _entry in entries:
        if not _entry.get('thumbnail'):
            _entry['thumbnail'] = _cover
    user_episodes[callback_query.from_user.id] = {
        'title':    entries[0].get('title', 'ᴜɴᴋɴᴏᴡɴ'),
        'anime_title': _selected.get('title'),
        'episodes': entries,
        'url':      url,
        'cover':    _cover,
        'adult':    bool(is_adult),
        'page':     0
    }
    await show_episodes_page(client, callback_query, 0)


async def show_episodes_page(client, callback_query, page):
    user_id = callback_query.from_user.id
    data    = user_episodes.get(user_id)
    if not data:
        return

    entries         = data['episodes']
    start           = page * 20
    end             = start + 20
    current_entries = entries[start:end]

    buttons = []
    for i, entry in enumerate(current_entries):
        ep_idx = start + i
        buttons.append([InlineKeyboardButton(f"ᴇᴘɪꜱᴏᴅᴇ {ep_idx+1}", callback_data=f"ep_{ep_idx}")])

    nav_row = []
    if page > 0:
        nav_row.append(InlineKeyboardButton("⬅️ ᴘʀᴇᴠ", callback_data=f"eps_page_{page-1}"))
    if end < len(entries):
        nav_row.append(InlineKeyboardButton("ɴᴇxᴛ ➡️", callback_data=f"eps_page_{page+1}"))

    jump_row = []
    if page >= 5:
        jump_row.append(InlineKeyboardButton("⏪ -100 ᴇᴘꜱ", callback_data=f"eps_page_{page-5}"))
    if (page + 5) * 20 < len(entries):
        jump_row.append(InlineKeyboardButton("+100 ᴇᴘꜱ ⏩", callback_data=f"eps_page_{page+5}"))

    if nav_row:
        buttons.append(nav_row)
    if jump_row:
        buttons.append(jump_row)

    # Add Favorite button (Admin Only)
    user_id = callback_query.from_user.id
    is_admin = user_id == OWNER_ID or await db.is_admin(user_id)

    range_btn = InlineKeyboardButton("🔢 ʀᴀɴɢᴇ ᴅᴏᴡɴʟᴏᴀᴅ", callback_data="range_dl_prompt")
    if is_admin:
        favorites = await db.get_favorites(user_id)
        if data.get("sid"):
            # Catalog IDs can contain a complete URL. A fixed callback avoids
            # Telegram's 64-byte limit and preserves the full ID in MongoDB.
            favorite_id = data["sid"]
            is_fav = any(f.get("id") == favorite_id for f in favorites)
            fav_btn = InlineKeyboardButton(
                "❤ ʀᴇᴍᴏᴠᴇ ғᴀᴠ" if is_fav else "🤍 ᴀᴅᴅ ғᴀᴠ",
                callback_data="catalog_favorite")
        else:
            favorite_id = data['url'].split('/')[-1]
            is_fav = any(f['id'] == favorite_id for f in favorites)
            fav_btn = InlineKeyboardButton("❤ ʀᴇᴍᴏᴠᴇ ғᴀᴠ", callback_data=f"rem_fav_{favorite_id}") if is_fav else InlineKeyboardButton("🤍 ᴀᴅᴅ ғᴀᴠ", callback_data=f"add_fav_{favorite_id}")
        buttons.append([fav_btn, range_btn])
    else:
        buttons.append([range_btn])

    buttons.append([
        InlineKeyboardButton("🔙 ʙᴀᴄᴋ",         callback_data="back_to_search"),
        InlineKeyboardButton("📥 ᴅᴏᴡɴʟᴏᴀᴅ ᴀʟʟ", callback_data="download_all_opts"),
        InlineKeyboardButton("❌ ᴄʟᴏꜱᴇ",         callback_data="adl_cancel")
    ])

    _eps_caption = f"<blockquote>📺 <b>Episodes (page {page + 1}):</b>\nSelect an episode to download:</blockquote>"
    _eps_markup = InlineKeyboardMarkup(buttons)
    episode_rows = []
    for index, entry in enumerate(current_entries, start + 1):
        number = entry.get('ep_number') or entry.get('number') or index
        title = entry.get('title') or f'Episode {number}'
        episode_rows.append((f"Episode {_esc(number)}", _esc(title)))
    card = (
        ui.head(f"📺 Episodes · page {page + 1}", level=3)
        + ui.note(f"<b>{len(entries)}</b> episode(s) · select one to choose a quality")
        + ui.kv(episode_rows)
    )
    try:
        updated = await show_card(client, callback_query, card, _eps_markup)
    except Exception:
        updated = None
    if updated is None:
        # Compatibility for older clients/callback shims that only expose the
        # classic caption methods.
        try:
            await callback_query.edit_message_caption(
                caption=_eps_caption, reply_markup=_eps_markup,
                parse_mode=ParseMode.HTML,
            )
        except MessageNotModified:
            pass
        except Exception:
            try:
                await callback_query.edit_message_text(
                    _eps_caption, reply_markup=_eps_markup,
                    parse_mode=ParseMode.HTML,
                )
            except MessageNotModified:
                pass


@Client.on_callback_query(filters.regex("^eps_page_"))
async def on_eps_page(client: Client, callback_query):
    page = _safe_index(callback_query.data, 2)
    if page is None or page < 0:
        await callback_query.answer("❌ ᴛʜɪꜱ ᴘᴀɢᴇ ɪꜱ ɴᴏ ʟᴏɴɢᴇʀ ᴠᴀʟɪᴅ.", show_alert=True)
        return
    await show_episodes_page(client, callback_query, page)


@Client.on_callback_query(filters.regex("^back_to_search$"))
async def on_back_to_search(client: Client, callback_query):
    user_id = callback_query.from_user.id
    results = user_search_results.get(user_id)
    if not results:
        await callback_query.answer("❌ ꜱᴇᴀʀᴄʜ ʀᴇꜱᴜʟᴛꜱ ᴇxᴘɪʀᴇᴅ.", show_alert=True)
        return

    from animedl.core.state import user_search_queries
    query = user_search_queries.get(user_id) or ""
    page = user_search_pages.get(user_id, 0) or 0
    try:
        updated = await show_card(
            client, callback_query, search_card(query, results, page),
            result_keyboard(results, page, query=query),
        )
    except Exception:
        updated = None
    if updated is not None:
        return

    # Classic caption fallback uses the same bounded layout and global indexes
    # as the rich card.  It never enumerates an unbounded result list.
    keyboard = result_keyboard(results, page, query=query, caption_safe=True)
    fallback_text = rich_caption(search_card(query, results, page, caption_safe=True))
    try:
        await callback_query.edit_message_caption(
            caption=fallback_text, reply_markup=keyboard, parse_mode=ParseMode.HTML
        )
    except MessageNotModified:
        pass
    except Exception:
        try:
            await callback_query.edit_message_text(
                fallback_text, reply_markup=keyboard, parse_mode=ParseMode.HTML
            )
        except MessageNotModified:
            pass
        except Exception:
            pass


@Client.on_callback_query(filters.regex("^add_fav_"))
async def on_add_favorite(client: Client, callback_query):
    user_id = callback_query.from_user.id
    if user_id != OWNER_ID and not await db.is_admin(user_id):
        return await callback_query.answer("❌ ᴛʜɪꜱ ꜰᴇᴀᴛᴜʀᴇ ɪꜱ ꜰᴏʀ ᴀᴅᴍɪɴꜱ ᴏɴʟʏ.", show_alert=True)

    anime_id = callback_query.data.split("_")[2]
    data = user_episodes.get(user_id)
    if not data:
        return await callback_query.answer("❌ ꜱᴇꜱꜱɪᴏɴ ᴇxᴘɪʀᴇᴅ.")

    from animedl.scraper import catalog
    await db.add_favorite(
        user_id, anime_id, data['title'],
        adult=bool(data.get("adult") or catalog.is_adult_id(str(anime_id))),
    )
    await callback_query.answer("✅ ᴀᴅᴅᴇᴅ ᴛᴏ ғᴀᴠᴏʀɪᴛᴇꜱ!", show_alert=True)
    await show_episodes_page(client, callback_query, data.get('page', 0))

@Client.on_callback_query(filters.regex("^rem_fav_"))
async def on_rem_favorite(client: Client, callback_query):
    user_id = callback_query.from_user.id
    if user_id != OWNER_ID and not await db.is_admin(user_id):
        return await callback_query.answer("❌ ᴛʜɪꜱ ꜰᴇᴀᴛᴜʀᴇ ɪꜱ ꜰᴏʀ ᴀᴅᴍɪɴꜱ ᴏɴʟʏ.", show_alert=True)

    anime_id = callback_query.data.split("_")[2]
    await db.remove_favorite(user_id, anime_id)
    await callback_query.answer("❌ ʀᴇᴍᴏᴠᴇᴅ ғʀᴏᴍ ғᴀᴠᴏʀɪᴛᴇꜱ!", show_alert=True)
    data = user_episodes.get(user_id)
    if data:
        await show_episodes_page(client, callback_query, data.get('page', 0))

@Client.on_callback_query(filters.regex("^catalog_favorite$"))
async def on_catalog_favorite(client: Client, callback_query):
    user_id = callback_query.from_user.id
    if user_id != OWNER_ID and not await db.is_admin(user_id):
        return await callback_query.answer("❌ ᴛʜɪꜱ ꜰᴇᴀᴛᴜʀᴇ ɪꜱ ꜰᴏʀ ᴀᴅᴍɪɴꜱ ᴏɴʟʏ.", show_alert=True)
    data = user_episodes.get(user_id)
    if not data or not data.get("sid"):
        return await callback_query.answer("❌ ꜱᴇꜱꜱɪᴏɴ ᴇxᴘɪʀᴇᴅ.")
    favorite_id = data["sid"]
    favorites = await db.get_favorites(user_id)
    if any(f.get("id") == favorite_id for f in favorites):
        await db.remove_favorite(user_id, favorite_id)
        await callback_query.answer("❌ ʀᴇᴍᴏᴠᴇᴅ ғʀᴏᴍ ғᴀᴠᴏʀɪᴛᴇꜱ!")
    else:
        from animedl.scraper import catalog
        await db.add_favorite(
            user_id, favorite_id, data.get("title") or favorite_id,
            catalog=True,
            adult=bool(data.get("adult") or catalog.is_adult_id(str(favorite_id))),
        )
        await callback_query.answer("✅ ᴀᴅᴅᴇᴅ ᴛᴏ ғᴀᴠᴏʀɪᴛᴇꜱ!")
    await show_episodes_page(client, callback_query, data.get("page", 0))

@Client.on_callback_query(filters.regex("^range_dl_prompt$"))
async def on_range_dl_prompt(client: Client, callback_query):
    user_id = callback_query.from_user.id
    if user_id not in user_episodes:
        return await callback_query.answer("❌ ꜱᴇꜱꜱɪᴏɴ ᴇxᴘɪʀᴇᴅ.")

    from wzgram.types import ForceReply
    # Telegram requires ForceReply to be sent in a NEW message to reliably trigger the keyboard auto-reply
    prompt = await client.send_message(
        chat_id=callback_query.message.chat.id,
        text="🔢 ᴘʟᴇᴀꜱᴇ ꜱᴇɴᴅ ᴛʜᴇ ʀᴀɴɢᴇ ʏᴏᴜ ᴡᴀɴᴛ ᴛᴏ ᴅᴏᴡɴʟᴏᴀᴅ.\n\nFᴏʀᴍᴀᴛ: <code>start-end</code> (ᴇ.ɢ., <code>1-12</code>)",
        reply_markup=ForceReply(selective=True),
        parse_mode=ParseMode.HTML
    )
    # Store prompt message ID and original list message ID
    user_range_data[user_id] = {'prompt_id': prompt.id, 'original_msg_id': callback_query.message.id}
    await callback_query.answer()

@Client.on_callback_query(filters.regex("^cancel_range$"))
async def on_cancel_range(client: Client, callback_query):
    user_id = callback_query.from_user.id
    if user_id in user_range_data:
        msg_id = user_range_data[user_id].get('msg_id')
        if msg_id:
            try:
                await client.delete_messages(callback_query.message.chat.id, msg_id)
            except:
                pass
        del user_range_data[user_id]
    await callback_query.answer("❌ ʀᴀɴɢᴇ ᴅᴏᴡɴʟᴏᴀᴅ ᴄᴀɴᴄᴇʟʟᴇᴅ.")

@Client.on_message(filters.private & filters.reply)
async def handle_range_input(client: Client, message):
    if not message.reply_to_message:
        return
    reply_text = message.reply_to_message.text or message.reply_to_message.caption or ""
    if "ᴘʟᴇᴀꜱᴇ ꜱᴇɴᴅ ᴛʜᴇ ʀᴀɴɢᴇ" not in reply_text:
        return

    user_id = message.from_user.id
    # Clean up clutter: delete prompt and user reply
    try:
        await message.delete()
        await message.reply_to_message.delete()
    except:
        pass

    text = message.text.strip()
    match = re.match(r"(\d+)-(\d+)", text)

    if not match:
        msg = await message.reply("❌ ɪɴᴠᴀʟɪᴅ ғᴏʀᴍᴀᴛ. ᴜꜱᴇ <code>start-end</code> (ᴇ.ɢ., 1-12)")
        await asyncio.sleep(5)
        await msg.delete()
        return

    from animedl.core.utils import parse_episode_range

    # The old check only compared start>end, so "1-9999" on a 12-episode show
    # was accepted and the bot walked thousands of episodes that do not exist.
    total = None
    cached = user_episodes.get(user_id) or {}
    eps = cached.get("episodes") or [] if isinstance(cached, dict) else cached
    nums = [e.get("ep_number") for e in eps
            if isinstance(e, dict) and isinstance(e.get("ep_number"), int)]
    if nums:
        total = max(nums)

    try:
        start, end = parse_episode_range(text, total)
    except ValueError as exc:
        msg = await message.reply(f"❌ {exc}")
        await asyncio.sleep(5)
        await msg.delete()
        return

    user_range_data[user_id] = {'start': start, 'end': end, 'selected_qualities': []}
    await show_range_quality_selection(client, message, start, end, user_id=user_id)

async def show_range_quality_selection(client, message, start, end, edit=False, user_id=None):
    if user_id is None:
        if hasattr(message, 'from_user') and message.from_user and not message.from_user.is_bot:
            user_id = message.from_user.id
        elif message.chat and message.chat.type == ChatType.PRIVATE:
            user_id = message.chat.id
        else:
            user_id = message.chat.id

    if user_id not in user_range_data:
         user_range_data[user_id] = {'start': start, 'end': end, 'selected_qualities': []}

    selected = user_range_data[user_id].get('selected_qualities', [])

    def btn(q, label):
        return f"✅ {label}" if q in selected else label

    buttons = [
        [
            InlineKeyboardButton(btn("360", "360ᴘ"), callback_data="trq_360"),
            InlineKeyboardButton(btn("480", "480ᴘ"), callback_data="trq_480"),
            InlineKeyboardButton(btn("720", "720ᴘ"), callback_data="trq_720"),
            InlineKeyboardButton(btn("1080", "1080ᴘ"), callback_data="trq_1080")
        ],
        [InlineKeyboardButton(btn("auto", "ᴀᴜᴛᴏ (ʙᴇꜱᴛ)"), callback_data="trq_auto")],
        [InlineKeyboardButton("🌐 Choose download source", callback_data="adl_source_range")],
        [
            InlineKeyboardButton("✅ ᴅᴏɴᴇ", callback_data="start_range_dl"),
            InlineKeyboardButton("❌ ᴄᴀɴᴄᴇʟ", callback_data="cancel_range")
        ]
    ]

    preferred = (user_episodes.get(user_id) or {}).get("preferred_source") or "all"
    if preferred == "all":
        source_label = "Automatic / all sources"
    else:
        from anime_sources.base import SOURCE_NAMES
        source_label = SOURCE_NAMES.get(preferred, preferred)
    text = (
        f"<blockquote>🔢 <b>ʀᴀɴɢᴇ ꜱᴇʟᴇᴄᴛᴇᴅ:</b> {start}-{end}\n"
        f"ꜱᴇʟᴇᴄᴛ ǫᴜᴀʟɪᴛʏᴇꜱ: {uikit.esc(source_label)}</blockquote>"
    )
    if edit:
        await message.edit_text(text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML)
    else:
        new_msg = await client.send_message(message.chat.id, text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML)
        user_range_data[user_id]['msg_id'] = new_msg.id

@Client.on_callback_query(filters.regex("^trq_"))
async def on_toggle_range_quality(client: Client, callback_query):
    user_id = callback_query.from_user.id
    if user_id not in user_range_data:
        # Try to recover from message
        msg_text = callback_query.message.text or callback_query.message.caption or ""
        m = re.search(r"ʀᴀɴɢᴇ ꜱᴇʟᴇᴄᴛᴇᴅ:</b> (\d+)-(\d+)", msg_text)
        if m:
            user_range_data[user_id] = {'start': int(m.group(1)), 'end': int(m.group(2)), 'selected_qualities': []}
        else:
            return await callback_query.answer("❌ ꜱᴇꜱꜱɪᴏɴ ᴇxᴘɪʀᴇᴅ. ᴘʟᴇᴀꜱᴇ ꜱᴇɴᴅ ᴛʜᴇ ʀᴀɴɢᴇ ᴀɢᴀɪɴ.", show_alert=True)

    quality = callback_query.data.split("_")[1]
    selected = user_range_data[user_id].setdefault('selected_qualities', [])

    if quality in selected:
        selected.remove(quality)
    else:
        selected.append(quality)

    range_data = user_range_data[user_id]
    await show_range_quality_selection(client, callback_query.message, range_data['start'], range_data['end'], edit=True, user_id=user_id)

@Client.on_callback_query(filters.regex("^start_range_dl$"))
async def on_start_range_dl(client: Client, callback_query):
    if not await check_fsub(client, callback_query.from_user.id):
        await callback_query.answer("🔒 ᴘʟᴇᴀꜱᴇ ᴊᴏɪɴ ᴛʜᴇ ᴄʜᴀɴɴᴇʟ ꜰɪʀꜱᴛ!", show_alert=True)
        return await send_fsub_prompt(client, callback_query.message)

    user_id = callback_query.from_user.id
    if user_id not in user_range_data:
        # Try to recover
        msg_text = callback_query.message.text or callback_query.message.caption or ""
        m = re.search(r"ʀᴀɴɢᴇ ꜱᴇʟᴇᴄᴛᴇᴅ:</b> (\d+)-(\d+)", msg_text)
        if m:
             # We still need qualities from somewhere, but they should be in the buttons...
             # Actually if user_range_data is gone, selected_qualities is gone too.
             pass
        return await callback_query.answer("❌ ꜱᴇꜱꜱɪᴏɴ ᴇxᴘɪʀᴇᴅ.", show_alert=True)

    if user_id not in user_episodes:
        return await callback_query.answer("❌ ꜱᴇꜱꜱɪᴏɴ ᴇxᴘɪʀᴇᴅ. ᴘʟᴇᴀꜱᴇ ꜱᴇᴀʀᴄʜ ᴀɴɪᴍᴇ ᴀɢᴀɪɴ.", show_alert=True)

    range_data = user_range_data[user_id]
    preferred_source = user_episodes[user_id].get("preferred_source")
    if preferred_source == "all":
        preferred_source = None
    allow_adult = await adult_allowed(user_id)
    if user_episodes[user_id].get("adult") and not allow_adult:
        return await callback_query.answer(
            "🔞 18+ access was revoked; download denied.", show_alert=True)
    qualities = range_data.get('selected_qualities', [])
    if not qualities:
        return await callback_query.answer("⚠️ ᴘʟᴇᴀꜱᴇ ꜱᴇʟᴇᴄᴛ ᴀᴛ ʟᴇᴀꜱᴛ ᴏɴᴇ ǫᴜᴀʟɪᴛʏ!", show_alert=True)

    start, end = range_data['start'], range_data['end']

    all_episodes = user_episodes[user_id]['episodes']
    selected_episodes = []

    for ep in all_episodes:
        try:
            ep_num = int(ep.get('ep_number', 0))
            if start <= ep_num <= end:
                selected_episodes.append(ep)
        except:
            pass

    if not selected_episodes:
        return await callback_query.answer("❌ ɴᴏ ᴇᴘɪꜱᴏᴅᴇꜱ ғᴏᴜɴᴅ ɪɴ ᴛʜɪꜱ ʀᴀɴɢᴇ.", show_alert=True)

    await callback_query.answer(f"📥 ꜱᴛᴀʀᴛɪɴɢ ʀᴀɴɢᴇ ᴅᴏᴡɴʟᴏᴀᴅ ғᴏʀ {len(selected_episodes)} ᴇᴘɪꜱᴏᴅᴇꜱ...")
    try:
        await callback_query.message.delete()
    except:
        pass

    from animedl.telegram.download import (
        _handle_download, run_episode_batch, batch_error_summary, show_batch_status,
    )
    from animedl.telegram.pages import post_to_main_channel
    from animedl.core.utils import chunk_list

    # Shared ordering (animedl.core.utils): 480p used to fall into the
    # unknown bucket and be tried after 1080p. Sort before the status card so
    # the header shows the order actually used.
    from animedl.core.utils import sort_qualities
    qualities = sort_qualities(qualities)

    # Range files go to the requesting chat; channel publication is separate.
    target_chat = callback_query.message.chat.id
    status_msg = await show_card(
        client, callback_query.message.chat.id,
        download_status_card(
            f"<blockquote>🔢 <b>Range download started</b>\n"
            f"Qualities: {_esc(', '.join(qualities))}\n"
            f"Range: {start}-{end}</blockquote>"
        ) + rich_thinking(),
    )
    if status_msg is None:
        return
    range_t0 = time.time()
    range_ok = 0
    range_fail = 0
    range_errors = []

    chunk_size = 25
    for chunk_idx, ep_chunk in enumerate(chunk_list(selected_episodes, chunk_size)):
        ep_range_str = f"{ep_chunk[0]['ep_number']}-{ep_chunk[-1]['ep_number']}"
        all_chunk_msgs = []
        quality_map = {}

        for q in qualities:
            first_id = None
            last_id = None
            range_options = (
                {"preferred_source": preferred_source} if preferred_source else {}
            )
            results_list, ok_n, fail_n = await run_episode_batch(
                client, None, ep_chunk, q, target_chat, progress_msg=status_msg,
                allow_adult=allow_adult,
                request_user_id=callback_query.from_user.id,
                **range_options,
            )
            range_ok += ok_n
            range_fail += fail_n
            range_errors.extend(getattr(results_list, "errors", []) or [])
            ep_msgs = [m for ms in results_list for m in ms]
            if ep_msgs:
                all_chunk_msgs.extend(ep_msgs)
                _ids = sorted(m.id for m in ep_msgs)   # out-of-order uploads
                first_id, last_id = _ids[0], _ids[-1]

            if first_id and last_id:
                q_label = f"{q}p" if q.isdigit() else "ᴀᴜᴛᴏ"
                quality_map[q_label] = str(first_id) if first_id == last_id else f"{first_id}-{last_id}"

        if all_chunk_msgs:
            try:
                await post_to_main_channel(
                    client, ep_chunk[0]['url'], all_chunk_msgs, quality_map,
                    batch_ep_range=ep_range_str, user_id=callback_query.from_user.id,
                )
            except Exception as exc:
                # Files already delivered to the requester remain successful;
                # a separate channel publication failure is not a download failure.
                logger.debug("Range channel post failed: %s", exc, exc_info=True)

    _took = int(time.time() - range_t0)
    try:
        _chat = await client.get_chat(target_chat)
        _where = f"📍 ꜰɪʟᴇꜱ ɪɴ: <b>{getattr(_chat, 'title', None) or getattr(_chat, 'first_name', target_chat)}</b>"
    except Exception:
        _where = f"📍 ꜰɪʟᴇꜱ ɪɴ: <code>{target_chat}</code>"
    _error_note = (
        f"\n<i>Last error: {_esc(batch_error_summary(range_errors))}</i>"
        if range_errors else ""
    )
    if range_ok:
        card = download_status_card(
            f"<blockquote>✅ <b>Range download complete!</b>\n"
            f"📦 Episodes: ✅ {range_ok}" + (f" · ❌ {range_fail}" if range_fail else "") +
            f"\n⏱ Took: {_took//60}m {_took%60:02d}s\n{_where}{_error_note}</blockquote>"
        )
    else:
        card = download_status_card(
            f"<blockquote>❌ <b>Range failed — nothing was uploaded.</b>\n"
            f"⏱ After {_took//60}m {_took%60:02d}s\n"
            f"{_error_note}\n"
            "💡 Try again or pick another source from /settings.</blockquote>"
        )
    await show_batch_status(client, results_list, status_msg, card)

@Client.on_callback_query(filters.regex("^favorites$"))
async def on_favorites_cb(client: Client, callback_query):
    user_id = callback_query.from_user.id
    if user_id != OWNER_ID and not await db.is_admin(user_id):
        return await callback_query.answer("❌ ᴛʜɪꜱ ꜰᴇᴀᴛᴜʀᴇ ɪꜱ ꜰᴏʀ ᴀᴅᴍɪɴꜱ ᴏɴʟʏ.", show_alert=True)

    favorites = await db.get_favorites(user_id)

    if not favorites:
        return await callback_query.answer("❤ ʏᴏᴜʀ ғᴀᴠᴏʀɪᴛᴇꜱ ʟɪꜱᴛ ɪꜱ ᴇᴍᴘᴛʏ.", show_alert=True)

    from animedl.scraper import catalog
    favorite_results = []
    for fav in favorites:
        favorite_results.append({
            "id": fav["id"], "title": fav.get("title") or fav["id"],
            "source": fav.get("source") or fav.get("site") or "Favorites",
            "url": fav.get("url") or "", "cover": fav.get("cover") or "",
            "type": "ANIME", "catalog": bool(fav.get("catalog")),
            "adult": bool(fav.get("adult") or catalog.is_adult_id(str(fav["id"]))),
        })
    user_search_results[user_id] = favorite_results
    from animedl.core.state import user_search_queries
    user_search_queries[user_id] = "Favorites"
    user_search_pages[user_id] = 0

    await show_card(
        client, callback_query,
        search_card("Favorites", favorite_results, notice="❤️ Your saved anime"),
        result_keyboard(favorite_results, query="Favorites", notice="❤️ Your saved anime"),
    )

@Client.on_callback_query(filters.regex("^ep_"))
async def on_episode_select(client: Client, callback_query):
    if not await check_fsub(client, callback_query.from_user.id):
        await callback_query.answer("🔒 ᴘʟᴇᴀꜱᴇ ᴊᴏɪɴ ᴛʜᴇ ᴄʜᴀɴɴᴇʟ ꜰɪʀꜱᴛ!", show_alert=True)
        return await send_fsub_prompt(client, callback_query.message)

    ep_idx = _safe_index(callback_query.data, 1)
    user_id = callback_query.from_user.id
    if ep_idx is None:
        await callback_query.answer("❌ ᴛʜɪꜱ ʙᴜᴛᴛᴏɴ ɪꜱ ɴᴏ ʟᴏɴɢᴇʀ ᴠᴀʟɪᴅ.", show_alert=True)
        return
    if user_id not in user_episodes:
        await callback_query.answer("❌ ꜱᴇꜱꜱɪᴏɴ ᴇxᴘɪʀᴇᴅ.")
        return
    if user_episodes[user_id].get("adult") and not await adult_allowed(user_id):
        await callback_query.answer(
            "🔞 18+ access was revoked; download denied.", show_alert=True)
        return
    entries = user_episodes[user_id].get("episodes") or []
    if not 0 <= ep_idx < len(entries):
        await callback_query.answer("❌ This episode is no longer available.", show_alert=True)
        return
    user_episodes[user_id]["active_episode"] = ep_idx
    preferred = user_episodes[user_id].get("preferred_source") or "all"
    if preferred == "all":
        source_label = "Automatic / all sources"
    else:
        from anime_sources.base import SOURCE_NAMES
        source_label = SOURCE_NAMES.get(preferred, preferred)

    # Provider-routed episodes get real options (quality → audio → subtitles).
    # Legacy/catalog routes keep the existing card below, unchanged.
    from animedl.telegram.plugins.callbacks.media import (
        media_flow_supported, start_media_flow,
    )
    ep_url = entries[ep_idx].get("url")
    if media_flow_supported(ep_url, preferred if preferred != "all" else None):
        return await start_media_flow(client, callback_query, ep_idx, ep_url)

    page = ep_idx // 20
    buttons = [
        [
            InlineKeyboardButton("360ᴘ",  callback_data=f"dl_360_{ep_idx}"),
            InlineKeyboardButton("480ᴘ",  callback_data=f"dl_480_{ep_idx}"),
            InlineKeyboardButton("720ᴘ",  callback_data=f"dl_720_{ep_idx}"),
            InlineKeyboardButton("1080ᴘ", callback_data=f"dl_1080_{ep_idx}")
        ],
        [InlineKeyboardButton("ᴀᴜᴛᴏ (ʙᴇꜱᴛ)",    callback_data=f"dl_auto_{ep_idx}")],
        [InlineKeyboardButton("ᴀʟʟ ǫᴜᴀʟɪᴛɪᴇꜱ", callback_data=f"dl_all_{ep_idx}")],
        [InlineKeyboardButton("🔗 ꜱᴛʀᴇᴀᴍ ʟɪɴᴋ", callback_data=f"sl_{ep_idx}")],
        [InlineKeyboardButton("🌐 Choose download source", callback_data="adl_source_single")],
        [
            InlineKeyboardButton("🔙 ʙᴀᴄᴋ", callback_data=f"eps_page_{page}"),
            InlineKeyboardButton("❌ ᴄʟᴏꜱᴇ", callback_data="adl_cancel")
        ]
    ]
    quality_caption = (
        f"<blockquote>📥 <b>Download episode {ep_idx + 1}</b>\n"
        f"Select quality · Source: {_esc(source_label)}:</blockquote>"
    )
    quality_card = (
        ui.head(f"📥 Episode {ep_idx + 1}", level=3)
        + ui.note(
            "Select a quality, stream link, or batch option.<br>"
            f"Source: <b>{_esc(source_label)}</b>"
        )
        + rich_thinking()
    )
    try:
        updated = await show_card(
            client, callback_query, quality_card, InlineKeyboardMarkup(buttons)
        )
    except Exception:
        updated = None
    if updated is None:
        try:
            await callback_query.edit_message_caption(
                caption=quality_caption, reply_markup=InlineKeyboardMarkup(buttons),
                parse_mode=ParseMode.HTML,
            )
        except MessageNotModified:
            pass
        except Exception:
            try:
                await callback_query.edit_message_text(
                    quality_caption, reply_markup=InlineKeyboardMarkup(buttons),
                    parse_mode=ParseMode.HTML,
                )
            except MessageNotModified:
                pass
            except Exception:
                pass

    # ── Speed: prefetch the stream resolution in the background NOW, so the
    # quality tap a few seconds later starts downloading instantly ──
    try:
        from anime_sources import is_provider_url, get_provider, provider_id_for_url
        from anime_sources.base import cached_streams
        ep_data = user_episodes[user_id]['episodes'][ep_idx]
        ep_url = ep_data.get("url", "")
        if is_provider_url(ep_url):
            pid = provider_id_for_url(ep_url)

            def _prefetch():
                try:
                    cached_streams(f"res:{pid}:{ep_url}",
                                   get_provider(pid).resolve, ep_url)
                except Exception:
                    pass  # prefetch is best-effort; real path retries

            asyncio.get_running_loop().run_in_executor(None, _prefetch)
    except Exception:
        pass


# ─────────────────────────────────────────────
#  Stream-link mode — resolve + share direct m3u8 (no download)
# ─────────────────────────────────────────────
@Client.on_callback_query(filters.regex("^sl_"))
async def on_stream_link(client: Client, callback_query):
    if not await check_fsub(client, callback_query.from_user.id):
        await callback_query.answer("🔒 ᴘʟᴇᴀꜱᴇ ᴊᴏɪɴ ᴛʜᴇ ᴄʜᴀɴɴᴇʟ ꜰɪʀꜱᴛ!", show_alert=True)
        return await send_fsub_prompt(client, callback_query.message)

    ep_idx = _safe_index(callback_query.data, 1)
    user_id = callback_query.from_user.id
    if ep_idx is None:
        await callback_query.answer("❌ ᴛʜɪꜱ ʙᴜᴛᴛᴏɴ ɪꜱ ɴᴏ ʟᴏɴɢᴇʀ ᴠᴀʟɪᴅ.", show_alert=True)
        return
    if user_id not in user_episodes:
        return await callback_query.answer("❌ ꜱᴇꜱꜱɪᴏɴ ᴇxᴘɪʀᴇᴅ.")
    if user_episodes[user_id].get("adult") and not await adult_allowed(user_id):
        return await callback_query.answer(
            "🔞 18+ access was revoked; stream denied.", show_alert=True)

    ep_data = user_episodes[user_id]["episodes"][ep_idx]
    ep_url = ep_data.get("url", "")

    from anime_sources import is_provider_url, get_provider, provider_id_for_url
    if not is_provider_url(ep_url):
        return await callback_query.answer(
            "🔗 Stream links are available for Hianime / AllAnime / Gogo / AnimePahe sources.",
            show_alert=True,
        )

    try:
        await callback_query.answer("🔗 Resolving stream…")
    except Exception:
        pass  # stale/double-tapped query id — Telegram rejects it
    try:
        await callback_query.edit_message_caption(
            caption="<blockquote>🔗 <b>ʀᴇꜱᴏʟᴠɪɴɢ ꜱᴛʀᴇᴀᴍ...</b></blockquote>",
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        pass

    provider = get_provider(provider_id_for_url(ep_url))
    try:
        from anime_sources.base import cached_streams
        resolved = await client.loop.run_in_executor(
            None, lambda: cached_streams(
                f"res:{provider.id}:{ep_url}", provider.resolve, ep_url))
    except Exception as e:
        return await callback_query.message.reply(
            f"<blockquote>❌ <b>ꜱᴛʀᴇᴀᴍ ʀᴇꜱᴏʟᴜᴛɪᴏɴ ғᴀɪʟᴇᴅ:</b> {e}</blockquote>",
            parse_mode=ParseMode.HTML,
        )

    if not resolved.streams:
        return await callback_query.message.reply(
            "<blockquote>❌ ɴᴏ ꜱᴛʀᴇᴀᴍꜱ ғᴏᴜɴᴅ.</blockquote>", parse_mode=ParseMode.HTML
        )

    best = resolved.streams[0]
    quality = best.get("quality", "auto")
    link = best.get("url", "")
    subs = len(resolved.subtitles or [])
    audio = "dub" if getattr(provider, "id", "") == "hianime" and "dub" in ep_url else "sub/dub"

    text = (
        f"<blockquote>🔗 <b>{resolved.title} — EP {resolved.ep_num}</b></blockquote>\n"
        f"<blockquote>📶 <b>Quality:</b> <code>{quality}p</code>\n"
        f"🌐 <b>Source:</b> <code>{provider.name}</code>\n"
        f"🗣 <b>Audio:</b> <code>{audio}</code>"
        + (f"\n💬 <b>Subtitles:</b> <code>{subs} track(s)</code>" if subs else "")
        + "</blockquote>\n"
        f"<a href=\"{link}\">▶️ Open stream (m3u8)</a>\n"
        "<blockquote><i>Tip: paste this link into VLC / MX Player / TPlayer to watch instantly — no download needed.</i></blockquote>"
    )
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("⬇️ ᴅᴏᴡɴʟᴏᴀᴅ ɪɴsᴛᴇᴀᴅ", callback_data=f"ep_{ep_idx}"),
         InlineKeyboardButton("❌ ᴄʟᴏꜱᴇ", callback_data="adl_cancel")],
    ])
    try:
        await callback_query.edit_message_caption(caption=text, reply_markup=keyboard, parse_mode=ParseMode.HTML)
    except Exception:
        await callback_query.message.reply(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)


# ─────────────────────────────────────────────
#  Continue watching — next episode / clear
# ─────────────────────────────────────────────
@Client.on_callback_query(filters.regex("^wnext_"))
async def on_watch_next(client: Client, callback_query):
    if not await check_fsub(client, callback_query.from_user.id):
        await callback_query.answer("🔒 ᴘʟᴇᴀsᴇ ᴊᴏɪɴ ᴛʜᴇ ᴄʜᴀɴɴᴇʟ ꜰɪʀsᴛ!", show_alert=True)
        return await send_fsub_prompt(client, callback_query.message)

    user_id = callback_query.from_user.id
    idx = _safe_index(callback_query.data, 1)
    urls = user_watch_next.get(user_id) or []
    if idx is None:
        return await callback_query.answer("❌ ᴛʜɪꜱ ʙᴜᴛᴛᴏɴ ɪꜱ ɴᴏ ʟᴏɴɢᴇʀ ᴠᴀʟɪᴅ.", show_alert=True)
    if idx >= len(urls) or not urls[idx]:
        return await callback_query.answer("❌ ɴᴇxᴛ-ᴇᴘɪsᴏᴅᴇ ʟɪɴᴋ ᴇxᴘɪʀᴇᴅ.", show_alert=True)

    from animedl.telegram.download import _handle_download
    from animedl.scraper import catalog
    from config import TARGET_CHAT_ID

    allow_adult = await adult_allowed(user_id)
    if catalog.is_adult_url(urls[idx]) and not allow_adult:
        return await callback_query.answer(
            "🔞 18+ access was revoked; download denied.", show_alert=True)

    await callback_query.answer("⏭ Starting next episode…")
    status_msg = await show_card(
        client, callback_query.message,
        download_status_card("<blockquote>⏭ <b>Preparing next episode...</b></blockquote>")
        + rich_thinking(),
    )
    if status_msg is None:
        return
    target_chat = callback_query.message.chat.id
    await _handle_download(
        client, callback_query.message, urls[idx],
        status_msg, quality="auto", chat_id=target_chat,
        allow_adult=allow_adult,
        request_user_id=callback_query.from_user.id,
        thumbnail=(user_episodes.get(callback_query.from_user.id) or {}).get("cover") or "",
    )


@Client.on_callback_query(filters.regex("^wclear$"))
async def on_watch_clear(client: Client, callback_query):
    from animedl.core.database import db
    await db.clear_history(callback_query.from_user.id)
    user_watch_next.pop(callback_query.from_user.id, None)
    await callback_query.answer("🗑 History cleared", show_alert=True)
    try:
        await callback_query.message.delete()
    except Exception:
        pass


# ─────────────────────────────────────────────
#  /anime info card → search & download tap
# ─────────────────────────────────────────────
@Client.on_callback_query(filters.regex("^aisearch$"))
async def on_ani_search(client: Client, callback_query):
    user_id = callback_query.from_user.id
    name = user_ani_search.get(user_id)
    if not name:
        return await callback_query.answer("❌ ꜱᴇᴀʀᴄʜ ᴇxᴘɪʀᴇᴅ — run /anime again.", show_alert=True)

    await callback_query.answer("🔍 Searching…")
    searching_card = (
        ui.head("🔍 Searching anime", level=3)
        + ui.note(f"Query: <code>{_esc(name)}</code>")
        + rich_thinking()
    )
    status_msg = await show_card(
        client, callback_query, searching_card,
        ui.kb([ui.btn("Cancel", "adl_cancel", icon="❌", color="danger")]),
        edit=True,
    )
    if status_msg is None:
        return

    from animedl.scraper import catalog
    from animedl.telegram.plugins.source_picker import get_search_source
    active_source = await get_search_source(callback_query.from_user.id)
    valid_keys = {row["key"] for row in catalog.source_rows()}
    keys = None if active_source in (None, "", "all") else [active_source]
    if keys and not set(keys) & valid_keys:
        active_source = "all"
        keys = None
    from animedl.telegram.adult import adult_allowed
    adult = await adult_allowed(callback_query.from_user.id)
    results = await catalog.search_all(name, keys=keys, allow_adult=adult)
    search_errors = list(getattr(results, "errors", []) or [])
    tried = (
        [(active_source, search_errors[-1])] if search_errors
        else [(active_source, f"{len(results)} found")]
    )

    if not results:
        import html as _html
        tried_line = " · ".join(f"{s}: {o}" for s, o in tried)
        empty_card = (
            ui.head(
                "❌ Search unavailable" if search_errors else "❌ No results found",
                level=3,
            )
            + ui.note(f"Query: <code>{_esc(name)}</code><br>Sources tried: {_html.escape(tried_line)}")
            + rich_thinking()
        )
        return await show_card(
            client, status_msg, empty_card,
            ui.kb([[ui.btn("Back", "start", icon="⬅️")]]), edit=True,
        )

    user_search_results[user_id] = results
    from animedl.core.state import user_search_queries
    user_search_queries[user_id] = name
    user_search_pages[user_id] = 0
    await show_card(
        client, status_msg, search_card(name, results),
        result_keyboard(results, query=name), edit=True,
    )

    # ── Speed: warm episode listings for the top results in the background,
    # so tapping a result shows its episode list instantly ──
    try:
        def _warm_listings():
            for res in results[:4]:
                rid = str(res.get("id", ""))
                try:
                    if ":" in rid:
                        from anime_sources import list_provider_episodes
                        pid, paid = rid.split(":", 1)
                        list_provider_episodes(pid, paid)
                    elif active_source == "animetsu":
                        from anime_sources.base import cached_episodes as _ce
                        from animedl.scraper.animetsu import AnimetsuScraper
                        _ce(f"list:animetsu:{rid}", AnimetsuScraper().list_episodes, rid)
                    else:
                        from anime_sources.base import cached_episodes as _ce
                        from animedl.scraper.animedltv import AnimeTVDownloader
                        _u = f"https://aniwatchtv.to/watch/{rid}"
                        _ce(f"list:aniwatchtv:{_u}", AnimeTVDownloader().list_episodes, _u)
                except Exception:
                    pass

        asyncio.get_running_loop().run_in_executor(None, _warm_listings)
    except Exception:
        pass

