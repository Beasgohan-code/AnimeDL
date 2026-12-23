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


def search_card(query: str, results: list[dict], page: int = 0, *, page_size: int = PAGE_SIZE) -> str:
    """Render one page of expandable, source-labelled result cards."""
    page, pages, total, start, end = _page_bounds(len(results), page, page_size)
    body = (
        uikit.heading("🔍 Search results", level=3)
        + uikit.note(f"Query: <code>{esc(query)}</code><br><b>{total}</b> result(s) · page {page + 1}/{pages}")
    )
    for index, row in enumerate(results[start:end], start + 1):
        row = row or {}
        title = esc(row.get("title") or row.get("id") or "Untitled")
        source = esc(row.get("source") or row.get("type") or row.get("site") or "AnimeDL")
        kind = esc(row.get("type") or "ANIME")
        adult = " · 🔞 18+" if row.get("adult") else ""
        body += uikit.details(
            f"{index}. {title}",
            uikit.note(f"<b>{source}</b> · {kind}{adult}<br>Use the matching button below to view episodes."),
        )
    return body + rich_thinking() + uikit.footer(f"{total} result(s)")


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


def result_keyboard(results: list[dict], page: int = 0, *, page_size: int = PAGE_SIZE):
    """Keep global result indexes so existing ``anime_ix_*`` handlers work."""
    page, pages, total, start, end = _page_bounds(len(results), page, page_size)
    rows = []
    for index, row in enumerate(results[start:end], start):
        row = row or {}
        title = str(row.get("title") or row.get("id") or "Untitled").replace("\n", " ")
        label = f"{index + 1}. {title[:48]}"
        rows.append([ui.btn(label, f"anime_ix_{index}", icon="📺", color="primary")])
    nav = []
    if page > 0:
        nav.append(ui.btn("Previous", f"search_page_{page - 1}", icon="⬅️"))
    nav.append(ui.btn(f"{page + 1}/{pages}", f"search_page_{page}", icon="📄"))
    if page + 1 < pages:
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
    from animedl.core.state import user_search_queries, user_search_results

    user_id = callback_query.from_user.id
    results = user_search_results.get(user_id) or []
    if not results:
        return await callback_query.answer("This result list expired. Search again.", show_alert=True)
    try:
        page = int(callback_query.data.rsplit("_", 1)[-1])
    except (TypeError, ValueError):
        page = 0
    query = user_search_queries.get(user_id) or ""
    markup = result_keyboard(results, page)
    await show_card(client, callback_query, search_card(query, results, page), markup)
    try:
        await callback_query.answer()
    except Exception:
        pass
