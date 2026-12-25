"""Bot side of the Mini App DM handoff: `/start dl_<token>` queues one episode.

MOCK: catalog.series, adult permission, the quality flow and sends are stubbed.
No Telegram, no provider calls.
"""

import asyncio
from types import SimpleNamespace

import pytest

from animedl.core.state import user_episodes
from animedl.scraper import catalog
from animedl.telegram.plugins import commands
from animedl.telegram.plugins.callbacks import media
from animedl.webapp import handoff, routes

USER = 42
OTHER = 43
PROVIDER_URL = "https://provider.example/watch/1"


@pytest.fixture(autouse=True)
def _clean():
    handoff._reset_for_tests()
    user_episodes.clear()
    yield
    handoff._reset_for_tests()
    user_episodes.clear()


@pytest.fixture
def harness(monkeypatch):
    state = {"sent": [], "flow": [], "adult": False, "series": None}

    async def fake_send(client, chat_id, html_text, **_kw):
        state["sent"].append(html_text)
        # The bot's own card: the only kind of message it may edit.
        return SimpleNamespace(id=900 + len(state["sent"]), chat=SimpleNamespace(id=chat_id))

    async def fake_series(sid, allow_adult=None):
        return state["series"]

    async def fake_adult():
        return state["adult"]

    async def fake_flow(client, message, idx, url):
        state["flow"].append((message.from_user.id, idx, url))

    monkeypatch.setattr(commands.uikit, "send", fake_send)
    monkeypatch.setattr(catalog, "series", fake_series)
    monkeypatch.setattr(routes, "_adult_allowed", fake_adult)
    monkeypatch.setattr(media, "start_media_flow", fake_flow)
    monkeypatch.setattr(media, "media_flow_supported", lambda url, pref: url.startswith("https://provider"))
    return state


def _message(user_id):
    # id=7 is the user's own /start message: the bot must never edit it.
    return SimpleNamespace(id=7, from_user=SimpleNamespace(id=user_id), chat=SimpleNamespace(id=user_id))


def _series(**extra):
    base = {"title": "Frieren", "cover": "https://img.example/f.jpg", "adult": False,
            "episodes": [{"number": "1", "url": PROVIDER_URL + "/1"},
                         {"number": "2", "url": PROVIDER_URL + "/2"}]}
    base.update(extra)
    return base


def _run(token, user_id):
    return asyncio.run(commands._handle_app_download(None, _message(user_id), token))


def test_valid_link_rebuilds_episode_state_and_starts_the_quality_flow(harness):
    harness["series"] = _series()
    token = handoff.create(USER, "animepahe:frieren", 1)
    _run(token, USER)
    assert harness["flow"] == [(USER, 1, PROVIDER_URL + "/2")]
    state = user_episodes[USER]
    assert state["anime_title"] == "Frieren" and len(state["episodes"]) == 2
    assert state["url"] == "animepahe:frieren"


def test_expired_or_reused_link_is_refused_without_side_effects(harness):
    harness["series"] = _series()
    token = handoff.create(USER, "animepahe:frieren", 0)
    _run(token, USER)
    harness["flow"].clear()
    _run(token, USER)  # second use
    assert harness["flow"] == []
    assert "Link expired" in harness["sent"][-1]


def test_link_for_another_user_is_refused(harness):
    harness["series"] = _series()
    token = handoff.create(USER, "animepahe:frieren", 0)
    _run(token, OTHER)
    assert harness["flow"] == []
    assert USER not in user_episodes


def test_adult_title_is_rechecked_at_redemption(harness):
    harness["series"] = _series(adult=True)
    harness["adult"] = False  # permission revoked after the link was made
    token = handoff.create(USER, "hgasm:x", 0)
    _run(token, USER)
    assert harness["flow"] == []
    assert "not available" in harness["sent"][-1]


def test_out_of_range_episode_is_refused(harness):
    harness["series"] = _series()
    token = handoff.create(USER, "animepahe:frieren", 9)
    _run(token, USER)
    assert harness["flow"] == []
    assert "no longer listed" in harness["sent"][-1]


def test_source_without_quality_options_downloads_automatically(harness, monkeypatch):
    from animedl.telegram.plugins.callbacks import download
    started = []
    seen_messages = []

    async def fake_start(client, cq, quality, idx, media_choice=None):
        started.append((cq.from_user.id, quality, idx))
        seen_messages.append(cq.message)
        return True

    monkeypatch.setattr(download, "start_episode_download", fake_start)
    harness["series"] = _series(episodes=[{"number": "1", "url": "https://legacy.example/1"}])
    token = handoff.create(USER, "legacy:x", 0)
    _run(token, USER)
    assert harness["flow"] == []                  # no quality card for this source
    assert started == [(USER, "auto", 0)]         # straight to the automatic download
    # The download edits its status card, so it must be the bot's card, not the user's /start.
    assert seen_messages[0] is not None and seen_messages[0].id != 7
    assert user_episodes[USER]["episodes"][0]["url"] == "https://legacy.example/1"
    assert not any("/anime" in text for text in harness["sent"])  # no refusal message


def test_index_matches_the_list_the_app_showed(harness):
    # The app numbers every episode in the series, including rows without a URL.
    # The handoff must count the same way: index 1 is "Ep 2", not the second
    # row that has a URL.
    harness["series"] = _series(episodes=[
        {"number": "1", "url": None},
        {"number": "2", "url": PROVIDER_URL + "/2"},
        {"number": "3", "url": PROVIDER_URL + "/3"},
    ])
    token = handoff.create(USER, "animepahe:frieren", 1)
    _run(token, USER)
    assert harness["flow"] == [(USER, 1, PROVIDER_URL + "/2")]
    assert user_episodes[USER]["episodes"][1]["number"] == "2"


def test_tapped_row_without_url_is_refused_not_shifted(harness):
    harness["series"] = _series(episodes=[
        {"number": "1", "url": None},
        {"number": "2", "url": PROVIDER_URL + "/2"},
    ])
    token = handoff.create(USER, "animepahe:frieren", 0)
    _run(token, USER)
    assert harness["flow"] == []
    assert any("Episode not found" in text for text in harness["sent"])
