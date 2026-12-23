"""Regression coverage for the second-end-to-end polish pass."""
from __future__ import annotations

import asyncio
import json
import os
from types import SimpleNamespace

os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "d")
os.environ.setdefault("BOT_TOKEN", "1:dummy")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("MONGO_URL", "")


def run(coro):
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            raise RuntimeError("closed loop")
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)


async def _true():
    return True


async def _false():
    return False


def _callbacks(markup):
    return [
        button.callback_data
        for row in (markup.inline_keyboard if markup else [])
        for buttons in (row if isinstance(row, list) else [row])
        for button in (buttons if isinstance(buttons, list) else [buttons])
        if getattr(button, "callback_data", None)
    ]


def test_search_exception_is_safe_and_empty_state_has_navigation(monkeypatch):
    from animedl.core.state import pending_queries, user_search_results
    from animedl.telegram.plugins import search

    user_id = 9201
    secret = "provider-secret-that-must-not-reach-chat"

    async def fail_search(*_args, **_kwargs):
        raise RuntimeError(secret)

    monkeypatch.setattr(search.catalog, "search_all", fail_search)
    monkeypatch.setattr(search.db, "is_admin", lambda _uid: _true())
    monkeypatch.setattr(search, "adult_allowed", lambda _uid: _false())
    cards = []
    markups = []

    async def fake_show(_client, target, text, markup=None, **_kwargs):
        cards.append(text)
        markups.append(markup)
        return target

    monkeypatch.setattr(search, "show_card", fake_show)
    message = SimpleNamespace(
        text="Frieren", from_user=SimpleNamespace(id=user_id),
        chat=SimpleNamespace(id=901), id=71,
    )
    try:
        # Exercise the real exception path and the empty-state renderer.
        run(search.handle_url(object(), message))
        assert cards
        assert all(secret not in card for card in cards)
        assert "Search was interrupted" in cards[-1]
        assert "feeds" in _callbacks(markups[-1])
        assert "start_search" in _callbacks(markups[-1])
        assert user_search_results[user_id] == []
    finally:
        pending_queries.pop(user_id, None)
        user_search_results.pop(user_id, None)


def test_single_download_continues_when_optional_channel_post_fails(monkeypatch):
    from animedl.core.state import user_episodes
    from animedl.telegram.plugins.callbacks import download as callbacks

    user_id = 9202
    user_episodes[user_id] = {
        "title": "Frieren",
        "anime_title": "Frieren",
        "episodes": [{"url": "https://example.invalid/episode-1", "number": "1"}],
        "adult": False,
    }
    monkeypatch.setattr(callbacks, "check_fsub", lambda *_args: _true())
    monkeypatch.setattr(callbacks, "adult_allowed", lambda _uid: _false())

    async def fake_download(*_args, **_kwargs):
        return [SimpleNamespace(id=55, caption="")], None

    async def fail_channel_post(*_args, **_kwargs):
        raise RuntimeError("channel metadata secret")

    monkeypatch.setattr(callbacks, "_handle_download", fake_download)
    monkeypatch.setattr(callbacks, "post_to_main_channel", fail_channel_post)
    history = []

    async def record_history(*args, **kwargs):
        history.append((args, kwargs))

    from animedl.core.database import db
    monkeypatch.setattr(db, "add_history", record_history)
    cards = []

    async def fake_show(_client, target, text, _markup=None, **_kwargs):
        cards.append(text)
        return getattr(target, "message", target)

    monkeypatch.setattr(callbacks, "show_card", fake_show)
    message = SimpleNamespace(chat=SimpleNamespace(id=902), id=72)
    query = SimpleNamespace(
        from_user=SimpleNamespace(id=user_id), message=message,
        data="dl_720_0", answer=lambda *_args, **_kwargs: _true(),
    )
    try:
        run(callbacks.on_download_quality(object(), query))
        assert len(history) == 1
        assert history[0][0][0] == user_id
        assert all("channel metadata secret" not in card for card in cards)
    finally:
        user_episodes.pop(user_id, None)


def test_token_comparison_and_legacy_auth_are_unicode_safe(monkeypatch):
    import console_api
    from leechbot.web import server

    assert console_api._safe_compare("token-🔐", "token-🔐")
    assert not console_api._safe_compare("token-🔐", "token-🔑")
    assert not console_api._safe_compare(None, "token")

    monkeypatch.setattr(server, "_auth_token", "token-🔐")
    request = SimpleNamespace(
        headers={"Authorization": "Bearer token-🔐"}, query={},
    )
    assert server._check_auth(request)
    request.headers["Authorization"] = "Bearer token-🔑"
    assert not server._check_auth(request)
    monkeypatch.setattr(server, "_auth_token", "")
    assert server._check_auth(SimpleNamespace(headers={}, query={}))


def test_probe_exceptions_are_generic_in_api_and_legacy_results(monkeypatch):
    import console_api

    entry = {"id": "source", "label": "Source"}
    secret = "internal-probe-secret"

    def fail_probe(*_args, **_kwargs):
        raise RuntimeError(secret)

    monkeypatch.setattr(console_api, "_check_auth", lambda _request: True)
    monkeypatch.setattr(console_api, "_current_sources", lambda *args, **kwargs: [entry])
    monkeypatch.setattr(console_api, "_legacy_probe_entries", lambda: [entry])
    monkeypatch.setattr(console_api, "probe_source", fail_probe)

    response = run(console_api.h_source_probe(SimpleNamespace(
        match_info={"source_id": "source"},
    )))
    payload = json.loads(response.text)
    assert response.status == 500
    assert payload["message"] == "Probe failed; please try again"
    assert secret not in response.text

    legacy = console_api.probe_sources_blocking()
    assert legacy[0]["note"] == "probe failed"
    assert secret not in json.dumps(legacy)

    import console_features
    from anime_sources import base

    class FailingProvider:
        @staticmethod
        def search(*_args, **_kwargs):
            raise RuntimeError(secret)

    monkeypatch.setattr(base, "get_provider", lambda _key: FailingProvider())
    direct = console_features.probe_source(
        {"id": "hianime", "engine": "provider"}, timeout=0.1,
    )
    assert direct["note"] == "source unavailable"
    assert secret not in json.dumps(direct)
