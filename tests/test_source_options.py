"""Offline regressions for per-user source search/download options."""
from __future__ import annotations

import asyncio
import os
from queue import Queue
from types import SimpleNamespace

import pytest

os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "d")
os.environ.setdefault("BOT_TOKEN", "1:dummy")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("MONGO_URL", "")
os.environ["ANIMEDL_ANISKIP"] = "0"


def run(coro):
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            raise RuntimeError("closed loop")
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)


def _query(data="", user_id=7301):
    answers = []

    async def answer(*args, **kwargs):
        answers.append((args, kwargs))

    message = SimpleNamespace(
        id=88, chat=SimpleNamespace(id=99),
        from_user=SimpleNamespace(id=user_id),
    )
    return SimpleNamespace(
        data=data, from_user=SimpleNamespace(id=user_id), message=message,
        answer=answer,
    ), answers


def test_source_picker_pages_and_callback_ids_stay_bounded(monkeypatch):
    from animedl.telegram.plugins import source_picker

    rows = [{"key": "all", "name": "All sources", "adult": False}] + [
        {"key": f"provider-{index}", "name": f"Provider {index}", "adult": False}
        for index in range(20)
    ]

    async def fake_rows(_context, _user_id):
        return rows

    async def fake_show(_client, _target, _text, markup=None, **_kwargs):
        return markup

    monkeypatch.setattr(source_picker, "_rows", fake_rows)
    monkeypatch.setattr(source_picker, "show_card", fake_show)
    monkeypatch.setattr(source_picker, "adult_allowed", lambda _uid: _false())
    query, _answers = _query()
    markup = run(source_picker._render(object(), query, "search_results", 1))
    callbacks = [
        button.callback_data
        for row in markup.inline_keyboard for button in row
        if getattr(button, "callback_data", None)
    ]
    assert "adl_source_page_search_results_0" in callbacks
    assert "adl_source_page_search_results_2" in callbacks
    assert all(len(str(data).encode()) <= 64 for data in callbacks)


async def _false():
    return False


def test_source_choice_saves_search_preference_and_returns(monkeypatch):
    from animedl.telegram.plugins import source_picker

    rows = [
        {"key": "all", "name": "All sources", "adult": False},
        {"key": "hianime", "name": "Hianime", "adult": False},
    ]
    saved = []
    returned = []

    async def fake_rows(_context, _user_id):
        return rows

    async def fake_save(user_id, source):
        saved.append((user_id, source))
        return True

    async def fake_return(_client, _query, context):
        returned.append(context)

    monkeypatch.setattr(source_picker, "_rows", fake_rows)
    monkeypatch.setattr(source_picker, "set_search_source", fake_save)
    monkeypatch.setattr(source_picker, "_return_to", fake_return)
    monkeypatch.setattr(source_picker, "adult_allowed", lambda _uid: _false())
    query, _answers = _query("adl_source_pick_search_1")
    run(source_picker.on_source_option(object(), query))
    assert saved == [(7301, "hianime")]
    assert returned == ["search"]


def test_download_picker_saves_source_and_preserves_quality(monkeypatch):
    from animedl.core.state import user_episodes
    from animedl.telegram.plugins import source_picker

    user_id = 7303
    user_episodes[user_id] = {
        "episodes": [{"url": "hianime://show/1", "number": "1"}],
        "selected_qualities": ["720"],
        "preferred_source": "all",
    }
    rows = [
        {"key": "all", "name": "Automatic / all sources", "adult": False},
        {"key": "hianime", "name": "Hianime", "adult": False},
    ]
    returned = []

    async def fake_rows(_context, _user_id):
        return rows

    async def fake_return(_client, _query, context):
        returned.append(context)

    monkeypatch.setattr(source_picker, "_rows", fake_rows)
    monkeypatch.setattr(source_picker, "_return_to", fake_return)
    monkeypatch.setattr(source_picker, "adult_allowed", lambda _uid: _false())
    query, _answers = _query("adl_source_pick_download_1", user_id=user_id)
    try:
        run(source_picker.on_source_option(object(), query))
        assert user_episodes[user_id]["preferred_source"] == "hianime"
        assert user_episodes[user_id]["selected_qualities"] == ["720"]
        assert returned == ["download"]
    finally:
        user_episodes.pop(user_id, None)


def test_title_hint_can_come_from_catalog_url():
    import anime_sources as engine
    assert engine._title_hint_from_url(
        "catalog://hianime:frieren-123/7"
    ) == "frieren"


def test_search_default_does_not_inherit_feed_source(monkeypatch):
    from animedl.core.state import user_search_sources
    from animedl.telegram.plugins import source_picker

    user_id = 7304
    user_search_sources.pop(user_id, None)
    keys = []

    async def fake_get(_user_id, key, default=None):
        keys.append(key)
        return "hianime" if key == "active_source" else default

    monkeypatch.setattr(source_picker.db, "get_user_setting", fake_get)
    try:
        assert run(source_picker.get_search_source(user_id)) == "all"
        assert keys == ["search_source"]
    finally:
        user_search_sources.pop(user_id, None)


def test_title_search_uses_selected_source(monkeypatch):
    from animedl.core.state import pending_queries
    from animedl.telegram.plugins import search

    user_id = 7302
    captured = {}
    monkeypatch.setattr(search.db, "is_admin", lambda _uid: _true())
    monkeypatch.setattr(search, "adult_allowed", lambda _uid: _false())

    async def fake_source(_uid):
        return "hianime"

    async def fake_live(_client, _message, status, _query, keys, _adult):
        captured["keys"] = keys
        return [], status, {"outcomes": {}, "done": 0, "total": 1, "error": ""}

    async def fake_show(_client, target, _text, _markup=None, **_kwargs):
        return target

    monkeypatch.setattr(search, "get_search_source", fake_source, raising=False)
    # The handler imports the helper lazily; patch the module attribute too.
    from animedl.telegram.plugins import source_picker
    monkeypatch.setattr(source_picker, "get_search_source", fake_source)
    monkeypatch.setattr(search, "_search_live", fake_live)
    monkeypatch.setattr(search, "show_card", fake_show)
    message = SimpleNamespace(
        text="Frieren", from_user=SimpleNamespace(id=user_id),
        chat=SimpleNamespace(id=100), id=101,
    )
    try:
        run(search.handle_url(object(), message))
        assert captured["keys"] == ["hianime"]
        assert pending_queries[user_id][0] == "Frieren"
    finally:
        pending_queries.pop(user_id, None)


async def _true():
    return True


def test_direct_allanime_link_keeps_episode_number(monkeypatch):
    from animedl.core.state import current_urls, user_episodes
    from animedl.telegram.plugins import search
    from animedl.telegram.plugins.callbacks import download as download_callbacks

    user_id = 7305
    monkeypatch.setattr(search.db, "is_admin", lambda _uid: _true())
    monkeypatch.setattr(search, "adult_allowed", lambda _uid: _false())

    async def fake_quality(_client, _message):
        return None

    monkeypatch.setattr(download_callbacks, "show_quality_selection", fake_quality)
    message = SimpleNamespace(
        text="allanime://show/7", from_user=SimpleNamespace(id=user_id),
        chat=SimpleNamespace(id=100), id=101,
    )
    try:
        run(search.handle_url(object(), message))
        assert user_episodes[user_id]["episodes"][0]["number"] == "7"
        assert user_episodes[user_id]["episodes"][0]["ep_number"] == "7"
    finally:
        user_episodes.pop(user_id, None)
        current_urls.pop(user_id, None)


def test_batch_forwards_preferred_source_and_episode_number(monkeypatch):
    from animedl.telegram import download

    captured = {}

    async def fake_handle(_client, _message, url, _status, **kwargs):
        captured.update(kwargs)
        return [], None

    monkeypatch.setattr(download, "_handle_download", fake_handle)
    run(download.run_episode_batch(
        None, None, [{"url": "allanime://old/7", "number": "7"}],
        "720", 123, preferred_source="hianime",
    ))
    assert captured["preferred_source"] == "hianime"
    assert captured["ep_num_override"] == "7"


@pytest.mark.parametrize("url,expected", [
    ("allanime://old/episode-12", "12"),
    ("allanime://old/7", "7"),
    ("https://hianime.to/episode/12?ep=12", "12"),
])
def test_url_episode_number_parsing(url, expected):
    import anime_sources as engine
    assert engine._url_episode_number(url) == expected


def test_preferred_provider_requires_matching_episode(monkeypatch):
    import anime_sources as engine
    import anime_sources.base as base
    from anime_sources.base import Episode, ResolvedEpisode, Stream

    class Provider:
        id = "hianime"
        name = "Hianime"

        def episodes(self, _anime_id):
            return [Episode(number="7", url="hianime://show/7")]

        def resolve(self, url):
            return ResolvedEpisode(
                title="Frieren", ep_num="7",
                streams=[Stream(url="https://cdn.invalid/7.m3u8")],
            )

    provider = Provider()
    monkeypatch.setattr(engine, "get_provider", lambda _source: provider)
    monkeypatch.setattr(
        engine, "search_provider",
        lambda _source, _query: [{"id": "hianime:show", "title": "Frieren"}],
    )
    monkeypatch.setattr(base, "cached_streams", lambda _key, fetch, *args: fetch(*args))
    resolved = engine._preferred_provider_resolve(
        "allanime://old/7", "hianime", "Frieren", "7", Queue(),
    )
    assert resolved is not None
    assert resolved[0] is provider
    assert resolved[1].ep_num == "7"
    assert engine._preferred_provider_resolve(
        "allanime://old/8", "hianime", "Frieren", "8", Queue(),
    ) is None


def test_preferred_provider_download_preserves_quality(monkeypatch, tmp_path):
    import anime_sources as engine
    import anime_sources.base as base
    from anime_sources.base import Episode, ResolvedEpisode, Stream

    class OriginalProvider:
        id = "allanime"
        name = "AllAnime"

        def resolve(self, *_args, **_kwargs):
            raise AssertionError("the original provider should not be used")

    class SelectedProvider:
        id = "hianime"
        name = "Hianime"

        def episodes(self, _anime_id):
            return [Episode(number="7", url="hianime://show/7")]

        def resolve(self, url):
            assert url == "hianime://show/7"
            return ResolvedEpisode(
                title="Frieren", ep_num="7",
                streams=[
                    Stream(url="https://cdn.invalid/720.m3u8", quality="720"),
                    Stream(url="https://cdn.invalid/1080.m3u8", quality="1080"),
                ],
            )

    original = OriginalProvider()
    selected = SelectedProvider()
    monkeypatch.setattr(engine, "provider_id_for_url", lambda _url: "allanime")
    monkeypatch.setattr(
        engine, "get_provider", lambda source: selected if source == "hianime" else original,
    )
    monkeypatch.setattr(
        engine, "search_provider",
        lambda source, _query: [{"id": "hianime:show", "title": "Frieren"}],
    )
    monkeypatch.setattr(
        base, "cached_streams", lambda _key, fetch, *args: fetch(*args),
    )
    downloaded = []

    def fake_download_stream(stream_url, task_dir, save_name, quality, **_kwargs):
        downloaded.append((stream_url, quality))
        path = task_dir / f"{save_name}.mp4"
        path.write_bytes(b"video")
        return path

    monkeypatch.setattr(engine, "download_stream", fake_download_stream)
    queue = Queue()
    assert engine.download_provider_episode(
        "allanime://old/7", tmp_path, queue, quality="720",
        name_override="Frieren", ep_num_override="7",
        preferred_source="hianime",
    ) is True
    assert downloaded == [("https://cdn.invalid/720.m3u8", "720")]
    assert any(item.get("finished") for item in list(queue.queue))


def test_download_facade_forwards_preferred_source(monkeypatch, tmp_path):
    import anime_sources as engine
    from animedl.scraper.animedltv import AnimeTVDownloader

    captured = {}

    def fake_download(url, **kwargs):
        captured.update(kwargs)
        return True

    monkeypatch.setattr(engine, "download_provider_episode", fake_download)
    downloader = AnimeTVDownloader(download_path=tmp_path, progress_queue=Queue())
    assert downloader.download_episode(
        "allanime://show/7", quality="720", ep_num_override="7",
        preferred_source="hianime",
    ) is True
    assert captured["preferred_source"] == "hianime"
    assert captured["ep_num_override"] == "7"
