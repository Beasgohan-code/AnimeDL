from wzgram import Client, filters
from wzgram.enums import ParseMode
from wzgram.errors import MessageNotModified
from animedl import ui
import uikit
from animedl.telegram.rich_cards import (
    download_status_card, esc, result_keyboard, search_card, show_card,
)
from richgram import rich_caption, rich_thinking
import asyncio
import logging
import re
import time

logger = logging.getLogger(__name__)

from animedl.core.database import db
from animedl.scraper.search import search_anime
from animedl.scraper.animedltv import AnimeTVDownloader
from animedl.core.state import (
    current_urls, user_episodes, user_search_results, user_search_queries,
    user_search_pages,
)
from animedl.scraper import catalog
from animedl.telegram.adult import adult_allowed
from config import OWNER_ID


def _esc_query(value: str) -> str:
    """HTML-escape + length-limit a user query for display in a caption."""
    import html as _h
    return _h.escape((value or "").strip())[:80]


def _classic_result_label(res: dict) -> str:
    """Safe label for classic clients which cannot render rich cards."""
    return f"{_esc_query(res['title'])} ({esc(res.get('type') or 'ANIME')})"


async def _search_live(client, message, status_msg, query, keys, adult):
    """Run a catalog search while publishing throttled rich/classic cards.

    The catalog callbacks run on the Telegram event loop.  We keep the visible
    list append-only so an intermediate ``anime_ix_*`` button always refers to
    the same row as the final keyboard.  Telegram edits are rate-limited; the
    final card is always forced through once the search finishes.
    """
    user_id = message.from_user.id
    search_label = "Multi-source search" if not keys else "Source search"
    results = []
    outcomes = {}
    meta = {"done": 0, "total": len(keys) if keys else 0, "error": "",
            "outcomes": outcomes, "final_delivered": False}
    lock = asyncio.Lock()
    last_edit = [0.0]
    user_search_queries[user_id] = query
    user_search_results[user_id] = []
    user_search_pages[user_id] = 0

    async def publish(final=False, force=False):
        nonlocal status_msg
        delivered = False
        async with lock:
            now = time.monotonic()
            if not final and not force and now - last_edit[0] < 1.0:
                return
            visible = results[:50]
            total_label = meta["total"] or "…"
            if visible:
                notice = None if final else f"Live search · {meta['done']}/{total_label} sources checked"
                card = search_card(query, visible, notice=notice)
                markup = result_keyboard(visible, query=query, notice=notice)
            else:
                card = (
                    ui.head("🔍 Searching anime", level=3)
                    + ui.note(
                        f"{search_label} · <code>{_esc_query(query)}</code><br>"
                        f"Checked {meta['done']}/{total_label} sources · "
                        f"{len(results)} result(s)"
                    )
                    + rich_thinking()
                )
                markup = ui.kb([
                    ui.btn("Cancel", "adl_cancel", icon="❌", color="danger")
                ])
            try:
                updated = await show_card(
                    client, status_msg, card, markup, edit=True
                )
                if updated is not None:
                    status_msg = updated
                    delivered = True
            except Exception:
                # A deleted/rate-limited status message must not stop sources.
                pass
            last_edit[0] = time.monotonic()
        return delivered

    async def on_progress(done, total):
        meta["done"] = done
        meta["total"] = total
        await publish()

    async def on_source(key, outcome, done, total):
        outcomes[key] = outcome
        meta["done"] = done
        meta["total"] = total
        await publish()

    async def on_found(fresh, _total):
        had_results = bool(results)
        results.extend(fresh)
        user_search_results[user_id] = results[:50]
        # Always show the first result batch, even when sources finish in a
        # burst; later batches remain throttled and the final card is forced.
        await publish(force=not had_results)

    try:
        final_rows = await catalog.search_all(
            query, keys=keys, allow_adult=adult,
            progress=on_progress, on_source=on_source, on_found=on_found,
        )
    except Exception as exc:
        # Keep the failure visible without leaving a thinking card forever.
        # Provider exceptions can contain credentials, internal URLs or
        # implementation details; retain them in logs, not in the chat card.
        logger.debug("Anime search failed: %s", exc, exc_info=True)
        meta["error"] = "Search temporarily unavailable"
        final_rows = []

    # Some callers/mocks may not invoke callbacks.  Append only unseen rows;
    # never re-rank the already displayed list and invalidate its indexes.
    known = {
        (str(row.get("id")), str(row.get("source")), str(row.get("title")))
        for row in results
    }
    for row in final_rows or []:
        marker = (str(row.get("id")), str(row.get("source")), str(row.get("title")))
        if marker not in known:
            results.append(row)
            known.add(marker)
    results = results[:50]
    user_search_results[user_id] = results
    if results:
        delivered = await publish(final=True)
        meta["final_delivered"] = delivered
    return results, status_msg, meta


async def _finish_status_card(client, message, status_msg, text, markup):
    """Put the final search card on the status message.

    The status message can be gone by now (the user deleted it, or Telegram
    expired it). Telegram then rejects the edit with MESSAGE_ID_INVALID. In that
    case send a fresh card instead of raising out of the handler.
    """
    try:
        await status_msg.edit_text(text=text, parse_mode=ParseMode.HTML, reply_markup=markup)
        return status_msg
    except MessageNotModified:
        return status_msg
    except Exception as exc:
        logger.info("search status card not editable (%s); sending a new card", exc)
        return await uikit.send(client, message.chat.id, text, reply_markup=markup)


@Client.on_message(filters.private & filters.text & ~filters.regex(r"^/"))
async def handle_url(client: Client, message):
    url = message.text.strip()

    # --- Access Control ---
    is_admin = await db.is_admin(message.from_user.id)
    if message.from_user.id != OWNER_ID and not is_admin:
        return await uikit.reply(message, uikit.notice(
            "❌ Admins only",
            "Only authorized admins can search or download anime.",
            hint="Contact the owner if you think this is a mistake."))

    is_animetsu = "animetsu.live" in url.lower() or "animetsu.bz" in url.lower()
    from anime_sources import is_provider_url
    is_provider_link = is_provider_url(url)

    if "hianime" not in url.lower() and "animedl" not in url.lower() and "aniwatchtv.to" not in url.lower() and not is_animetsu and not is_provider_link:
        # Treat as a search query.  The default remains an all-installed-source
        # race; a personal source choice opts into a focused search.
        from animedl.telegram.plugins.source_picker import get_search_source
        active_source = await get_search_source(message.from_user.id)
        keys = None if active_source in (None, "", "all") else [active_source]
        if keys and not set(keys) & {row["key"] for row in catalog.source_rows()}:
            active_source = "all"
            keys = None
        adult = await adult_allowed(message.from_user.id)
        search_label = (
            "Multi-source race" if active_source in (None, "", "all")
            else "Source search"
        )
        searching_card = (
            ui.head("🔍 Searching anime", level=3)
            + ui.note(
                f"{search_label} · <code>{_esc_query(url)}</code><br>"
                f"Source: <code>{_esc_query(active_source)}</code><br>"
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
        results, status_msg, search_meta = await _search_live(
            client, message, status_msg, url, keys, adult
        )
        if not results:
            source_names = {row["key"]: row["name"] for row in catalog.source_rows()}
            recent = list(search_meta["outcomes"].items())[-6:]
            tried = [
                (source_names.get(key, key), outcome) for key, outcome in recent
            ] or [(active_source, f"{len(results)} found")]
            tried_line = " · ".join(f"{s}: {o}" for s, o in tried)
            import html as _html
            error_line = (
                "<br>Search was interrupted; please retry."
                if search_meta.get("error") else ""
            )
            has_search_errors = bool(search_meta.get("error")) or any(
                str(outcome).startswith("error:")
                for outcome in search_meta.get("outcomes", {}).values()
            )
            empty_card = (
                ui.head(
                    "❌ Search unavailable" if has_search_errors else "❌ No anime found",
                    level=3,
                )
                + ui.note(
                    f"Query: <code>{_esc_query(url)}</code><br>"
                    f"Sources checked: {search_meta['done']}/{search_meta['total'] or '…'}<br>"
                    f"Sources tried: {_html.escape(tried_line)}{error_line}"
                )
                + ui.details(
                    "💡 What to try",
                    ui.note("The sources may be temporarily unavailable. Retry in a minute, browse the feeds, or start a new search."),
                )
                + rich_thinking()
            )
            await show_card(
                client, status_msg, uikit.clamp_html(empty_card),
                ui.kb([
                    [
                        ui.btn("Retry", f"retry_search_{message.id}", icon="🔁", color="primary"),
                        ui.btn("Browse feeds", "feeds", icon="📡"),
                    ],
                    [ui.btn("New search", "start_search", icon="🔍")],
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

        if search_meta.get("final_delivered"):
            # _search_live already rendered the final rich/classic card.
            return

        # Result buttons retain global indexes: existing anime_ix_* callbacks
        # resolve them against this per-user, bounded result list.
        keyboard = result_keyboard(results, query=url)
        updated = await show_card(
            client, status_msg, search_card(url, results), keyboard, edit=True
        )
        if updated is None:
            # Use the exact same bounded page and global indexes as the rich
            # renderer.  Enumerating every result here could exceed both the
            # Telegram keyboard-button cap and the message text limit.
            keyboard = result_keyboard(
                results, query=url, caption_safe=True, labeler=_classic_result_label
            )
            await _finish_status_card(
                client, message, status_msg,
                rich_caption(search_card(url, results, caption_safe=True)), keyboard,
            )
        return

    is_episode = "ep=" in url or "episode-" in url or (is_animetsu and "/watch/" in url) or (
        is_provider_link and ("allanime://" in url.lower() or "://" in url)
    )

    if is_episode:
        # Do not start an all-quality download as soon as a link is pasted.
        # Populate the same per-requester episode session used by search results,
        # then show the established quality picker before any worker starts.
        user_id = message.from_user.id
        number_match = re.search(r"(?:ep=|episode-|/watch/)(\d+)", url, re.IGNORECASE)
        if not number_match:
            # AllAnime's provider-local URL ends in the actual episode number;
            # do not replace it with the generic fallback "1".
            number_match = re.match(
                r"allanime://[^/]+/(\d+(?:\.\d+)?)(?:[/?#]|$)",
                url, re.IGNORECASE,
            )
        number = number_match.group(1) if number_match else "1"
        user_episodes[user_id] = {
            "title": f"Episode {number}",
            "anime_title": f"Episode {number}",
            "episodes": [{
                "url": url,
                "ep_number": number,
                "number": number,
                "title": f"Episode {number}",
            }],
            "url": url,
            "page": 0,
            "adult": bool(catalog.is_adult_url(url)),
            "selected_qualities": ["auto"],
            # Pasted links historically did not require the channel gate at
            # this stage; retain that behavior when the quality is confirmed.
            "direct_link": True,
        }
        current_urls[user_id] = url
        from animedl.telegram.plugins.callbacks.download import show_quality_selection
        await show_quality_selection(client, message)
        return
    else:
        active_source = await db.get_user_setting(message.from_user.id, "active_source", None)
        if active_source is None:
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
