"""Regression tests for the rich UI/search/download upgrade."""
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
    """Run without clearing the process-wide loop used by legacy tests."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            raise RuntimeError("closed loop")
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)


def test_rich_cards_escape_user_content_and_use_thinking():
    from animedl.telegram.rich_cards import help_card, start_card

    user = SimpleNamespace(first_name="<Alice>", last_name="Example")
    for card in (start_card(user), help_card(user)):
        assert "<tg-thinking></tg-thinking>" in card
        assert "<h" in card
        assert "&lt;Alice&gt; Example" in card
        assert "<Alice>" not in card


def test_uikit_delivery_applies_premium_emoji(monkeypatch, tmp_path):
    import json
    import uikit
    from animedl import ui

    catalog_file = tmp_path / "emoji.json"
    catalog_file.write_text(
        json.dumps({"🔍": "123456", "✅": "123457"}), encoding="utf-8",
    )
    monkeypatch.setattr(ui.config, "PREMIUM_EMOJI", True)
    monkeypatch.setattr(
        ui, "emoji", ui.Emoji(path=catalog_file, custom_path=tmp_path / "missing.json"),
    )
    captured = {}

    async def fake_send(client, chat_id, html_text, **kwargs):
        captured["html"] = html_text
        captured["chat_id"] = chat_id
        return "sent"

    monkeypatch.setattr(uikit.richgram, "rich_send", fake_send)
    result = run(uikit.send(object(), 123, "<h3>🔍 Search</h3> ✅"))
    assert result == "sent"
    assert captured["chat_id"] == 123
    assert "<tg-emoji" in captured["html"]
    assert "🔍" in captured["html"]


def test_result_pages_keep_global_callback_indexes_and_escape_titles():
    from animedl.telegram.rich_cards import result_keyboard, search_card

    rows = [
        {"id": f"source:{index}", "title": f"Title <{index}> & more", "source": "test"}
        for index in range(20)
    ]
    markup = result_keyboard(rows, page=1)
    callbacks = [
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
        if getattr(button, "callback_data", None)
    ]
    assert "anime_details_ix_8" in callbacks
    assert "anime_details_ix_15" in callbacks
    assert "anime_details_ix_0" not in callbacks
    assert not any(str(d).startswith("anime_ix_") for d in callbacks)
    assert "search_page_2" in callbacks
    assert all(len(str(data).encode()) <= 64 for data in callbacks)
    card = search_card("<query>", rows, page=1)
    assert "&lt;query&gt;" in card
    assert "Title &lt;8&gt; &amp; more" in card
    assert "Title <8>" not in card


def test_search_page_uses_the_pressing_users_state(monkeypatch):
    from animedl.core.state import user_search_queries, user_search_results
    from animedl.telegram import rich_cards

    rows = [{"id": str(i), "title": f"Result {i}"} for i in range(12)]
    user_search_results[42] = rows
    user_search_queries[42] = "result"
    captured = {}

    async def fake_show(client, target, html_text, markup=None, **kwargs):
        captured["html"] = html_text
        captured["markup"] = markup
        return "updated"

    monkeypatch.setattr(rich_cards, "show_card", fake_show)
    answers = []

    async def answer(*args, **kwargs):
        answers.append((args, kwargs))

    query = SimpleNamespace(
        from_user=SimpleNamespace(id=42), data="search_page_1", answer=answer
    )
    run(rich_cards.search_page(object(), query))
    assert "page 2/2" in captured["html"]
    assert "Result 8" in captured["html"]
    assert answers == [((), {})]
    user_search_results.pop(42, None)
    user_search_queries.pop(42, None)


def test_photo_card_is_replaced_only_after_successful_delivery():
    from animedl.telegram.rich_cards import show_card

    class Client:
        def __init__(self, succeed=True):
            self.succeed = succeed

        async def edit_message_text(self, *args, **kwargs):
            raise RuntimeError("photo cannot become text")

        async def send_rich_message(self, **kwargs):
            if not self.succeed:
                raise RuntimeError("rich unavailable")
            return SimpleNamespace(id=99)

        async def send_message(self, **kwargs):
            raise RuntimeError("classic unavailable")

    class Photo:
        id = 7
        chat = SimpleNamespace(id=10)
        photo = object()
        caption = "old caption"

        def __init__(self):
            self.deleted = False

        async def delete(self):
            self.deleted = True

        async def reply(self, *args, **kwargs):
            raise RuntimeError("reply unavailable")

    async def scenario():
        old = Photo()
        sent = await show_card(Client(), old, "<h3>New card</h3>", edit=True)
        assert sent.id == 99 and old.deleted

        old = Photo()
        sent = await show_card(Client(succeed=False), old, "<h3>New card</h3>", edit=True)
        assert sent is None and not old.deleted

    run(scenario())


def test_search_ranking_prefers_complete_query_matches():
    from animedl.scraper.catalog import rank_search_results

    rows = [
        {"title": "One", "source": "partial", "id": "1"},
        {"title": "The One Piece Adventure", "source": "phrase", "id": "2"},
        {"title": "One Piece", "source": "exact", "id": "3"},
        {"title": "One Piece: Episode 1", "source": "prefix", "id": "4"},
    ]
    ranked = rank_search_results("one piece", rows)
    assert [row["id"] for row in ranked] == ["3", "4", "2", "1"]


def test_search_deadline_does_not_starve_later_sources(monkeypatch):
    from animedl.scraper import catalog

    sites = {
        key: SimpleNamespace(adult=False)
        for key in ("slow1", "slow2", "fast")
    }
    monkeypatch.setattr(catalog.anime_sites, "SITES", sites)
    monkeypatch.setattr(catalog, "SEARCH_LANES", 2)
    monkeypatch.setattr(catalog, "SEARCH_TIMEOUT", 0.03)
    calls = []

    async def fake_search(key, query, allow_adult=None):
        calls.append(key)
        if key.startswith("slow"):
            await asyncio.sleep(1)
            return []
        return [{"title": "Query result", "id": key, "source": key}]

    monkeypatch.setattr(catalog, "search_site", fake_search)
    rows = run(catalog.search_all("query", keys=["slow1", "slow2", "fast"], deadline=0.2))
    assert "fast" in calls
    assert [row["id"] for row in rows] == ["fast"]


def test_search_tail_runs_even_when_first_pass_has_matches(monkeypatch):
    from animedl.scraper import catalog

    monkeypatch.setattr(catalog.anime_sites, "SITES", {
        "first": SimpleNamespace(adult=False),
        "last": SimpleNamespace(adult=False),
    })
    monkeypatch.setattr(catalog, "SEARCH_LANES", 1)
    monkeypatch.setattr(catalog, "SEARCH_TIMEOUT", 0.02)
    calls = []

    async def fake_search(key, query, allow_adult=None):
        calls.append(key)
        count = 8 if key == "first" else 1
        return [
            {"title": f"Query {key} {index}", "id": f"{key}:{index}", "source": key}
            for index in range(count)
        ]

    monkeypatch.setattr(catalog, "search_site", fake_search)
    rows = run(catalog.search_all("query", keys=["first", "last"], deadline=0.1))
    assert calls == ["first", "last"]
    assert any(row["id"].startswith("last:") for row in rows)


def test_download_thread_exception_reaches_the_user_card(monkeypatch):
    from animedl.telegram import download

    class FailingDownloader:
        def __init__(self, *args, **kwargs):
            pass

        def download_episode(self, *args, **kwargs):
            raise RuntimeError("boom")

    class Client:
        async def edit_message_text(self, *args, **kwargs):
            raise RuntimeError("rich edit unavailable")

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

    monkeypatch.setattr(download, "AnimeTVDownloader", FailingDownloader)
    status = Status()
    message = SimpleNamespace(chat=SimpleNamespace(id=10))
    uploaded, _ = run(download.__handle_download_internal(
        Client(), message, "https://example.invalid/episode", status,
        False, "auto", 10, None, None, None, None, 10, None, False,
    ))
    assert uploaded == []
    assert any("boom" in text for text in status.edits), status.edits
