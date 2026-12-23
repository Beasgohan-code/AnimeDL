"""Per-user source choices for Telegram search and download menus.

The picker deliberately uses numeric callback indexes instead of provider keys.
That keeps callback_data below Telegram's 64-byte limit even if a catalog key or
name becomes long.  Search and download choices are separate: search saves the
personal ``search_source`` preference, while download choice belongs to the
current episode session.  The legacy episode/feed ``active_source`` is unchanged.
"""
from __future__ import annotations

import html
from types import SimpleNamespace

from wzgram import Client, filters

from animedl import ui
from animedl.core.database import db
from animedl.core.state import (
    pending_queries, user_episodes, user_range_data, user_search_queries,
    user_search_sources,
)
from animedl.telegram.adult import adult_allowed
from animedl.telegram.rich_cards import show_card

PAGE_SIZE = 8
SEARCH_CONTEXTS = {"search", "search_results"}
DOWNLOAD_CONTEXTS = {"download", "single", "range"}
CONTEXTS = SEARCH_CONTEXTS | DOWNLOAD_CONTEXTS
_OPEN_CALLBACKS = {
    "adl_source_search": "search",
    "adl_source_search_results": "search_results",
    "adl_source_download": "download",
    "adl_source_single": "single",
    "adl_source_range": "range",
}


def _esc(value) -> str:
    return html.escape(str(value or ""), quote=False)


async def get_search_source(user_id: int) -> str:
    """Return the explicit search choice, defaulting to the all-source race.

    The older ``active_source`` setting belongs to episode/feed links.  It must
    not silently reduce ordinary title searches to one provider.
    """
    saved = user_search_sources.get(user_id)
    if saved:
        return str(saved)
    try:
        source = await db.get_user_setting(user_id, "search_source", None)
    except Exception:
        source = None
    return str(source or "all")


async def set_search_source(user_id: int, source: str) -> bool:
    """Save a source for this session and, when available, for the account."""
    user_search_sources[user_id] = source
    try:
        await db.set_user_setting(user_id, "search_source", source)
        return True
    except Exception:
        # The in-memory choice still works for this session.  Do not claim that
        # a restart-safe preference was written when the database is unavailable.
        return False


def get_download_source(user_id: int) -> str:
    session = user_episodes.get(user_id) or {}
    return str(session.get("preferred_source") or "all")


async def _rows(context: str, user_id: int) -> list[dict]:
    from animedl.scraper import catalog

    rows = catalog.source_rows(include_adult=True)
    if context in DOWNLOAD_CONTEXTS:
        # The provider engine can prefer these sources during resolution.  The
        # generic HTML catalog remains available in search, but is not presented
        # as a working provider-download choice.
        supported = set(catalog._provider_source_keys())
        rows = [row for row in rows if row.get("key") in supported]
    try:
        can_adult = await adult_allowed(user_id)
    except Exception:
        can_adult = False
    rows = [row for row in rows if not row.get("adult") or can_adult]
    label = "All sources" if context in SEARCH_CONTEXTS else "Automatic / all sources"
    return [{"key": "all", "name": label, "adult": False}] + rows


async def get_source_name(user_id: int, context: str = "search") -> str:
    rows = await _rows(context, user_id)
    current = (await get_search_source(user_id)) if context in SEARCH_CONTEXTS else get_download_source(user_id)
    return next((str(row.get("name") or row["key"]) for row in rows
                 if row.get("key") == current), str(current or "all"))


async def _render(client, query, context: str, page: int = 0):
    user_id = query.from_user.id
    if context in DOWNLOAD_CONTEXTS and user_id not in user_episodes:
        await query.answer("❌ Download session expired. Search again.", show_alert=True)
        return None
    rows = await _rows(context, user_id)
    pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    try:
        page = max(0, min(int(page), pages - 1))
    except (TypeError, ValueError):
        page = 0
    start = page * PAGE_SIZE
    chunk = rows[start:start + PAGE_SIZE]
    if context in SEARCH_CONTEXTS:
        current = await get_search_source(user_id)
        explanation = "Choose a source for the next title search. All sources searches every installed source."
    else:
        current = get_download_source(user_id)
        explanation = "Choose a preferred provider for this download. Automatic keeps the existing fallback behavior."
    current_name = next((str(row.get("name") or row["key"]) for row in rows
                         if row.get("key") == current), str(current))
    text = (
        ui.head("🌐 Choose a source", level=3)
        + ui.note(
            f"{explanation}<br>Current: <b>{_esc(current_name)}</b><br>"
            f"Page {page + 1}/{pages} · {len(rows)} option(s)"
        )
    )
    buttons = []
    for offset, row in enumerate(chunk):
        index = start + offset
        selected = row.get("key") == current
        label = ("✅ " if selected else "") + str(row.get("name") or row["key"])
        buttons.append([ui.btn(
            label[:48], f"adl_source_pick_{context}_{index}",
            icon="🔞" if row.get("adult") else "🌐",
            color="success" if selected else None,
        )])
    nav = []
    if page:
        nav.append(ui.btn("Previous", f"adl_source_page_{context}_{page - 1}", icon="⬅️"))
    if page + 1 < pages:
        nav.append(ui.btn("Next", f"adl_source_page_{context}_{page + 1}", icon="➡️"))
    if nav:
        buttons.append(nav)
    buttons.append([
        ui.btn("Back", f"adl_source_back_{context}", icon="⬅️"),
        ui.btn("Close", "adl_close", icon="❌", color="danger"),
    ])
    updated = await show_card(client, query, text, ui.kb(*buttons))
    try:
        await query.answer()
    except Exception:
        pass
    return updated


class _CallbackShim:
    """Present an existing callback with a different episode action."""

    def __init__(self, query, data: str):
        self._query = query
        self.data = data

    def __getattr__(self, name):
        return getattr(self._query, name)


async def _return_to(client, query, context: str):
    """Return to the exact menu which opened the picker."""
    user_id = query.from_user.id
    if context == "search":
        from animedl.telegram.rich_cards import start_search
        return await start_search(client, query)
    if context == "search_results":
        from .callbacks.anime import on_back_to_search
        return await on_back_to_search(client, query)
    if context == "download":
        if user_id not in user_episodes:
            return await query.answer(
                "❌ Download session expired. Search again.", show_alert=True,
            )
        from .callbacks.download import show_quality_selection
        return await show_quality_selection(client, query)
    if context == "single":
        session = user_episodes.get(user_id) or {}
        index = session.get("active_episode")
        if not isinstance(index, int) or not 0 <= index < len(session.get("episodes") or []):
            return await query.answer("❌ This episode session expired. Search again.", show_alert=True)
        from .callbacks.anime import on_episode_select
        return await on_episode_select(client, _CallbackShim(query, f"ep_{index}"))
    if context == "range":
        range_data = user_range_data.get(user_id)
        if not range_data:
            return await query.answer("❌ This range session expired. Try again.", show_alert=True)
        from .callbacks.anime import show_range_quality_selection
        return await show_range_quality_selection(
            client, query.message, range_data["start"], range_data["end"],
            edit=True, user_id=user_id,
        )
    return await query.answer("❌ Unknown source menu.", show_alert=True)


async def _rerun_search(client, query, source: str):
    """Apply a newly chosen source to the visible results without reordering old buttons."""
    user_id = query.from_user.id
    text = user_search_queries.get(user_id)
    if not text:
        return await _return_to(client, query, "search")
    from .search import _search_live

    shim = SimpleNamespace(
        from_user=query.from_user,
        chat=query.message.chat,
        id=query.message.id,
    )
    keys = None if source in (None, "", "all") else [source]
    results, _status, _meta = await _search_live(
        client, shim, query.message, text, keys, await adult_allowed(user_id),
    )
    if results:
        # _search_live has already delivered the final card and keyboard.
        return results

    pending_queries[user_id] = (text, query.message.chat.id)
    rows = await _rows("search_results", user_id)
    name = next((str(row.get("name") or row["key"]) for row in rows
                 if row.get("key") == source), str(source))
    card = (
        ui.head("❌ No anime found", level=3)
        + ui.note(f"Source: <b>{_esc(name)}</b><br>Query: <code>{_esc(text)}</code>")
    )
    await show_card(client, query, card, ui.kb([
        [ui.btn("Retry", f"retry_search_{query.message.id}", icon="🔁", color="primary")],
        [ui.btn("New search", "start_search", icon="🔍")],
    ]))
    return results


@Client.on_callback_query(filters.regex(r"^adl_source_"))
async def on_source_option(client: Client, query):
    data = query.data or ""
    user_id = query.from_user.id

    if data in _OPEN_CALLBACKS:
        return await _render(client, query, _OPEN_CALLBACKS[data])

    if data.startswith("adl_source_page_"):
        raw = data[len("adl_source_page_"):]
        try:
            context, raw_page = raw.rsplit("_", 1)
            page = int(raw_page)
        except (ValueError, TypeError):
            return await query.answer("❌ Invalid source page.", show_alert=True)
        if context not in CONTEXTS:
            return await query.answer("❌ Invalid source menu.", show_alert=True)
        return await _render(client, query, context, page)

    if data.startswith("adl_source_back_"):
        context = data[len("adl_source_back_"):]
        if context not in CONTEXTS:
            return await query.answer("❌ Invalid source menu.", show_alert=True)
        return await _return_to(client, query, context)

    if not data.startswith("adl_source_pick_"):
        return await query.answer("❌ Unknown source action.", show_alert=True)
    raw = data[len("adl_source_pick_"):]
    try:
        context, raw_index = raw.rsplit("_", 1)
        index = int(raw_index)
    except (ValueError, TypeError):
        return await query.answer("❌ Invalid source choice.", show_alert=True)
    if context not in CONTEXTS or index < 0:
        return await query.answer("❌ Invalid source choice.", show_alert=True)

    rows = await _rows(context, user_id)
    if not 0 <= index < len(rows):
        return await query.answer("❌ This source list expired. Open it again.", show_alert=True)
    row = rows[index]
    if row.get("adult") and not await adult_allowed(user_id):
        return await query.answer("🔞 18+ sources require Premium and opt-in.", show_alert=True)
    source = str(row.get("key") or "all")
    name = str(row.get("name") or source)

    if context in SEARCH_CONTEXTS:
        saved = await set_search_source(user_id, source)
        await query.answer(
            f"Source: {name}" if saved else f"Source for this session: {name}"
        )
        if context == "search_results":
            return await _rerun_search(client, query, source)
        return await _return_to(client, query, context)

    session = user_episodes.get(user_id)
    if session is None:
        return await query.answer("❌ Download session expired. Search again.", show_alert=True)
    session["preferred_source"] = source
    await query.answer(f"Download source: {name}")
    return await _return_to(client, query, context)
