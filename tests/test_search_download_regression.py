"""Offline regressions for live search and provider download routing."""
from __future__ import annotations

import asyncio
import os
from queue import Queue
from types import SimpleNamespace

os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "d")
os.environ.setdefault("BOT_TOKEN", "1:dummy")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")


def run(coro):
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            raise RuntimeError("closed loop")
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)


def test_catalog_streams_source_progress_and_new_results(monkeypatch):
    from animedl.scraper import catalog

    monkeypatch.setattr(catalog.anime_sites, "SITES", {
        "slow": SimpleNamespace(adult=False),
        "fast": SimpleNamespace(adult=False),
    })
    monkeypatch.setattr(catalog, "SEARCH_LANES", 2)
    monkeypatch.setattr(catalog, "SEARCH_TIMEOUT", 0.05)

    async def fake_search(key, query, allow_adult=None):
        if key == "slow":
            await asyncio.sleep(0.03)
        return [{"title": f"Query {key}", "id": key, "source": key}]

    monkeypatch.setattr(catalog, "search_site", fake_search)
    events = []

    async def on_found(rows, total):
        events.append(("found", [row["id"] for row in rows], total))

    rows = run(catalog.search_all(
        "query", keys=["slow", "fast"], deadline=0.2,
        progress=lambda done, total: events.append(("progress", done, total)),
        on_source=lambda key, outcome, done, total: events.append(
            ("source", key, outcome, done, total)),
        on_found=on_found,
    ))

    assert [row["id"] for row in rows] == ["fast", "slow"]
    assert ("source", "fast", "1 found", 1, 2) in events
    assert ("source", "slow", "1 found", 2, 2) in events
    assert ("found", ["fast"], 1) in events
    assert ("found", ["slow"], 2) in events
    assert ("progress", 2, 2) in events


def test_default_search_includes_every_installed_source(monkeypatch):
    from animedl.scraper import catalog

    monkeypatch.setattr(catalog, "_provider_source_keys", lambda: ["provider"])
    monkeypatch.setattr(catalog, "_legacy_source_keys", lambda: ["legacy"])
    monkeypatch.setattr(catalog.anime_sites, "SITES", {
        "legacy": SimpleNamespace(adult=False),
        "other": SimpleNamespace(adult=False),
    })
    monkeypatch.setattr(catalog, "SEARCH_LANES", 3)
    monkeypatch.setattr(catalog, "SEARCH_TIMEOUT", 0.05)
    calls = []

    async def fake_search(key, query, allow_adult=None):
        calls.append(key)
        return []

    monkeypatch.setattr(catalog, "search_site", fake_search)
    run(catalog.search_all("query", keys=None, deadline=0.2))
    assert set(calls) == {"provider", "legacy", "other"}


def test_slow_progress_callback_does_not_discard_completed_sources(monkeypatch):
    from animedl.scraper import catalog

    monkeypatch.setattr(catalog.anime_sites, "SITES", {
        "fast": SimpleNamespace(adult=False),
        "slow": SimpleNamespace(adult=False),
    })
    monkeypatch.setattr(catalog, "SEARCH_LANES", 2)
    monkeypatch.setattr(catalog, "SEARCH_TIMEOUT", 0.05)

    async def fake_search(key, query, allow_adult=None):
        if key == "slow":
            await asyncio.sleep(0.03)
        return [{"title": key, "id": key, "source": key}]

    async def slow_callback(rows, total):
        await asyncio.sleep(0.2)

    monkeypatch.setattr(catalog, "search_site", fake_search)
    rows = run(catalog.search_all(
        "query", keys=["fast", "slow"], deadline=0.08,
        on_found=slow_callback,
    ))
    assert {row["id"] for row in rows} == {"fast", "slow"}


def test_provider_search_keeps_namespaced_provider_callback_contract(monkeypatch):
    import anime_sources
    from animedl.scraper import catalog

    monkeypatch.setattr(
        anime_sources, "search_provider",
        lambda key, query: [{"id": f"{key}:show", "title": "Query", "type": "TV"}],
    )
    rows = run(catalog.search_site("allanime", "query"))

    assert len(rows) == 1
    row = rows[0]
    assert row["id"] == "allanime:show"
    assert row["provider"] == "allanime"
    assert row["catalog"] is False
    assert "animetsu" in {item["key"] for item in catalog.source_rows()}
    assert "tokyoinsider" in {item["key"] for item in catalog.source_rows()}


def test_live_search_shows_first_results_without_reordering_indexes(monkeypatch):
    from animedl.core.state import user_search_queries, user_search_results
    from animedl.telegram.plugins import search as search_plugin

    rows = [
        {"id": "a:1", "title": "One", "source": "A", "type": "TV", "catalog": False},
        {"id": "b:2", "title": "Two", "source": "B", "type": "TV", "catalog": False},
    ]

    async def fake_search(query, keys=None, allow_adult=None, on_source=None,
                          on_found=None, **kwargs):
        await on_source("a", "1 found", 1, 2)
        await on_found([rows[0]], 1)
        await on_source("b", "1 found", 2, 2)
        await on_found([rows[1]], 2)
        # A final re-rank must not move rows that already have callback buttons.
        return list(reversed(rows))

    cards, markups = [], []

    async def fake_show(client, target, text, markup=None, **kwargs):
        cards.append(text)
        markups.append(markup)
        return target

    monkeypatch.setattr(search_plugin.catalog, "search_all", fake_search)
    monkeypatch.setattr(search_plugin, "show_card", fake_show)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=991), chat=SimpleNamespace(id=1), id=5,
    )
    try:
        results, _status, meta = run(search_plugin._search_live(
            object(), message, object(), "query", None, False,
        ))
        assert [row["id"] for row in results] == ["a:1", "b:2"]
        assert len(cards) >= 3
        assert any("Live search" in card and "One" in card for card in cards)
        assert all("<tg-thinking>" in card for card in cards)
        callbacks = [
            button.callback_data
            for row in markups[-1].inline_keyboard for button in row
            if getattr(button, "callback_data", None)
        ]
        assert "anime_details_ix_0" in callbacks and "anime_details_ix_1" in callbacks
        assert meta["done"] == 2 and meta["outcomes"]["b"] == "1 found"
    finally:
        user_search_results.pop(991, None)
        user_search_queries.pop(991, None)


def test_provider_download_returns_failure_without_legacy_retry(monkeypatch, tmp_path):
    import anime_sources
    from animedl.scraper.animedltv import AnimeTVDownloader

    calls = []

    def fake_download(*args, **kwargs):
        calls.append((args, kwargs))
        return False

    def no_legacy(self):
        raise AssertionError("provider URL must not construct the legacy downloader")

    monkeypatch.setattr(anime_sources, "download_provider_episode", fake_download)
    monkeypatch.setattr(AnimeTVDownloader, "_legacy_downloader", no_legacy)
    downloader = AnimeTVDownloader(download_path=tmp_path, progress_queue=Queue())

    assert downloader.download_episode("allanime://show/1", quality="720") is False
    assert len(calls) == 1
    assert calls[0][1]["quality"] == "720"
    assert calls[0][1]["download_path"] == tmp_path


def test_provider_error_reaches_download_card_without_generic_retries(monkeypatch):
    import anime_sources
    from animedl.telegram import download

    calls = []

    def fail(*args, **kwargs):
        calls.append((args, kwargs))
        raise RuntimeError("provider offline")

    class Client:
        async def edit_message_text(self, *args, **kwargs):
            raise RuntimeError("rich edit unavailable")

        async def send_rich_message(self, **kwargs):
            raise RuntimeError("rich unavailable")

        async def send_message(self, **kwargs):
            raise RuntimeError("classic unavailable")

    class Status:
        id = 7
        photo = None
        caption = None
        chat = SimpleNamespace(id=10)

        def __init__(self):
            self.edits = []

        async def edit_text(self, text, **kwargs):
            self.edits.append(text)
            return self

    monkeypatch.setattr(anime_sources, "download_provider_episode", fail)
    status = Status()
    message = SimpleNamespace(chat=SimpleNamespace(id=10))
    uploaded, _ = run(download.__handle_download_internal(
        Client(), message, "allanime://show/1", status,
        False, "720", 10, None, None, None, 10, None, False,
    ))

    assert uploaded == []
    assert len(calls) == 1
    assert any("provider offline" in text for text in status.edits)
    assert not any("after 3 attempts" in text for text in status.edits)


def test_monitor_keeps_uploading_after_a_nonfatal_quality_error(monkeypatch, tmp_path):
    import time
    from animedl.telegram import download

    filename = tmp_path / "show.mkv"
    filename.write_bytes(b"video")

    class Downloader:
        def __init__(self, progress_queue=None, **kwargs):
            self.progress_queue = progress_queue

        def download_episode(self, *args, **kwargs):
            self.progress_queue.put({"error": "360p unavailable"})
            time.sleep(0.08)
            self.progress_queue.put({
                "finished": True, "filename": str(filename), "title": "Show",
            })
            return True

    class Client:
        def __init__(self):
            self.documents = []

        async def edit_message_text(self, *args, **kwargs):
            raise RuntimeError("rich edit unavailable")

        async def send_rich_message(self, **kwargs):
            raise RuntimeError("rich unavailable")

        async def send_message(self, **kwargs):
            raise RuntimeError("classic unavailable")

        async def send_document(self, chat_id, **kwargs):
            self.documents.append((chat_id, kwargs))
            return SimpleNamespace(id=99, caption=kwargs.get("caption") or "")

        async def get_chat(self, chat_id):
            return SimpleNamespace(type="channel", title="Target")

    class Status:
        id = 7
        photo = None
        caption = None
        chat = SimpleNamespace(id=10)

        def __init__(self):
            self.edits = []

        async def edit_text(self, text, **kwargs):
            self.edits.append(text)
            return self

    monkeypatch.setattr(download, "AnimeTVDownloader", Downloader)
    client = Client()
    status = Status()
    message = SimpleNamespace(chat=SimpleNamespace(id=10))
    uploaded, _ = run(download.__handle_download_internal(
        client, message, "allanime://show/1", status,
        False, "all", 10, None, None, None, 10, None, False,
    ))

    assert len(uploaded) == 1
    assert len(client.documents) == 1
    assert any("ᴄᴏᴍᴘʟᴇᴛᴇ" in text for text in status.edits)
    assert not any("ɴᴏ ғɪʟᴇꜱ" in text for text in status.edits)


def test_hianime_listing_accepts_legacy_data_id_urls():
    from anime_sources.hianime import HianimeSource

    listing = (
        '<a class="ep-item" data-id="99" data-number="2">Episode 2</a>'
        '<a class="ep-item" data-number="3" data-id="100">Episode 3</a>'
    )
    assert HianimeSource._listing_episode(listing, "2") == ("99", "2")
    assert HianimeSource._listing_episode(listing, "99", legacy=True) == ("99", "2")
    assert HianimeSource._listing_episode(listing, "3") == ("100", "3")


def test_tokyoinsider_accepts_engine_and_legacy_resolve_calls(monkeypatch):
    from anime_sources.base import is_provider_url, provider_id_for_url
    from anime_sources.tokyoinsider import TokyoInsiderSource

    url = "https://www.tokyoinsider.com/show/episode/2"
    assert is_provider_url(url)
    assert provider_id_for_url(url) == "tokyoinsider"

    source = TokyoInsiderSource()
    page = (
        '<div id="inner_page"><div class="finfo">1280x720 '
        '<a href="https://cdn.invalid/show.mp4">download</a></div></div>'
    )
    monkeypatch.setattr(source, "_get", lambda _url: page)

    resolved = source.resolve(url)
    assert resolved.ep_num == "2"
    assert resolved.title == "Show"
    assert resolved.streams[0].url == "https://cdn.invalid/show.mp4"

    legacy = source.resolve("/show", "3", "2")
    assert legacy.ep_num == "3" and legacy.season == "2"
