"""Offline regressions for the shared anime result details UI."""
from __future__ import annotations

import asyncio
import os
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


def test_normalize_provider_objects_without_losing_episodes():
    from animedl.core.result_details import normalize_result

    class Episode:
        def __init__(self):
            self.number = 7
            self.title = "The journey continues"
            self.url = "https://example.com/episode/7"

    class Result:
        def __init__(self):
            self.id = "provider:show"
            self.title = "A show"
            self.provider = "provider"
            self.episodes = [Episode()]
            self.private_transport = {"secret": True}

    result = normalize_result(Result())
    assert result["id"] == "provider:show"
    assert result["episode_count"] == 1
    assert result["episodes"][0]["num"] == "7"
    assert result["episodes"][0]["url"] == "https://example.com/episode/7"
    assert "private_transport" not in result
    assert "episodes" not in normalize_result(Result(), include_episodes=False)


def test_details_pages_are_complete_and_within_both_telegram_limits():
    from animedl.telegram.rich_cards import result_details_pages
    from richgram import rich_caption
    import uikit

    row = {
        "id": "demo:long",
        "title": "Long title " * 40,
        "source": "Demo",
        "description": "Synopsis marker " * 300 + "END_SYNOPSIS",
        "episodes": [
            {
                "num": str(index),
                "title": f"Episode {index} " + "title " * 30,
                "url": f"https://example.com/episode/{index}/" + "x" * 250,
            }
            for index in range(1, 16)
        ],
    }
    pages = result_details_pages(row)
    assert len(pages) > 1
    from animedl import ui

    assert all(len(page) <= uikit.TEXT_LIMIT for page in pages)
    assert all(len(rich_caption(page)) <= uikit.CAPTION_LIMIT for page in pages)
    assert all(len(ui.premium(page)) <= uikit.TEXT_LIMIT for page in pages)
    assert all(len(rich_caption(ui.premium(page))) <= uikit.CAPTION_LIMIT for page in pages)
    joined = "\n".join(pages)
    assert "END_SYNOPSIS" in joined
    assert "Episode 15" in joined
    assert "https://example.com/episode/15/" in joined
    assert "truncated" not in joined.casefold()


def test_details_callback_selects_exact_result_and_keeps_legacy_episode_callback(monkeypatch):
    from animedl.core.state import user_result_details, user_search_results
    from animedl.telegram.plugins.callbacks import anime

    rows = [
        {"id": "provider:first", "title": "First result", "source": "One"},
        {"id": "provider:second", "title": "Second result", "source": "Two"},
    ]
    user_search_results[991] = rows
    user_result_details.pop("991:1", None)
    calls = []

    async def fake_load(row, _allowed):
        calls.append(row["id"])
        return {
            "description": "Details for the selected row",
            "canonical": "https://provider.example/series/second",
            "cover": "https://images.example/second.jpg",
            "episodes": [{"num": "1", "title": "Selected episode", "url": "https://example.com/1"}],
        }

    captured = {}

    async def fake_show(_client, _target, card, markup=None, **_kwargs):
        captured["card"] = card
        captured["markup"] = markup
        return "updated"

    async def fake_allowed(_user_id):
        return False

    async def answer(*_args, **_kwargs):
        return None

    monkeypatch.setattr(anime, "_load_result_details", fake_load)
    monkeypatch.setattr(anime, "adult_allowed", fake_allowed)
    monkeypatch.setattr(anime, "show_card", fake_show)
    query = SimpleNamespace(from_user=SimpleNamespace(id=991), data="anime_details_ix_1", answer=answer)
    run(anime.show_result_details(object(), query, query.data))

    assert calls == ["provider:second"]
    assert "Second result" in captured["card"]
    assert "First result" not in captured["card"]
    callbacks = [
        button.callback_data
        for row in captured["markup"].inline_keyboard
        for button in row
        if getattr(button, "callback_data", None)
    ]
    assert "anime_ix_1" in callbacks
    assert "anime_ix_0" not in callbacks
    urls = [
        button.url
        for row in captured["markup"].inline_keyboard
        for button in row
        if getattr(button, "url", None)
    ]
    assert "https://provider.example/series/second" in urls
    assert "https://images.example/second.jpg" in urls
    assert all(len(str(value).encode()) <= 64 for value in callbacks)
    user_search_results.pop(991, None)
    user_result_details.pop("991:1", None)


def test_details_keyboard_skips_invalid_url_aliases():
    from animedl.telegram.rich_cards import result_details_keyboard

    row = {
        "id": "demo:aliases",
        "title": "Aliases",
        "canonical": "/relative/canonical",
        "url": "https://provider.example/series",
        "cover": "not-an-image-url",
        "image": "https://images.example/cover.jpg",
    }
    markup = result_details_keyboard(0, row)
    urls = [
        button.url
        for line in markup.inline_keyboard
        for button in line
        if getattr(button, "url", None)
    ]
    assert "https://provider.example/series" in urls
    assert "https://images.example/cover.jpg" in urls


def test_console_search_payload_is_compact_and_adult_safe():
    from console_api import _public_anime_results

    rows = [
        {"id": "safe", "title": "Safe", "episodes": [{"num": "1"}]},
        {"id": "adult", "title": "Adult", "adult": True},
    ] + [
        {"id": f"safe-{index}", "title": f"Safe {index}"} for index in range(45)
    ]
    items = _public_anime_results(rows)
    assert len(items) == 46
    assert items[0]["id"] == "safe"
    assert "episodes" not in items[0]
    assert all(item["id"] != "adult" for item in items)


def test_search_pages_bound_long_rows_and_caption_fallback():
    from animedl.telegram.rich_cards import result_keyboard, search_pages
    from richgram import rich_caption
    import uikit

    rows = [
        {"id": str(index), "title": "Long title " + "x" * 500,
         "source": "Source " + "s" * 300, "type": "Type " + "t" * 200}
        for index in range(12)
    ]
    text_pages = search_pages("Q" * 1000, rows)
    assert len(text_pages) > 1
    assert all(len(page["card"]) <= uikit.TEXT_LIMIT for page in text_pages)
    assert all(len(rich_caption(page["card"])) <= uikit.TEXT_LIMIT for page in text_pages)
    assert "Compact preview" in text_pages[0]["card"]

    caption_pages = search_pages("Q" * 1000, rows, caption_safe=True)
    assert all(len(page["card"]) <= uikit.CAPTION_LIMIT for page in caption_pages)
    assert all(len(rich_caption(page["card"])) <= uikit.CAPTION_LIMIT for page in caption_pages)
    markup = result_keyboard(rows, query="Q" * 1000, caption_safe=True)
    callbacks = [
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
        if getattr(button, "callback_data", None)
    ]
    assert callbacks
    assert all(len(str(value).encode()) <= 64 for value in callbacks)


def test_console_anime_http_api_auth_details_and_limits(monkeypatch):
    import console_api
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from animedl.scraper import catalog

    async def scenario():
        app = web.Application()
        app.router.add_post("/api/v1/anime/search", console_api.h_anime_search)
        app.router.add_post("/api/v1/anime/details", console_api.h_anime_details)
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            monkeypatch.setattr(console_api, "_auth_token", "secret")
            response = await client.post("/api/v1/anime/search", json={"q": "test"})
            assert response.status == 401

            monkeypatch.setattr(console_api, "_auth_token", "")

            async def fake_search(query, keys=None, deadline=None, allow_adult=None):
                assert query == "test"
                assert allow_adult is False
                return [
                    {"id": "safe:one", "title": "Safe one", "episodes": [{"num": "1"}]},
                    {"id": "safe:two", "title": "Adult", "adult": True},
                ]

            async def fake_details(row):
                assert row["id"] == "safe:one"
                return {
                    "description": "Full selected synopsis",
                    "episodes": [{"num": "1", "title": "Selected episode", "url": "https://example.com/1"}],
                }

            monkeypatch.setattr(catalog, "search_all", fake_search)
            monkeypatch.setattr(console_api, "_fetch_anime_details", fake_details)
            response = await client.post("/api/v1/anime/search", json={"q": "test"})
            assert response.status == 200
            payload = await response.json()
            assert payload["count"] == 1
            assert payload["results"][0]["id"] == "safe:one"
            assert "episodes" not in payload["results"][0]

            response = await client.post(
                "/api/v1/anime/details", json={"result": payload["results"][0]}
            )
            assert response.status == 200
            details = (await response.json())["details"]
            assert details["description"] == "Full selected synopsis"
            assert details["episodes"][0]["title"] == "Selected episode"

            response = await client.post(
                "/api/v1/anime/details", json={"result": {"id": "safe:two", "adult": True}}
            )
            assert response.status == 403
            response = await client.post(
                "/api/v1/anime/search", data="{", headers={"Content-Type": "application/json"}
            )
            assert response.status == 400
            response = await client.post(
                "/api/v1/anime/search", data=b"x" * (console_api._ANIME_REQUEST_LIMIT + 1),
                headers={"Content-Type": "application/json"},
            )
            assert response.status == 400
        finally:
            await client.close()

    run(scenario())
