"""Focused regressions for provider and batch failure handling.

These tests use local response doubles.  They verify our parsing, fallback and
error-reporting contracts; they do not claim that a third-party host is live.
"""
import asyncio
import json
import os
import queue
from types import SimpleNamespace

import pytest

os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "d")
os.environ.setdefault("BOT_TOKEN", "1:dummy")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("MONGO_URL", "")
os.environ["ANIMEDL_ANISKIP"] = "0"


class Response:
    def __init__(self, payload=None, text=None, status=200, headers=None, cookies=None):
        self.status_code = status
        self._payload = payload
        self.text = text if text is not None else (
            json.dumps(payload) if payload is not None else "")
        self.headers = headers or {}
        self.cookies = cookies

    def json(self):
        if self._payload is not None:
            return self._payload
        return json.loads(self.text)


def test_allanime_empty_persisted_get_uses_post_for_ep20(monkeypatch):
    from anime_sources import allanime

    source = allanime.AllAnimeSource()
    get_calls = []
    post_calls = []

    class Session:
        def get(self, *args, **kwargs):
            get_calls.append((args, kwargs))
            return Response({"errors": [{"message": "PersistedQueryNotFound"}]})

    monkeypatch.setattr(allanime, "http_session", lambda: Session())

    def gql(variables, query):
        post_calls.append(variables)
        return {"data": {"episode": {"sourceUrls": [{
            "sourceName": "Default",
            "sourceUrl": "ap/" + b"https://cdn/x/master.m3u8".hex(),
        }]}}}

    monkeypatch.setattr(source, "_gql", gql)
    monkeypatch.setattr(source, "_links_from_source", lambda _url: [{
        "quality": "auto", "url": "https://cdn.invalid/master.m3u8", "headers": {},
    }])

    resolved = source.resolve("allanime://show-id/20")
    assert get_calls, "the persisted route should be attempted first"
    assert post_calls and post_calls[0]["episodeString"] == "20"
    assert len(resolved.streams) == 1


def test_allanime_extracts_nested_and_double_encoded_source_urls():
    from anime_sources.allanime import AllAnimeSource

    source = AllAnimeSource()
    payload = {"data": json.dumps({"episode": {"sourceUrls": [
        {"sourceName": "Default", "sourceUrl": "https:\\/\\/cdn.invalid\\/x.m3u8"},
    ]}})}
    entries = source._source_urls_from_payload(payload)
    assert entries == [{"sourceName": "Default", "sourceUrl": "https://cdn.invalid/x.m3u8"}]


def test_animepahe_valid_empty_mirror_does_not_reraise_earlier_403(monkeypatch):
    from anime_sources.animepahe import AnimePaheSource

    source = AnimePaheSource()
    calls = []

    def get(url, **kwargs):
        calls.append(url)
        if url.endswith("animepahe.com/api"):
            raise source_error("AnimePahe: HTTP 403")
        if url.endswith("animepahe.si/api"):
            return Response({"data": []})
        raise source_error("AnimePahe: HTTP 503")

    monkeypatch.setattr(source, "_get", get)
    assert source.search("no such show") == []
    assert any("animepahe.si" in url for url in calls)


def source_error(message):
    from anime_sources.base import SourceError
    return SourceError(message)


def test_animepahe_release_uses_working_mirror(monkeypatch):
    from anime_sources.animepahe import AnimePaheSource

    source = AnimePaheSource()

    def get(url, **kwargs):
        if url.endswith("animepahe.com/api"):
            raise source_error("AnimePahe: HTTP 403")
        return Response({"data": [{"episode": 1, "session": "ep-1"}]})

    monkeypatch.setattr(source, "_get", get)
    assert source._release_page("show-session")["data"][0]["episode"] == 1


def test_aniwave_getsources_keeps_subtitles_and_uses_single_params(monkeypatch):
    from anime_sources.kaiwave import KaiWaveSource

    source = KaiWaveSource()
    requested = []

    def get(url, **kwargs):
        requested.append(url)
        if "getSources" in url:
            return Response({
                "sources": [{"file": "https://cdn.invalid/master.m3u8", "label": "1080p"}],
                "tracks": [{"kind": "captions", "file": "https://cdn.invalid/en.vtt"}],
            })
        return Response(text='<div data-id="episode-token"></div>')

    monkeypatch.setattr(source, "_get", get)
    streams = source._resolve_embed(
        "https://player.invalid/embed/1", {"name": "Mega", "kind": "sub"},
        "https://animewave.invalid/watch/show",
    )
    assert len(streams) == 1
    assert streams[0].subtitles == ["https://cdn.invalid/en.vtt"]
    source_url = next(url for url in requested if "getSources" in url)
    assert source_url.count("id=") == 1
    assert source_url.count("type=") == 1


def test_aniwave_source_files_accepts_decrypted_player_object():
    from anime_sources.kaiwave import source_files

    assert source_files({"sources": [{"file": "https://cdn.invalid/a.m3u8"}]}) == [
        "https://cdn.invalid/a.m3u8"
    ]


def test_animeworld_csrf_and_cookie_bootstrap(monkeypatch):
    import anime_sources.animeworldind as module

    class Cookies:
        def get_dict(self):
            return {"sessionId": "session-1", "preferences": "dark"}

    responses = iter([
        Response(text="<html>no token</html>"),
        Response(
            text='<meta content="token-123" name="csrf-token">',
            headers={"Set-Cookie": "sessionId=session-1; Path=/"}, cookies=Cookies(),
        ),
    ])
    monkeypatch.setattr(module, "_BASES", ["https://one.invalid", "https://two.invalid"])
    monkeypatch.setattr(module, "tls_get", lambda *args, **kwargs: next(responses))
    monkeypatch.setattr(module, "_session_cache", {
        "base": None, "session": None, "csrf": None, "at": 0.0,
    })

    cached = module._bootstrap()
    assert cached["base"] == "https://two.invalid"
    assert cached["csrf"] == "token-123"
    assert "sessionId=session-1" in cached["cookie"]
    assert "preferences=dark" in cached["cookie"]


def test_animeworld_csrf_refresh_retargets_relative_api_url(monkeypatch):
    import anime_sources.animeworldind as module

    cache = {
        "base": "https://one.invalid", "session": "old", "csrf": "old-token",
        "cookie": "sessionId=old", "at": 0.0,
    }
    monkeypatch.setattr(module, "_session_cache", cache)

    def bootstrap(force=False):
        if force:
            cache.update(base="https://two.invalid", session="new", csrf="new-token",
                         cookie="sessionId=new")
        return cache

    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs["headers"]))
        if len(calls) == 1:
            raise source_error("AnimeWorld IN: blocked (HTTP 403)")
        return Response({"grabber": "https://cdn.invalid/video.m3u8"})

    monkeypatch.setattr(module, "_bootstrap", bootstrap)
    monkeypatch.setattr(module, "tls_get", get)
    response = module.AnimeWorldIndiaSource()._get("/api/episode/info?id=x", api=True)
    assert response.status_code == 200
    assert calls[1][0] == "https://two.invalid/api/episode/info?id=x"
    assert calls[1][1]["CSRF-Token"] == "new-token"


def test_tls_challenge_can_fall_back_and_retains_block_diagnostics(monkeypatch):
    import anime_sources.base as base

    class Curl:
        def get(self, *args, **kwargs):
            return Response(text="Just a moment... cf-chl", status=200)

    class Plain:
        def __init__(self, response):
            self.response = response

        def get(self, *args, **kwargs):
            return self.response

    monkeypatch.setattr(base, "curl_session", lambda: Curl())
    monkeypatch.setattr(base, "http_session", lambda: Plain(Response(text="ok")))
    assert base.tls_get("https://source.invalid/episode").text == "ok"

    monkeypatch.setattr(base, "http_session", lambda: Plain(Response(status=403)))
    with pytest.raises(base.SourceError) as error:
        base.tls_get("https://source.invalid/episode")
    assert "challenge" in str(error.value).lower()
    assert "403" in str(error.value)


def test_raw_mirror_urls_route_to_their_providers():
    from anime_sources.base import is_provider_url, provider_id_for_url

    assert provider_id_for_url("https://anitaku.pe/show-episode-20") == "gogo"
    assert provider_id_for_url("https://www.tokyoinsider.com/anime/show") == "tokyoinsider"
    assert provider_id_for_url("https://anime-world.in/anime/show") == "animeworldind"
    assert is_provider_url("https://animeworldindia.net/anime/show")


def test_catalog_distinguishes_provider_errors_from_empty_results(monkeypatch):
    import anime_sources
    from animedl.scraper import catalog

    def failed_search(*args, **kwargs):
        raise source_error("AnimePahe: HTTP 403")

    monkeypatch.setattr(anime_sources, "search_provider", failed_search)
    rows = asyncio.run(catalog.search_site("animepahe", "show"))
    assert rows == []
    assert "HTTP 403" in rows.error

    monkeypatch.setattr(catalog, "_provider_source_keys", lambda: ["broken"])
    monkeypatch.setattr(catalog, "_legacy_source_keys", lambda: [])

    async def failed_batch(*args, **kwargs):
        return catalog.SearchBatch([], error="SourceError: DNS failure")

    monkeypatch.setattr(catalog, "search_site", failed_batch)
    rows = asyncio.run(catalog.search_all("show", keys=["broken"], deadline=0.1))
    assert rows == []
    assert any("DNS failure" in error for error in rows.errors)


def test_engine_matches_p_suffix_and_forwards_numeric_quality(monkeypatch, tmp_path):
    import anime_sources as engine
    import anime_sources.base as base
    from anime_sources.base import ResolvedEpisode

    class Provider:
        id = "hianime"
        name = "Hianime"

        def resolve(self, _url):
            return ResolvedEpisode(title="Show", ep_num="1", streams=[
                {"quality": "360", "url": "https://cdn.invalid/360.m3u8"},
                {"quality": "720p", "url": "https://cdn.invalid/720.m3u8"},
            ])

    captured = {}

    def fake_download(**kwargs):
        captured.update(kwargs)
        output = tmp_path / f"{kwargs['save_name']}.mkv"
        output.write_bytes(b"video")
        return str(output)

    monkeypatch.setattr(engine, "get_provider", lambda _provider: Provider())
    monkeypatch.setattr(base, "cached_streams", lambda _key, fetch, *args: fetch(*args))
    monkeypatch.setattr(engine, "download_stream", fake_download)
    engine._SOURCE_BREAKER.clear()

    assert engine.download_provider_episode(
        "hianime://show?ep=1", tmp_path, queue.Queue(), quality="720p",
    )
    assert captured["stream_url"].endswith("/720.m3u8")
    assert captured["quality"] == "720"


def test_legacy_playlist_returns_false_when_no_episode_produced(monkeypatch):
    from animedl.scraper.animedltv import LegacyAnimeTVDownloader

    downloader = LegacyAnimeTVDownloader.__new__(LegacyAnimeTVDownloader)
    monkeypatch.setattr(downloader, "list_episodes", lambda _url: [
        {"url": "u1", "ep_number": "1"}, {"url": "u2", "ep_number": "2"},
    ])
    monkeypatch.setattr(downloader, "download_episode", lambda *args, **kwargs: False)
    assert downloader.download_all_episodes("series") is False
    assert downloader.download_range("series", 1, 2) is False

    monkeypatch.setattr(
        downloader, "download_episode",
        lambda url, **kwargs: url == "u2",
    )
    assert downloader.download_all_episodes("series") is True


def test_batch_results_carry_provider_errors_without_changing_shape(monkeypatch):
    import animedl.telegram.download as download

    async def failed_handle(*args, **kwargs):
        result = download.UploadResults()
        result.error = "AnimePahe: HTTP 403"
        return result, None

    monkeypatch.setattr(download, "_handle_download", failed_handle)
    results, ok, failed = asyncio.run(download.run_episode_batch(
        None, None, [{"title": "Episode 20", "url": "animepahe://a/b"}],
        "720", 123,
    ))
    assert isinstance(results, list)
    assert (ok, failed) == (0, 1)
    assert "AnimePahe: HTTP 403" in download.batch_error_summary(results.errors)


def test_batch_partial_upload_error_is_not_lost(monkeypatch):
    import animedl.telegram.download as download

    async def partial_handle(*args, **kwargs):
        result = download.UploadResults([SimpleNamespace(id=1)])
        result.error = "Upload failed: FloodWait"
        return result, None

    monkeypatch.setattr(download, "_handle_download", partial_handle)
    results, ok, failed = asyncio.run(download.run_episode_batch(
        None, None, [{"title": "Episode 1", "url": "u"}], "auto", 123,
    ))
    assert (ok, failed) == (1, 0)
    assert "FloodWait" in download.batch_error_summary(results.errors)


def test_zangetsu_bootstrap_accepts_single_quotes_and_cookie_jar(monkeypatch):
    import anime_sources.zangetsu as module

    class Jar:
        def get_dict(self):
            return {"session": "jar-value"}

    response = Response(
        text="window.AJAX_TOKEN = 'token-abc';",
        headers={"Set-Cookie": "theme=dark; Path=/; HttpOnly"},
        cookies=Jar(),
    )
    monkeypatch.setattr(module, "_fetch", lambda *args, **kwargs: response)
    monkeypatch.setattr(module, "_session_cache", {
        "token": None, "cookie": None, "at": 0.0,
    })

    session = module._bootstrap()
    assert session["token"] == "token-abc"
    assert "session=jar-value" in session["cookie"]
    assert "theme=dark" in session["cookie"]
    assert "Path=" not in session["cookie"]


def test_zangetsu_ajax_refreshes_token_after_tls_guard(monkeypatch):
    import anime_sources.zangetsu as module
    from anime_sources.base import SourceError

    cache = {"token": "old", "cookie": "session=old", "at": 1.0}
    bootstraps = []

    def bootstrap(force=False):
        bootstraps.append(force)
        if force:
            cache.update(token="new", cookie="session=new")
        return cache

    requests = []

    def fetch(url, headers=None, **kwargs):
        requests.append(headers)
        if len(requests) == 1:
            raise SourceError("blocked (HTTP 401) on zangetsu.invalid")
        return Response({"ok": True})

    monkeypatch.setattr(module, "_bootstrap", bootstrap)
    monkeypatch.setattr(module, "_fetch", fetch)
    assert module.ZangetsuSource()._ajax("/ajax/test") == {"ok": True}
    assert bootstraps == [False, True]
    assert requests[0]["X-Page-Token"] == "old"
    assert requests[1]["X-Page-Token"] == "new"
    assert requests[1]["Cookie"] == "session=new"


def test_zangetsu_ajax_reports_non_json_response(monkeypatch):
    import anime_sources.zangetsu as module
    from anime_sources.base import SourceError

    monkeypatch.setattr(module, "_bootstrap", lambda force=False: {
        "token": "token", "cookie": "", "at": 1.0,
    })
    monkeypatch.setattr(
        module, "_fetch", lambda *args, **kwargs: Response(text="<html>blocked</html>")
    )
    with pytest.raises(SourceError, match="non-JSON"):
        module.ZangetsuSource()._ajax("/ajax/test")


def test_zangetsu_episode_html_and_server_payload_validation(monkeypatch):
    from anime_sources.base import SourceError
    from anime_sources.zangetsu import ZangetsuSource

    source = ZangetsuSource()
    monkeypatch.setattr(source, "_ajax", lambda _path: {
        "html": '<a data-num="2" data-id="ep-2">Episode 2</a>'
    })
    episodes = source._fetch_episodes("show-123")
    assert len(episodes) == 1
    assert episodes[0].number == "2"
    assert episodes[0].data_id == "ep-2"
    assert episodes[0].url == "zangetsu://show-123::ep-2::-"

    monkeypatch.setattr(source, "_ajax", lambda _path: {"sub": "not-a-list"})
    with pytest.raises(SourceError, match="invalid server list"):
        source.resolve("zangetsu://show-123::ep-2::-")


def test_tokyoinsider_normalizes_links_and_preserves_episode_urls(monkeypatch):
    from anime_sources.tokyoinsider import BASE, TokyoInsiderSource

    source = TokyoInsiderSource()
    requested = []
    page = (
        '<a href="/show/episode/2">Episode 2</a>'
        "<a href='/show/episode/1'>Episode 1</a>"
    )

    def get(url):
        requested.append(url)
        return page

    monkeypatch.setattr(source, "_get", get)
    episodes = source.episodes("tokyoinsider://show/")
    assert requested == [f"{BASE}/show"]
    assert [ep.number for ep in episodes] == ["1", "2"]
    assert episodes[0].url == f"{BASE}/show/episode/1"
    assert episodes[1].url == f"{BASE}/show/episode/2"


def test_tokyoinsider_empty_tv_page_is_an_error_not_a_movie(monkeypatch):
    from anime_sources.base import SourceError
    from anime_sources.tokyoinsider import TokyoInsiderSource

    source = TokyoInsiderSource()
    monkeypatch.setattr(source, "_get", lambda _url: "<html>no episodes</html>")
    with pytest.raises(SourceError, match="no episode links"):
        source.episodes("https://www.tokyoinsider.com/show?from=search")


def test_tokyoinsider_sorts_dates_and_deduplicates_before_limit(monkeypatch):
    from anime_sources.tokyoinsider import TokyoInsiderSource

    source = TokyoInsiderSource()
    page = """<div id="inner_page">
      <div class="finfo">02/01/26 1280x720 <a href="https://cdn.invalid/new">new</a></div>
      <div class="finfo">12/31/25 1920x1080 <a href="https://cdn.invalid/old">old</a></div>
      <div class="finfo">02/01/26 1280x720 <a href="https://cdn.invalid/new">duplicate</a></div>
      <div class="finfo">01/15/26 720p 100 MB <a href="https://cdn.invalid/third">third</a></div>
      <div class="finfo">01/01/26 480p 50 MB <a href="https://cdn.invalid/fourth">fourth</a></div>
    </div>"""
    monkeypatch.setattr(source, "_get", lambda _url: page)
    resolved = source.resolve("tokyoinsider://show/episode/2")
    assert [stream.url for stream in resolved.streams] == [
        "https://cdn.invalid/new", "https://cdn.invalid/third",
        "https://cdn.invalid/fourth",
    ]
    assert resolved.streams[0].quality == "720p"
