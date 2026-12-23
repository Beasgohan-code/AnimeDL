"""Shared rich cards for AnimeDL navigation, search and progress screens.

The bot has historically mixed photo captions, classic HTML and Richgram.  This
module keeps the visual upgrade in one place: cards use the existing UI kit,
delivery always goes through Richgram with a classic HTML fallback, and callback
payloads stay compatible with the existing handlers.
"""
from __future__ import annotations

import html
import math

from wzgram import Client, filters
from wzgram.enums import ParseMode
from wzgram.errors import MessageNotModified

import uikit
from animedl import ui
from richgram import rich_caption, rich_thinking
from animedl.core.result_details import merge_result, safe_http_url


PAGE_SIZE = 8


def esc(value) -> str:
    return html.escape(str(value or ""), quote=False)


def _display_name(user) -> str:
    first = getattr(user, "first_name", None) or "there"
    last = getattr(user, "last_name", None) or ""
    return esc(" ".join(part for part in (first, last) if part))


def start_card(user) -> str:
    """A rich welcome card; no user-controlled value is inserted unescaped."""
    return (
        uikit.heading("✦ AnimeDL", level=2)
        + uikit.note(f"👋 Welcome, <b>{_display_name(user)}</b>! Your anime and file tools are ready.")
        + uikit.kv([
            ("🎬 Anime", "Search across sources and download episodes"),
            ("📥 Leech", "Upload links to Telegram or cloud storage"),
            ("⚡ Engine", "yt-dlp · aria2 · N_m3u8DL-RE"),
        ])
        + uikit.details(
            "🧭 Quick start",
            uikit.note("Send an anime title or a download link. Tap <b>Help</b> for commands and tips."),
        )
        + rich_thinking()
        + uikit.footer("multi-source anime downloader")
    )


def help_card(user) -> str:
    return (
        uikit.heading("📖 Help & commands", level=3)
        + uikit.note(f"Hello <b>{_display_name(user)}</b> — here is the quick reference.")
        + uikit.kv([
            ("/start", "Open the main menu"),
            ("/search", "Search without leaving the command bar"),
            ("/anime", "Look up an anime information card"),
            ("/settings", "Sources, downloads and preferences"),
            ("/history", "Continue watching"),
        ])
        + uikit.details(
            "💡 Download tips",
            uikit.note("Choose a source and quality, then tap download. Adult sources still require the configured Premium permission."),
        )
        + rich_thinking()
        + uikit.footer()
    )


def search_prompt_card() -> str:
    return (
        uikit.heading("🔍 Find your anime", level=3)
        + uikit.note("Type an anime title in this chat. You can also paste a supported download link.")
        + rich_thinking()
        + uikit.footer()
    )


def start_keyboard(user_id: int, *, is_admin: bool = False, console_url: str = ""):
    """Build the main menu without changing any established callback id."""
    rows = []
    if is_admin or user_id == _owner_id():
        rows.append([
            ui.btn("Admin panel", "admin_panel", icon="⚙️", color="primary"),
            ui.btn("Ongoing", "toggle_ongoing", icon="🔄", color="primary"),
        ])
        rows.append([ui.btn("Favorites", "favorites", icon="❤", color="success")])
    rows.append([
        ui.btn("Search anime", "start_search", icon="🔍", color="primary"),
        ui.btn("Help", "help", icon="📖", color="primary"),
    ])
    rows.append([
        ui.btn("About", "adl_about", icon="✦"),
        ui.btn("Close", "adl_close", icon="❌", color="danger"),
    ])
    if console_url:
        rows.append([ui.btn("Web console", url=console_url, icon="📊", color="primary")])
    return ui.kb(*rows)


def _owner_id() -> int:
    try:
        import config
        return int(getattr(config, "OWNER_ID", 0) or 0)
    except Exception:
        return 0


def _page_bounds(total: int, page: int, page_size: int = PAGE_SIZE):
    pages = max(1, math.ceil(total / page_size))
    page = max(0, min(int(page or 0), pages - 1))
    start = page * page_size
    return page, pages, total, start, min(start + page_size, total)


def _compact_display(value, limit: int):
    """Return a bounded preview and whether the complete value is elsewhere."""
    text = str(value or "")
    if len(text) <= limit:
        return text, False
    return text[:max(1, limit - 1)] + "…", True


def search_pages(query: str, results: list[dict], *, page_size: int = PAGE_SIZE, notice: str | None = None, caption_safe: bool = False):
    """Build matching card/keyboard pages using Telegram's text budget.

    Ordinary results retain the established page size.  If provider metadata is
    unusually large, fewer rows are packed onto a page.  A row which still cannot
    fit gets an explicitly labelled compact preview; its complete values remain
    available through the Details callback.
    """
    try:
        page_size = max(1, int(page_size))
    except (TypeError, ValueError):
        page_size = PAGE_SIZE
    total = len(results)
    query_preview, query_compact = _compact_display(query, 72)
    notice_preview, notice_compact = _compact_display(notice, 120)

    def base(page_label: str) -> str:
        text = (
            uikit.heading("🔍 Search results", level=3)
            + uikit.note(
                f"Query: <code>{esc(query_preview)}</code><br><b>{total}</b> result(s) · page {page_label}"
            )
        )
        if query_compact:
            text += uikit.note("Query preview; the full query was used for search.")
        if notice:
            text += uikit.note(esc(notice_preview))
            if notice_compact:
                text += uikit.note("Status preview shortened; search continues.")
        return text + rich_thinking()

    footer = uikit.footer(f"{total} result(s)")
    delivery_limit = uikit.CAPTION_LIMIT if caption_safe else uikit.TEXT_LIMIT

    def render(fragments, page_label: str) -> str:
        return base(page_label) + "".join(fragments) + footer

    def fits(fragments) -> bool:
        try:
            delivered = ui.premium(render(fragments, "999/999"))
            # Check both rich delivery and the classic fallback.  Normal search
            # cards use the text-message budget; photo/caption fallbacks opt in
            # to the smaller caption budget explicitly.
            return (
                len(delivered) <= delivery_limit - 100
                and len(rich_caption(delivered)) <= delivery_limit - 100
            )
        except Exception:
            return False

    def row_fragment(index: int, row: dict, title_limit=64, source_limit=48, kind_limit=32) -> str:
        row = row or {}
        title_full = str(row.get("title") or row.get("id") or "Untitled")
        source_full = str(row.get("source") or row.get("type") or row.get("site") or "AnimeDL")
        kind_full = str(row.get("type") or "ANIME")
        title, title_cut = _compact_display(title_full, title_limit)
        source, source_cut = _compact_display(source_full, source_limit)
        kind, kind_cut = _compact_display(kind_full, kind_limit)
        compact = title_cut or source_cut or kind_cut
        body = (
            f"<b>{esc(source)}</b> · {esc(kind)}"
            + (" · 🔞 18+" if row.get("adult") else "")
            + "<br>Tap the result title for full details, or Episodes to browse downloads."
        )
        if compact:
            body += "<br><i>Compact preview; full values are in Details.</i>"
        return uikit.details(f"{index + 1}. {esc(title)}", uikit.note(body))

    entries = []
    for index, row in enumerate(results):
        fragment = row_fragment(index, row)
        if not fits([fragment]):
            fragment = row_fragment(index, row, 32, 24, 16)
        if not fits([fragment]):
            # This is only a pathological fallback (for example, a huge run of
            # custom emoji).  It is explicit and never drops the result button.
            fragment = uikit.details(
                f"{index + 1}. Result", uikit.note("Compact result; open Details for full values.")
            )
        entries.append((index, fragment))

    groups = []
    current = []
    for entry in entries:
        if current and (len(current) >= page_size or not fits([item[1] for item in current] + [entry[1]])):
            groups.append(current)
            current = []
        current.append(entry)
    if current:
        groups.append(current)
    if not groups:
        groups = [[]]

    pages = []
    for page, group in enumerate(groups):
        label = f"{page + 1}/{len(groups)}"
        pages.append({
            "start": group[0][0] if group else 0,
            "end": group[-1][0] + 1 if group else 0,
            "card": render([item[1] for item in group], label),
        })
    return pages


def search_card(query: str, results: list[dict], page: int = 0, *, page_size: int = PAGE_SIZE, notice: str | None = None, caption_safe: bool = False) -> str:
    """Render one content-aware page of expandable, source-labelled results."""
    pages = search_pages(query, results, page_size=page_size, notice=notice, caption_safe=caption_safe)
    try:
        page = max(0, min(int(page or 0), len(pages) - 1))
    except (TypeError, ValueError):
        page = 0
    return pages[page]["card"]


def _text_chunks(value, limit: int = 240):
    """Split text without dropping characters or cutting HTML entities later.

    Escaping happens in the fragment factories, after this function has split
    the original value.  Whitespace is retained so pagination never silently
    changes the supplied metadata.
    """
    text = str(value or "")
    if not text:
        return [""]
    chunks = []
    while text:
        if len(text) <= limit:
            chunks.append(text)
            break
        cut = max(text.rfind(" ", 0, limit + 1), text.rfind("\n", 0, limit + 1))
        cut = cut + 1 if cut > 0 else limit
        chunks.append(text[:cut])
        text = text[cut:]
    return chunks


def result_details_pages(row: dict, info: dict | None = None, notice: str | None = None) -> list[str]:
    """Return complete rich cards which fit Telegram text *and* caption limits.

    A provider is allowed to return a long synopsis, huge episode title or a
    large episode list.  Each value is split into complete, escaped fragments;
    fragments are packed into pages using the actual rich and fallback renderers.
    No content is replaced by an ellipsis or a log-only truncation notice.
    """
    data = merge_result(row, info)
    base = (
        uikit.heading("ℹ️ Anime details", level=3)
        + uikit.note("Complete metadata for the selected result")
        + rich_thinking()
    )
    footer = uikit.footer("Selected result")
    text_budget = min(uikit.TEXT_LIMIT - 120, 3600)
    caption_budget = uikit.CAPTION_LIMIT - 80

    def render(fragments) -> str:
        return base + "".join(fragments) + footer

    def fits(fragments) -> bool:
        try:
            delivered = ui.premium(render(fragments))
            return (
                len(delivered) <= text_budget
                and len(rich_caption(delivered)) <= caption_budget
            )
        except Exception:
            return False

    fragments = []

    def add_text(value, factory, initial_limit: int = 240):
        """Add a value, recursively splitting only when a rendered fragment is too big."""
        text = str(value or "")
        # Keep ordinary values in one compact section.  Splitting is a fallback,
        # not a fixed page size, which avoids dozens of mostly-empty pages.
        whole = factory(text)
        if fits([whole]):
            fragments.append(whole)
            return
        for chunk in _text_chunks(text, initial_limit):
            fragment = factory(chunk)
            if fits([fragment]):
                fragments.append(fragment)
            elif len(chunk) > 1:
                cut = len(chunk) // 2
                add_text(chunk[:cut], factory, cut)
                add_text(chunk[cut:], factory, len(chunk) - cut)
            else:
                raise ValueError("A details fragment cannot fit Telegram's limits")

    if notice:
        add_text(notice, lambda chunk: uikit.note(esc(chunk)), 180)

    title = data.get("title") or data.get("id") or "Untitled"
    add_text(title, lambda value: uikit.heading(esc(value), level=3), 120)

    metadata = [
        ("Source", data.get("source") or data.get("site") or "AnimeDL"),
        ("Type", data.get("type") or "ANIME"),
        ("Access", "18+" if data.get("adult") else "Standard"),
        ("Year", data.get("year")),
        ("Rating", data.get("rating")),
        ("Status", data.get("status")),
        ("Episodes", data.get("episode_count")),
        ("Genres", data.get("genres")),
        ("Provider", data.get("provider")),
        ("Result ID", data.get("id")),
    ]
    metadata_rows = []
    for label, value in metadata:
        if value is None or value == "" or value == []:
            continue
        if isinstance(value, (list, tuple, set)):
            value = ", ".join(str(item) for item in value)
        metadata_rows.append((label, value))
    if metadata_rows:
        whole_metadata = uikit.kv([
            (label, uikit.code(value)) for label, value in metadata_rows
        ])
        if fits([whole_metadata]):
            fragments.append(whole_metadata)
        else:
            for label, value in metadata_rows:
                add_text(
                    value,
                    lambda chunk, label=label: uikit.kv([(label, uikit.code(chunk))]), 160,
                )

    description = data.get("description") or ""
    if description:
        add_text(
            description,
            lambda chunk: uikit.details("Synopsis", uikit.note(esc(chunk)), open=True),
            280,
        )
    else:
        fragments.append(uikit.note("No synopsis was supplied by this source."))

    episodes = data.get("episodes") or []
    for index, episode in enumerate(episodes, 1):
        number = episode.get("num") or index
        title_text = episode.get("title") or f"Episode {number}"
        rows = [("Number", number), ("Title", title_text)]
        if episode.get("url"):
            rows.append(("URL", episode.get("url")))
        whole_episode = uikit.details(
            f"Episode {index}",
            uikit.kv([(label, uikit.code(value)) for label, value in rows]),
            open=True,
        )
        if fits([whole_episode]):
            fragments.append(whole_episode)
            continue
        # If one episode is unusually large, retain every field across pages.
        add_text(number, lambda chunk: uikit.kv([("Episode number", uikit.code(chunk))]), 80)
        add_text(
            title_text,
            lambda chunk: uikit.details("Episode title", uikit.note(esc(chunk)), open=True),
            180,
        )
        if episode.get("url"):
            add_text(
                episode.get("url"),
                lambda chunk: uikit.kv([("Episode URL", uikit.code(chunk))]), 160,
            )
    if not episodes:
        fragments.append(uikit.note("No episode list was supplied by this source."))

    pages = []
    current = []
    for fragment in fragments:
        if current and not fits(current + [fragment]):
            pages.append(render(current))
            current = []
        current.append(fragment)
    if current or not pages:
        pages.append(render(current))
    return pages


def result_details_card(row: dict, info: dict | None = None) -> str:
    """Backward-compatible first page; navigation uses ``result_details_pages``."""
    return result_details_pages(row, info)[0]


def result_details_keyboard(index: int, row: dict, page: int = 0, pages: int = 1):
    """Actions for a details card; episode callbacks stay backwards compatible."""
    data = merge_result(row)
    buttons = []
    source_url = safe_http_url(data.get("canonical") or data.get("url"))
    cover_url = safe_http_url(data.get("cover") or data.get("image"))
    if source_url:
        buttons.append([ui.btn("Open source", url=source_url, icon="↗️")])
    if cover_url:
        buttons.append([ui.btn("View cover", url=cover_url, icon="🖼️")])
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(ui.btn("Previous details", f"anime_details_ix_{index}_{page - 1}", icon="⬅️"))
        nav.append(ui.btn(f"Details {page + 1}/{pages}", f"anime_details_ix_{index}_{page}", icon="📄"))
        if page + 1 < pages:
            nav.append(ui.btn("Next details", f"anime_details_ix_{index}_{page + 1}", icon="➡️"))
        buttons.append(nav)
    if data.get("id"):
        buttons.append([
            ui.btn("Browse episodes", f"anime_ix_{index}", icon="📥", color="success")
        ])
    buttons.append([
        ui.btn("Back to results", "back_to_search", icon="⬅️"),
        ui.btn("Close", "adl_close", icon="❌", color="danger"),
    ])
    return ui.kb(*buttons)


def download_status_card(text: str, title: str = "📥 Download") -> str:
    """Wrap a classic status fragment in the shared rich download layout."""
    return uikit.panel(title, text, level=3)


def progress_card(title: str, status: str, percent: float = 0, pairs=()) -> str:
    percent = max(0.0, min(100.0, float(percent or 0)))
    return (
        uikit.panel(title, uikit.note(status), level=3)
        + f"<blockquote><code>{uikit.bar(percent)}</code> <b>{percent:.1f}%</b></blockquote>"
        + (uikit.kv(pairs) if pairs else "")
    )


def result_keyboard(results: list[dict], page: int = 0, *, page_size: int = PAGE_SIZE, query: str = "", notice: str | None = None, caption_safe: bool = False, labeler=None):
    """Keep global indexes and provide separate details/episode actions.

    The title opens the new rich details card.  The companion Episodes button
    retains ``anime_ix_*`` so existing messages and download flows keep working.
    The same query/notice and content-aware layout are used as ``search_card``.
    """
    pages = search_pages(query, results, page_size=page_size, notice=notice, caption_safe=caption_safe)
    try:
        page = max(0, min(int(page or 0), len(pages) - 1))
    except (TypeError, ValueError):
        page = 0
    current = pages[page]
    rows = []
    for index in range(current["start"], current["end"]):
        row = results[index] or {}
        if labeler is not None:
            label = labeler(row)
        else:
            title = str(row.get("title") or row.get("id") or "Untitled").replace("\n", " ")
            label, _ = _compact_display(title, 42)
            label = f"{index + 1}. {label}"
        rows.append([
            ui.btn(label, f"anime_details_ix_{index}", icon="ℹ️", color="primary"),
            ui.btn("Episodes", f"anime_ix_{index}", icon="📺"),
        ])
    nav = []
    if page > 0:
        nav.append(ui.btn("Previous", f"search_page_{page - 1}", icon="⬅️"))
    nav.append(ui.btn(f"{page + 1}/{len(pages)}", f"search_page_{page}", icon="📄"))
    if page + 1 < len(pages):
        nav.append(ui.btn("Next", f"search_page_{page + 1}", icon="➡️"))
    if nav:
        rows.append(nav)
    rows.append([
        ui.btn("New search", "start_search", icon="🔍", color="primary"),
        ui.btn("Close", "adl_close", icon="❌", color="danger"),
    ])
    return ui.kb(*rows)


async def show_card(client, target, html_text: str, markup=None, *, picture=None, edit: bool = False):
    """Edit a card, or replace an old photo menu safely.

    Richgram cannot turn an existing photo caption into a rich text message.
    In that case a new rich card is sent and the old photo is removed only
    after the replacement was delivered successfully.  ``edit=True`` is used
    for status messages that already exist; ordinary commands still reply.
    """
    is_callback = hasattr(target, "data") and getattr(target, "message", None) is not None
    message = target.message if is_callback else (target if edit else None)
    if message is not None:
        edited = await uikit.edit(message, html_text, client=client, reply_markup=markup)
        if edited is not None:
            return edited

        # A text message can still be updated with the classic fallback.  Do
        # not create a duplicate merely because the content was unchanged.
        is_photo = bool(getattr(message, "photo", None) or getattr(message, "caption", None))
        if not is_photo:
            try:
                result = await message.edit_text(
                    rich_caption(html_text), parse_mode=ParseMode.HTML,
                    reply_markup=markup,
                )
                # Some clients return None for a successful/no-op edit.  That
                # is different from an exception; don't send a duplicate card.
                return result if result is not None else message
            except MessageNotModified:
                return message
            except Exception:
                return None

        sent = await uikit.send(client, message.chat.id, html_text, reply_markup=markup)
        if sent is None:
            try:
                sent = await message.reply(
                    rich_caption(html_text), parse_mode=ParseMode.HTML,
                    reply_markup=markup,
                )
            except Exception:
                sent = None
        if sent is not None:
            try:
                await message.delete()
            except Exception:
                pass
        return sent

    if hasattr(target, "chat"):
        sent = await uikit.reply(target, html_text, client=client, reply_markup=markup)
        if sent is not None:
            return sent
        try:
            return await target.reply(
                rich_caption(html_text), parse_mode=ParseMode.HTML,
                reply_markup=markup,
            )
        except Exception:
            return None
    return await uikit.send(client, target, html_text, reply_markup=markup)


@Client.on_callback_query(filters.regex(r"^start_search$"))
async def start_search(client: Client, callback_query):
    """Start a normal text search instead of relying on stale /anime state."""
    markup = ui.kb([
        ui.btn("Back", "start", icon="⬅️"),
        ui.btn("Close", "adl_close", icon="❌", color="danger"),
    ])
    await show_card(client, callback_query, search_prompt_card(), markup)
    try:
        await callback_query.answer("Type an anime title or link")
    except Exception:
        pass


@Client.on_callback_query(filters.regex(r"^search_page_"))
async def search_page(client: Client, callback_query):
    """Navigate an already authorized result set using the pressing user's state."""
    from animedl.core.state import user_search_pages, user_search_queries, user_search_results

    user_id = callback_query.from_user.id
    results = user_search_results.get(user_id) or []
    if not results:
        return await callback_query.answer("This result list expired. Search again.", show_alert=True)
    try:
        page = int(callback_query.data.rsplit("_", 1)[-1])
    except (TypeError, ValueError):
        page = 0
    query = user_search_queries.get(user_id) or ""
    user_search_pages[user_id] = page
    markup = result_keyboard(results, page, query=query)
    await show_card(client, callback_query, search_card(query, results, page), markup)
    try:
        await callback_query.answer()
    except Exception:
        pass
