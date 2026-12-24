"""Step 1: provider-reported media options, flow, and download plumbing.

Data kinds used here:
* MOCK  - shapes modelled on the dataclasses in anime_sources/base.py.  These
  test our normalisation, not any live provider's response.
* The tests never claim a provider really reports a given quality or audio
  label; that is verified only by recorded responses (none available here).
"""

import asyncio
from types import SimpleNamespace

import pytest

from anime_sources import media
from anime_sources.base import ResolvedEpisode, Stream
from animedl.telegram import media_flow as mf


# ── normalisation (MOCK shapes) ─────────────────────────────────────────────
def test_normalize_collects_only_reported_heights_and_auto():
    resolved = ResolvedEpisode(title="X", ep_num="1", streams=[
        Stream(url="https://cdn.example/a.m3u8", quality="720", audio="sub"),
        Stream(url="https://cdn.example/b.m3u8", quality="1080p", audio="sub"),
        Stream(url="https://cdn.example/c.m3u8", quality="auto", audio="sub"),
    ])
    options = media.normalize(resolved, "hianime")
    assert options.qualities == ("720", "1080")
    assert options.has_auto is True
    assert options.audio == ("sub",)
    assert options.subtitles == ()


def test_normalize_dict_and_string_streams_and_4k_alias():
    resolved = SimpleNamespace(streams=[
        {"url": "https://cdn.example/a.mp4", "quality": "4k", "audio": "dub"},
        "https://cdn.example/b.m3u8",          # bare URL → auto
        {"url": "https://cdn.example/c.mp4", "quality": "480"},
    ], subtitles=[])
    options = media.normalize(resolved, "p")
    assert options.qualities == ("480", "2160")
    assert options.has_auto is True
    assert options.audio == ("dub",)


def test_unrecognised_quality_labels_are_dropped_not_guessed():
    resolved = SimpleNamespace(streams=[
        {"url": "https://cdn.example/a.mp4", "quality": "HD"},
        {"url": "https://cdn.example/b.mp4", "quality": "Best"},
    ], subtitles=[])
    options = media.normalize(resolved, "p")
    assert options.qualities == ()
    assert options.has_auto is False   # "HD"/"Best" are not 'auto'
    assert options.is_empty


def test_malformed_and_missing_inputs_never_raise():
    assert media.normalize(None, "p").is_empty
    assert media.normalize(SimpleNamespace(streams=None), "p").is_empty
    bad = SimpleNamespace(streams=[None, 42, {"quality": "720"}, {"url": "javascript:alert(1)"},
                                   {"url": "ftp://x/y", "quality": "720"}], subtitles=None)
    options = media.normalize(bad, "p")
    assert options.is_empty and options.stream_count == 0


def test_audio_absent_is_reported_as_empty_not_guessed():
    resolved = SimpleNamespace(streams=[{"url": "https://cdn.example/a.mp4", "quality": "720"}],
                               subtitles=[])
    options = media.normalize(resolved, "p")
    assert options.audio == ()


def test_subtitles_keep_provider_label_and_infer_format_without_inventing_language():
    resolved = SimpleNamespace(streams=[{"url": "https://cdn.example/a.m3u8", "quality": "720"}],
                               subtitles=[
                                   {"url": "https://cdn.example/en.vtt", "label": "English"},
                                   "https://cdn.example/ja.srt",
                                   "https://cdn.example/en.vtt",        # duplicate
                                   "not a url",
                               ])
    options = media.normalize(resolved, "p")
    assert [t.url for t in options.subtitles] == [
        "https://cdn.example/en.vtt", "https://cdn.example/ja.srt"]
    assert options.subtitles[0].label == "English" and options.subtitles[0].fmt == "vtt"
    assert options.subtitles[1].label == "Track 2"       # no language invented
    assert options.subtitles[1].fmt == "srt"


def test_stream_level_subtitles_are_used_only_when_episode_has_none():
    resolved = ResolvedEpisode(title="X", ep_num="1", streams=[
        Stream(url="https://cdn.example/a.m3u8", quality="720",
               subtitles=["https://cdn.example/s.vtt"]),
    ])
    options = media.normalize(resolved, "zangetsu")
    assert [t.url for t in options.subtitles] == ["https://cdn.example/s.vtt"]


def test_audio_label_only_maps_sub_and_dub_fallbacks():
    assert media.audio_label("sub") == "Sub"
    assert media.audio_label("dub") == "Dub"
    assert media.audio_label("Japanese") == "Japanese"


# ── selection helpers ───────────────────────────────────────────────────────
def test_audio_filter_matches_or_reports_no_match_without_substituting():
    streams = [{"audio": "sub", "url": "a"}, {"audio": "dub", "url": "b"}]
    kept, matched = media.filter_streams_by_audio(streams, "dub")
    assert matched and [s["url"] for s in kept] == ["b"]
    kept, matched = media.filter_streams_by_audio(streams, "Hindi")
    assert not matched and kept == []
    kept, matched = media.filter_streams_by_audio(streams, None)
    assert matched and len(kept) == 2


def test_subtitle_selection_keeps_only_provider_urls():
    subs = ["https://cdn.example/en.vtt", "https://cdn.example/ja.vtt"]
    assert media.select_subtitle_urls(subs, None) is None          # no preference
    assert media.select_subtitle_urls(subs, []) == []               # explicit none
    assert media.select_subtitle_urls(subs, ["https://evil.example/x.vtt"]) == []
    assert media.select_subtitle_urls(subs, ["https://cdn.example/ja.vtt"]) == [
        "https://cdn.example/ja.vtt"]


# ── resolve + cache (MOCK provider) ─────────────────────────────────────────
class CountingProvider:
    def __init__(self, result=None, error=None):
        self.calls = 0
        self.result = result
        self.error = error

    def resolve(self, url):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


def _ok_result(url):
    return ResolvedEpisode(title="T", ep_num="1", streams=[
        Stream(url=f"{url}/720.m3u8", quality="720", audio="sub")])


def test_tap_then_download_share_one_provider_call():
    from anime_sources.base import _STREAM_CACHE
    url = "https://fake.example/tap-once-ep1"
    _STREAM_CACHE.pop(f"res:fake:{url}", None)
    provider = CountingProvider(result=_ok_result(url))
    first = media.resolve_media_options("fake", url, provider=provider)
    second = media.resolve_media_options("fake", url, provider=provider)
    assert first.qualities == ("720",) and second.qualities == ("720",)
    assert provider.calls == 1   # the repeat tap is served from the short cache


def test_failed_resolve_is_not_cached_and_reports_reason():
    from anime_sources.base import _STREAM_CACHE
    url = "https://fake.example/fail-ep2"
    _STREAM_CACHE.pop(f"res:fake:{url}", None)
    provider = CountingProvider(error=RuntimeError("cdn timeout"))
    with pytest.raises(media.MediaUnavailable, match="cdn timeout"):
        media.resolve_media_options("fake", url, provider=provider)
    provider.error = None
    provider.result = _ok_result(url)
    assert media.resolve_media_options("fake", url, provider=provider).qualities == ("720",)


def test_empty_provider_response_is_unavailable_not_invented():
    from anime_sources.base import _STREAM_CACHE
    url = "https://fake.example/empty-ep3"
    _STREAM_CACHE.pop(f"res:fake:{url}", None)
    provider = CountingProvider(result=ResolvedEpisode(title="T", ep_num="3", streams=[]))
    with pytest.raises(media.MediaUnavailable, match="no usable"):
        media.resolve_media_options("fake", url, provider=provider)


def test_unknown_provider_is_unavailable():
    with pytest.raises(media.MediaUnavailable):
        media.resolve_media_options("no-such-provider", "https://x.example/e", provider=None)


# ── selection flow state (MOCK options) ─────────────────────────────────────
def _options(audio=(), subs=(), qualities=("720", "1080"), auto=False):
    return media.MediaOptions(
        provider_id="fake", qualities=qualities, has_auto=auto, audio=tuple(audio),
        subtitles=tuple(media.SubtitleTrack(url=u, label=f"L{i}") for i, u in enumerate(subs)),
    )


def test_stage_order_skips_unreported_stages():
    token = mf.create_session(1, 0, "https://fake.example/e", _options())
    session = mf.get_session(token, 1)
    assert mf.next_stage(session) == "quality"
    session["quality"] = "720"
    assert mf.next_stage(session) == "ready"   # no audio or subtitles reported


def test_single_audio_label_is_auto_selected_and_multi_is_asked():
    token = mf.create_session(1, 0, "u", _options(audio=("sub",)))
    session = mf.get_session(token, 1)
    session["quality"] = "720"
    assert mf.next_stage(session) == "ready" and session["audio"] == "sub"

    token = mf.create_session(1, 0, "u", _options(audio=("sub", "dub")))
    session = mf.get_session(token, 1)
    session["quality"] = "720"
    assert mf.next_stage(session) == "audio"


def test_subtitles_are_asked_when_reported_and_none_is_explicit():
    token = mf.create_session(1, 0, "u", _options(subs=("https://cdn.example/en.vtt",)))
    session = mf.get_session(token, 1)
    session["quality"] = "720"
    assert mf.next_stage(session) == "subtitles"
    session["subtitle_urls"] = []
    assert mf.next_stage(session) == "ready"
    assert mf.media_choice(session) == {"audio": None, "subtitle_urls": []}


def test_change_from_ready_returns_to_ready():
    token = mf.create_session(1, 0, "u", _options(audio=("sub", "dub")))
    session = mf.get_session(token, 1)
    session["quality"] = "720"
    session["audio"] = "sub"
    session["editing"] = True
    assert mf.next_stage(session) == "ready"


def test_sessions_are_owner_scoped_and_expire(monkeypatch):
    token = mf.create_session(7, 0, "u", _options())
    assert mf.get_session(token, 8) is None          # another user
    assert mf.get_session(token, 7) is not None
    fake_now = mf.time.time() + mf.SESSION_TTL_SECONDS + 5
    monkeypatch.setattr(mf.time, "time", lambda: fake_now)
    assert mf.get_session(token, 7) is None           # expired


def test_callback_payloads_are_short_and_carry_no_media_urls():
    options = _options(audio=("sub", "dub"), subs=("https://cdn.example/secret-token.vtt",),
                       auto=True)
    token = mf.create_session(1, 9, "https://cdn.example/secret-ep", options)
    session = mf.get_session(token, 1)
    session["quality"] = "720"
    session["audio"] = "sub"
    for stage in ("quality", "audio", "subtitles", "ready"):
        markup = mf.keyboard(stage, token, session, 9)
        for row in markup.inline_keyboard:
            for button in row:
                data = button.callback_data
                assert len(data.encode()) <= 64, data
                assert "http" not in data and "secret" not in data, data


def test_ready_card_states_real_audio_and_subtitle_status():
    token = mf.create_session(1, 0, "u", _options(audio=()))
    session = mf.get_session(token, 1)
    session["quality"] = "720"
    card = mf.stage_card("ready", session, "Black Clover", "Episode 1")
    assert "not reported by source" in card
    assert "not reported before download" in card
    assert "Black Clover" in card and "720p" in card


# ── download plumbing (MOCK provider, no network) ───────────────────────────
def test_download_refuses_unreported_audio_and_leaves_cache_untouched(monkeypatch):
    from anime_sources import download_provider_episode
    import anime_sources as sources
    from queue import Queue

    url = "https://fake.example/plumb-ep4"
    cached = ResolvedEpisode(title="T", ep_num="4", streams=[
        Stream(url="https://cdn.example/sub.m3u8", quality="720", audio="sub")])

    class Provider:
        id = "fake"

        def resolve(self, _url):
            return cached

    monkeypatch.setattr(sources, "provider_id_for_url", lambda _u: "fake")
    monkeypatch.setattr(sources, "get_provider", lambda _p: Provider())
    from anime_sources.base import _STREAM_CACHE
    _STREAM_CACHE.pop(f"res:fake:{url}", None)
    q = Queue()
    ok = download_provider_episode(url, download_path=__import__("pathlib").Path("/tmp/animedl-test"),
                                   progress_queue=q, quality="720", audio_preference="dub")
    assert ok is False
    messages = []
    while not q.empty():
        messages.append(q.get())
    assert any("Dub audio is not offered" in str(m.get("error", "")) for m in messages)
    # The downloader may normalise the shared cache entry into dicts (existing
    # behaviour), but the user's dub filter must not have removed the sub stream.
    assert len(cached.streams) == 1
    first = cached.streams[0]
    assert (first.get("audio") if isinstance(first, dict) else first.audio) == "sub"


# ── handler behaviour (fake Telegram query objects) ─────────────────────────
class _Query:
    def __init__(self, data, user_id=1):
        self.data = data
        self.from_user = SimpleNamespace(id=user_id)
        self.message = SimpleNamespace(chat=SimpleNamespace(id=user_id))
        self.alerts = []

    async def answer(self, text=None, show_alert=False):
        self.alerts.append((text, show_alert))


@pytest.fixture
def media_handlers(monkeypatch):
    from animedl.telegram.plugins.callbacks import media as cb
    from animedl.core.state import user_episodes
    shown = []
    started = []

    async def fake_show(client, target, text, markup=None, **kwargs):
        shown.append({"text": text, "markup": markup})
        return target

    async def fake_fsub(client, user_id):
        return True

    async def fake_start(client, query, quality, ep_idx, media_choice=None):
        started.append((quality, ep_idx, media_choice))

    monkeypatch.setattr(cb, "show_card", fake_show)
    monkeypatch.setattr(cb, "check_fsub", fake_fsub)
    import anime_sources
    monkeypatch.setattr(anime_sources, "provider_id_for_url", lambda _u: "fake")
    import animedl.telegram.plugins.callbacks.download as dl
    monkeypatch.setattr(dl, "start_episode_download", fake_start)
    user_episodes[1] = {"anime_title": "Black Clover",
                        "episodes": [{"url": "https://fake.example/ep1", "number": 1}]}
    user_episodes[2] = {"anime_title": "Other", "episodes": []}
    yield cb, shown, started
    user_episodes.pop(1, None)
    user_episodes.pop(2, None)


def _buttons(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]


def test_first_tap_resolves_and_shows_quality_stage(media_handlers, monkeypatch):
    cb, shown, _ = media_handlers
    monkeypatch.setattr(media, "resolve_media_options",
                        lambda pid, url: _options(audio=("sub", "dub"), subs=("https://cdn.example/en.vtt",)))
    asyncio.run(cb.start_media_flow(object(), _Query("ep_0"), 0, "https://fake.example/ep1"))
    assert "Video quality" in shown[-1]["text"]
    data = _buttons(shown[-1]["markup"])
    assert any(d.startswith("mq_") and d.endswith("_0") for d in data)
    assert any(d == "ep_0" for d in data)     # back to the episode


def test_unavailable_source_offers_auto_not_invented_qualities(media_handlers, monkeypatch):
    cb, shown, _ = media_handlers

    def boom(pid, url):
        raise media.MediaUnavailable("the source returned no usable video streams")

    monkeypatch.setattr(media, "resolve_media_options", boom)
    asyncio.run(cb.start_media_flow(object(), _Query("ep_0"), 0, "https://fake.example/ep1"))
    data = _buttons(shown[-1]["markup"])
    assert "dl_auto_0" in data
    assert not any(d.startswith("mq_") for d in data)
    assert "no usable video streams" in shown[-1]["text"]


def test_full_selection_then_start_passes_real_choices(media_handlers, monkeypatch):
    cb, shown, started = media_handlers
    monkeypatch.setattr(media, "resolve_media_options", lambda pid, url: _options(
        audio=("sub", "dub"), subs=("https://cdn.example/en.vtt",), qualities=("720", "1080")))
    asyncio.run(cb.start_media_flow(object(), _Query("ep_0"), 0, "https://fake.example/ep1"))
    token = _buttons(shown[-1]["markup"])[0].split("_")[1]
    asyncio.run(cb.on_media_quality(object(), _Query(f"mq_{token}_1")))      # 1080
    assert "Audio" in shown[-1]["text"]
    asyncio.run(cb.on_media_audio(object(), _Query(f"ma_{token}_1")))        # dub
    asyncio.run(cb.on_media_subtitles(object(), _Query(f"ms_{token}_0")))    # en
    assert "Ready to download" in shown[-1]["text"]
    asyncio.run(cb.on_media_start(object(), _Query(f"mgo_{token}")))
    quality, ep_idx, choice = started[0]
    assert (quality, ep_idx) == ("1080", 0)
    assert choice == {"audio": "dub", "subtitle_urls": ["https://cdn.example/en.vtt"]}


def test_duplicate_start_and_foreign_user_are_rejected(media_handlers, monkeypatch):
    cb, shown, started = media_handlers
    monkeypatch.setattr(media, "resolve_media_options", lambda pid, url: _options())
    asyncio.run(cb.start_media_flow(object(), _Query("ep_0"), 0, "https://fake.example/ep1"))
    token = _buttons(shown[-1]["markup"])[0].split("_")[1]
    asyncio.run(cb.on_media_quality(object(), _Query(f"mq_{token}_0")))
    intruder = _Query(f"mgo_{token}", user_id=2)
    asyncio.run(cb.on_media_start(object(), intruder))
    assert started == [] and intruder.alerts[-1][1] is True
    owner = _Query(f"mgo_{token}")
    asyncio.run(cb.on_media_start(object(), owner))
    asyncio.run(cb.on_media_start(object(), _Query(f"mgo_{token}")))
    assert len(started) == 1


def test_expired_or_unknown_token_is_answered_not_crashed(media_handlers):
    cb, _, started = media_handlers
    query = _Query("mq_deadbeef_0")
    asyncio.run(cb.on_media_quality(object(), query))
    assert query.alerts[-1][1] is True and started == []


def test_subtitle_none_and_out_of_range_index(media_handlers, monkeypatch):
    cb, shown, _ = media_handlers
    monkeypatch.setattr(media, "resolve_media_options", lambda pid, url: _options(
        subs=("https://cdn.example/en.vtt",)))
    asyncio.run(cb.start_media_flow(object(), _Query("ep_0"), 0, "https://fake.example/ep1"))
    token = _buttons(shown[-1]["markup"])[0].split("_")[1]
    asyncio.run(cb.on_media_quality(object(), _Query(f"mq_{token}_0")))
    bad = _Query(f"ms_{token}_9")
    asyncio.run(cb.on_media_subtitles(object(), bad))
    assert bad.alerts[-1][1] is True
    asyncio.run(cb.on_media_subtitles(object(), _Query(f"ms_{token}_n")))
    session = mf.get_session(token, 1)
    assert session["subtitle_urls"] == []
