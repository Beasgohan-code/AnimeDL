"""A watch-page URL is never handed to the downloader as a stream.

Regression: justanime/hianime episodes whose player showed "Network error
(code 2)" still produced the watch page as the "stream", so N_m3u8DL/ffmpeg
failed with "Download failed (exit 8)" and yt-dlp reported an unsupported URL.
The source now reports no stream, so the failure names the real cause.

MOCK: HTTP responses are stubbed; nothing is downloaded.
"""

import asyncio
from types import SimpleNamespace

from animedl.scraper import anime_sites, upstream_adapter

PAGE = "https://justanime.to/watch/206814/dragon-ball-super-beerus/episode/1"
ERROR_PAGE = (
    "<html><body><h2>Network error while loading the media. (code 2)</h2>"
    "<p>This server couldn't play the episode.</p></body></html>"
)
PLAYABLE_PAGE = (
    '<html><script>var s="https://cdn.example.test/ep1/master.m3u8";</script></html>'
)


def _response(text, status=200):
    return SimpleNamespace(status_code=status, text=text)


def test_generic_source_without_a_stream_returns_no_sources(monkeypatch):
    monkeypatch.setattr(anime_sites, "_get", lambda *a, **k: _response(ERROR_PAGE))
    assert anime_sites._generic_sources(PAGE) == []


def test_generic_source_with_a_stream_still_returns_it(monkeypatch):
    monkeypatch.setattr(anime_sites, "_get", lambda *a, **k: _response(PLAYABLE_PAGE))
    found = anime_sites._generic_sources(PAGE)
    assert found == ["https://cdn.example.test/ep1/master.m3u8"]


def test_generic_source_network_failure_returns_no_sources(monkeypatch):
    monkeypatch.setattr(anime_sites, "_get", lambda *a, **k: None)
    assert anime_sites._generic_sources(PAGE) == []


class _PageOnlyScraper:
    name = "Video Host"
    adult = False
    url = "https://video.example.test"

    async def get_episode(self, url):
        return {"title": "x", "page_url": url, "stream_url": None, "headers": {}}


class _StreamScraper(_PageOnlyScraper):
    async def get_episode(self, url):
        return {"title": "x", "page_url": url,
                "stream_url": "https://cdn.example.test/a.m3u8", "headers": {}}


def test_upstream_adapter_page_only_result_gives_no_sources():
    adapter = upstream_adapter.UpstreamAdapter("videohost", _PageOnlyScraper)
    assert adapter.sources(PAGE) == []


def test_upstream_adapter_real_stream_is_returned():
    adapter = upstream_adapter.UpstreamAdapter("videohost", _StreamScraper)
    assert adapter.sources(PAGE) == ["https://cdn.example.test/a.m3u8"]
