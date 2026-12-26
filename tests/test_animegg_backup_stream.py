"""AnimeGG keeps the backup ("bk") stream and falls back to it.

Regression: the embed lists a primary file and a backup URL for each quality.
The resolver decoded the backup and then dropped it, so a dead primary file
(exit 8 in the downloader) had no fallback.

FIXTURE: the embed markup below is SYNTHETIC, written to match the shape that
anime_sources/animegg.py parses. No live animegg.org response was recorded.
MOCK: HTTP and the downloader are stubbed; nothing is downloaded.
"""

import base64
import queue
from types import SimpleNamespace
from urllib.parse import quote

import anime_sources as engine
import anime_sources.base as base
from anime_sources import animegg

PRIMARY = "https://cdn.invalid/anime/ep1-360.mp4"
BACKUP = "https://backup.invalid/anime/ep1-360.m3u8"
BK = base64.b64encode(quote(BACKUP, safe=":/").encode()).decode()

PAGE = (
    '<div class="info"><a href="/x">Show</a></div>'
    '<a data-toggle="tab" data-id="emb1" data-mirror="Mirror" data-version="subbed"></a>'
)
EMBED = (
    "<script>var videoSources = [{file: '%s', label: '360p', bk: '%s'}];</script>"
    % (PRIMARY, BK)
)


class _Resp(SimpleNamespace):
    pass


def _fake_get(self, url, referer=None, params=None):
    return _Resp(text=EMBED if "/embed/" in url else PAGE)


def test_resolver_keeps_backup_after_primary(monkeypatch):
    monkeypatch.setattr(animegg.AnimeGGSource, "_get", _fake_get)
    resolved = animegg.AnimeGGSource().resolve("animegg://show-episode-1")
    urls = [s["url"] for s in resolved.streams]
    assert urls == [PRIMARY, BACKUP]
    assert all(s["quality"] == "360" for s in resolved.streams)


class _Provider:
    id = "animegg"
    name = "AnimeGG"

    def resolve(self, _url):
        return base.ResolvedEpisode(title="Show", ep_num="1", streams=[
            {"quality": "360", "url": PRIMARY},
            {"quality": "360", "url": BACKUP},
        ])


def test_download_falls_back_to_backup_when_primary_fails(monkeypatch, tmp_path):
    attempted = []

    def fake_download(**kwargs):
        attempted.append(kwargs["stream_url"])
        if kwargs["stream_url"] == PRIMARY:
            raise RuntimeError("Download failed (exit 8)")
        output = tmp_path / f"{kwargs['save_name']}.mkv"
        output.write_text("video")
        return str(output)

    monkeypatch.setattr(engine, "get_provider", lambda _p: _Provider())
    monkeypatch.setattr(base, "cached_streams", lambda _k, fetch, *a: fetch(*a))
    monkeypatch.setattr(engine, "download_stream", fake_download)
    monkeypatch.setattr(engine, "_probe_duration", lambda _p: 1400)
    engine._SOURCE_BREAKER.clear()

    q = queue.Queue()
    ok = engine.download_provider_episode("animegg://show-episode-1", tmp_path, q)
    msgs = []
    while not q.empty():
        msgs.append(q.get_nowait())
    assert ok and any(m.get("finished") for m in msgs)
    assert attempted == [PRIMARY, BACKUP]
