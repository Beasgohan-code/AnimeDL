"""Regression tests for the simple start card, feeds and complete help."""
from __future__ import annotations

import ast
import asyncio
import html
import os
import re
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "d")
os.environ.setdefault("BOT_TOKEN", "1:dummy")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("MONGO_URL", "")

import uikit
from animedl.telegram.command_catalog import all_commands
from animedl.telegram.rich_cards import (
    START_GREETING,
    _classic_fallback,
    feed_keyboard,
    help_pages,
    rss_feed_keyboard,
    rss_feeds_card,
    start_card,
    start_keyboard,
)


def run(coro):
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            raise RuntimeError("closed loop")
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)


def _callbacks(markup):
    return [
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
        if getattr(button, "callback_data", None)
    ]


def test_start_is_simple_and_has_working_feed_navigation():
    user = SimpleNamespace(first_name="<Ada>", last_name="Lovelace")
    card = start_card(user)
    assert START_GREETING in card
    assert "Search every installed source at once" in card
    assert "&lt;Ada&gt; Lovelace" in card
    assert "Admin panel" not in card
    callbacks = _callbacks(start_keyboard(1))
    assert "start_search" in callbacks
    assert "feeds" in callbacks
    assert "help" in callbacks
    assert "start" in _callbacks(feed_keyboard())
    assert "anime_feeds" in _callbacks(feed_keyboard())
    assert "rss_feeds" in _callbacks(feed_keyboard())


def test_help_contains_every_registered_command_and_stays_bounded():
    # Build the inventory from decorators as well as from the display catalog;
    # this catches a future command that is implemented but omitted from help.
    registered = set()
    roots = [Path("animedl/telegram/plugins"), Path("leechbot/commands")]
    for root in roots:
        for path in root.rglob("*.py"):
            source = path.read_text()
            try:
                tree = ast.parse(source)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for decorator in node.decorator_list:
                    text = ast.get_source_segment(source, decorator) or ""
                    if "filters.command" not in text:
                        continue
                    for match in re.finditer(
                        r"filters\.command\((\[[^\]]+\]|\"[^\"]+\"|'[^']+')", text
                    ):
                        try:
                            values = ast.literal_eval(match.group(1))
                        except (ValueError, SyntaxError):
                            continue
                        if isinstance(values, str):
                            values = [values]
                        registered.update(values)

    catalog_names = {command.split()[0].lstrip("/") for _g, command, _d in all_commands()}
    assert catalog_names == registered

    pages = help_pages(SimpleNamespace(first_name="<Ada>", last_name=""))
    combined = "\n".join(pages)
    for _group, command, _description in all_commands():
        assert html.escape(command, quote=False) in combined
    assert all(len(page) <= uikit.TEXT_LIMIT for page in pages)
    assert all(len(_classic_fallback(page)) <= uikit.TEXT_LIMIT for page in pages)
    assert "&lt;Ada&gt;" in pages[0]


def test_rss_cards_escape_feed_values_and_paginate():
    feeds = [
        {"id": index, "command": "tupload", "interval": 15,
         "url": f"https://example.test/<feed-{index}>?a=1&b=2"}
        for index in range(10)
    ]
    first = rss_feeds_card(feeds, 0)
    second = rss_feeds_card(feeds, 1)
    assert "&lt;feed-0&gt;?a=1&amp;b=2" in first
    assert "ID 9" in second
    assert "rss_feeds_1" in _callbacks(rss_feed_keyboard(0, 2))
    assert len(first) <= uikit.TEXT_LIMIT


def test_pasted_episode_link_opens_quality_picker_without_downloading(monkeypatch):
    from animedl.core.state import current_urls, user_episodes
    from animedl.telegram.plugins import search
    from animedl.telegram.plugins.callbacks import download as download_callbacks

    user_id = 8128
    monkeypatch.setattr(search.db, "is_admin", lambda _uid: _async_true())
    monkeypatch.setattr(search, "adult_allowed", lambda _uid: _async_false())
    captured = {}

    async def fake_quality(client, message):
        captured["message"] = message

    monkeypatch.setattr(download_callbacks, "show_quality_selection", fake_quality)
    message = SimpleNamespace(
        text="https://hianime.to/watch/frieren-123?ep=7",
        from_user=SimpleNamespace(id=user_id),
        chat=SimpleNamespace(id=444),
        id=9,
    )
    try:
        run(search.handle_url(object(), message))
        session = user_episodes[user_id]
        assert captured["message"] is message
        assert session["selected_qualities"] == ["auto"]
        assert session["direct_link"] is True
        assert session["episodes"][0]["url"] == message.text
        assert current_urls[user_id] == message.text
    finally:
        user_episodes.pop(user_id, None)
        current_urls.pop(user_id, None)


def test_normal_title_search_requests_all_sources(monkeypatch):
    from animedl.core.state import pending_queries
    from animedl.telegram.plugins import search

    user_id = 8129
    captured = {}
    monkeypatch.setattr(search.db, "is_admin", lambda _uid: _async_true())
    monkeypatch.setattr(search, "adult_allowed", lambda _uid: _async_false())

    async def fake_live(_client, _message, status, _query, keys, _adult):
        captured["keys"] = keys
        return [], status, {"outcomes": {}, "done": 0, "total": 0, "error": ""}

    async def fake_show(_client, target, _text, _markup=None, **_kwargs):
        return target

    monkeypatch.setattr(search, "_search_live", fake_live)
    monkeypatch.setattr(search, "show_card", fake_show)
    message = SimpleNamespace(
        text="Frieren", from_user=SimpleNamespace(id=user_id),
        chat=SimpleNamespace(id=445), id=10,
    )
    try:
        run(search.handle_url(object(), message))
        assert captured["keys"] is None
        assert pending_queries[user_id][0] == "Frieren"
    finally:
        pending_queries.pop(user_id, None)


async def _async_true():
    return True


async def _async_false():
    return False


def test_rich_card_callbacks_are_discovered_by_the_plugin_loader():
    """The buttons rendered here must have real registered callbacks."""
    import importlib
    from pyrogram.client import _plugin_handlers

    discovered = set()
    for path in Path("animedl/telegram/plugins").rglob("*.py"):
        module_name = ".".join(path.parent.parts + (path.stem,))
        module = importlib.import_module(module_name)
        for value in vars(module).values():
            for handler, _group in _plugin_handlers(value) or ():
                discovered.add(handler.callback.__name__)

    expected = {
        "feeds_menu", "anime_feeds", "rss_feeds", "rss_feeds_page",
        "help_page", "start_search", "search_page",
    }
    assert expected <= discovered
