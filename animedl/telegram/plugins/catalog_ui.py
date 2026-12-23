"""Richgram source browser and catalog commands for AnimeDL."""
from __future__ import annotations

import html

from wzgram import Client, filters

import config
from animedl import ui
from animedl.core.database import db
from animedl.scraper import catalog

PAGE_SIZE = 12


def _esc(value) -> str:
    return html.escape(str(value or ""), quote=False)


async def _authorized(target) -> bool:
    # CallbackQuery.from_user is the pressing user; Message.from_user on the
    # message being edited is the bot and must never be used for authorization.
    user = getattr(target, "from_user", None)
    if user is None:
        user = getattr(getattr(target, "message", None), "from_user", None)
    if user is None:
        return False
    return user.id == config.OWNER_ID or await db.is_admin(user.id)


async def _adult_enabled() -> bool:
    try:
        return config.as_bool(await db.get_user_setting(
            0, "allow_adult", config.ALLOW_ADULT))
    except Exception:
        return False


async def _set_adult(enabled: bool) -> None:
    # Persist first: a failed write must not leave the runtime switch enabled
    # while the owner believes the change was saved.
    await db.set_user_setting(0, "allow_adult", bool(enabled))
    config.ALLOW_ADULT = bool(enabled)


def _page(rows: list[dict], page: int) -> tuple[list[dict], int, int]:
    pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, pages - 1))
    start = page * PAGE_SIZE
    return rows[start:start + PAGE_SIZE], page, pages


def _keyboard(rows: list[dict], page: int, pages: int, adult: bool):
    buttons = []
    for row in rows:
        label = f"{'18+ ' if row['adult'] else ''}{row['name']} · {row['key']}"
        buttons.append([ui.btn(label[:55], f"source_pick_{row['key']}",
                               icon="🔞" if row["adult"] else "🌐")])
    nav = []
    if page:
        nav.append(ui.btn("Previous", f"sources_page_{page - 1}", icon="⬅️"))
    if page + 1 < pages:
        nav.append(ui.btn("Next", f"sources_page_{page + 1}", icon="➡️"))
    if nav:
        buttons.append(nav)
    buttons.append([
        ui.btn("All sources", "source_pick_all", icon="🌐"),
        ui.btn("18+ On" if adult else "18+ Off", "toggle_adult", icon="🔞",
               color="green" if adult else "blue"),
        ui.btn("Close", "adl_cancel", icon="❌", color="red"),
    ])
    return ui.kb(*buttons)


async def _render_sources(client, target, page: int = 0):
    rows = catalog.source_rows(include_adult=True)
    chunk, page, pages = _page(rows, page)
    adult = await _adult_enabled()
    text = (ui.head("🌐 Anime sources")
            + ui.note(f"<b>{len(rows)} sources</b> · {sum(row['adult'] for row in rows)} marked 18+<br>Page {page + 1}/{pages}")
            + ui.table(["Source", "Key"], [[_esc(row["name"]), _esc(row["key"])] for row in chunk]))
    return await ui.show(client, target, text, _keyboard(chunk, page, pages, adult))


@Client.on_message(filters.private & filters.command("sources"))
async def sources_command(client: Client, message):
    if not await _authorized(message):
        return await ui.send(client, message.chat.id, ui.note("❌ <b>Admins only.</b>"))
    await _render_sources(client, message)


@Client.on_callback_query(filters.regex(r"^sources_page_"))
async def sources_page(client: Client, query):
    if not await _authorized(query):
        return await ui.toast(query, "Admins only", True)
    page = int(query.data.rsplit("_", 1)[-1])
    await _render_sources(client, query, page)


@Client.on_callback_query(filters.regex(r"^source_pick_"))
async def source_pick(client: Client, query):
    if not await _authorized(query):
        return await ui.toast(query, "Admins only", True)
    key = query.data[len("source_pick_"):]
    if key == "all":
        await db.set_user_setting(0, "active_source", "all")
        return await ui.toast(query, "Searching all anime sources")
    row = next((row for row in catalog.source_rows() if row["key"] == key), None)
    if row is None:
        return await ui.toast(query, "Unknown source", True)
    if row["adult"]:
        await _set_adult(True)
    await db.set_user_setting(0, "active_source", key)
    await ui.toast(query, f"Source set: {row['name']}")
    await ui.show(client, query, ui.head("🌐 Source selected")
                  + ui.note(f"<b>{_esc(row['name'])}</b><br>Send an anime title to search this source."))


@Client.on_callback_query(filters.regex(r"^toggle_adult$"))
async def toggle_adult(client: Client, query):
    if not await _authorized(query):
        return await ui.toast(query, "Admins only", True)
    enabled = not await _adult_enabled()
    await _set_adult(enabled)
    await ui.toast(query, f"18+ sources {'enabled' if enabled else 'disabled'}")
    await _render_sources(client, query)


@Client.on_message(filters.private & filters.command("search"))
async def search_command(client: Client, message):
    parts = (message.text or "").split(maxsplit=1)
    query = parts[1].strip() if len(parts) > 1 else ""
    if not query:
        return await ui.send(client, message.chat.id,
                             ui.note("Usage: <code>/search anime title</code>"))
    # Reuse the established text/URL handler, including its admin check and
    # download URL handling, rather than registering a competing handler.
    from .search import handle_url
    message.text = query
    await handle_url(client, message)


@Client.on_message(filters.private & filters.command("adult"))
async def adult_command(client: Client, message):
    if not await _authorized(message):
        return await ui.send(client, message.chat.id, ui.note("❌ <b>Admins only.</b>"))
    parts = (message.text or "").split()
    value = parts[1].lower() if len(parts) > 1 else ""
    if value not in ("on", "off"):
        return await ui.send(client, message.chat.id,
                             ui.note("Usage: <code>/adult on</code> or <code>/adult off</code>"))
    await _set_adult(value == "on")
    await ui.send(client, message.chat.id, ui.head("🔞 Adult sources")
                  + ui.note(f"18+ sources are now <b>{value.upper()}</b>."))


@Client.on_message(filters.private & filters.command("engines"))
async def engines_command(client: Client, message):
    if not await _authorized(message):
        return await ui.send(client, message.chat.id, ui.note("❌ <b>Admins only.</b>"))
    rows = catalog.engine_status()
    ready = sum(bool(row.get("installed")) for row in rows)
    total = len(rows)
    # Keep the detailed inventory in catalog.engine_status() for diagnostics,
    # but do not turn it into a user-facing list of technologies.
    text = (
        ui.head("⚙️ Download service health")
        + ui.note(
            f"<b>{ready}/{total}</b> internal services are ready.<br>"
            "Downloads use automatic fallback when a service is unavailable."
        )
        + ui.kv([
            ("Status", "✅ Ready" if total and ready == total else "⚠️ Degraded"),
            ("Recovery", "Automatic"),
        ])
    )
    await ui.send(client, message.chat.id, text)
